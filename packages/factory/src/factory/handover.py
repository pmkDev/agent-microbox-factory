"""One commit of a target repository on its way to AMP, as the git bundle AMP takes."""

import base64
import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from factory.service import ServiceError

_TIMEOUT = 600.0
# The one ref AMP accepts in a bundle (its run interface, "Handing over a repository").
_REF = "refs/amp/base"
# At the root of a repository, these tell AMP what to install in the box, what to run there on the
# agent's patch, and how large the box is (AMP's docs/repository-config.md).
_CONFIGS = (b".amp.toml", b".microbox.toml")
# The mode of a submodule: another repository, whose files nobody here has seen.
_SUBMODULE = "160000"
# Of the files that a patch changes, before and after it together. More cannot go into a pull
# request, and as text it would fill the memory.
_LARGEST = 20 * 1024 * 1024
# In KiB, what git may take of the memory for a patch: a small one can stand for gigabytes.
_MOST_MEMORY = 1024 * 1024


class RefusedByGitError(ServiceError):
    """git ran, and ended with an error."""


class UnusablePatchError(Exception):
    """The patch of a run cannot be built upon. Says why, for people."""


@dataclass(frozen=True)
class FileChange:
    """One file in the difference between two trees, as git has it."""

    name: bytes
    # As git writes it, for example 100755 for a program.
    old_mode: str
    new_mode: str
    # The ids of its contents. None: there is no such file.
    old: str | None
    new: str | None


@dataclass(frozen=True)
class Bundle:
    file: Path
    # The one in the file, which is where the run starts.
    commit: str


def bundle_commit(
    url: str,
    token: str | None,
    commit: str,
    folder: Path,
    *,
    configs: bool,
    patches: Sequence[str] = (),
) -> Bundle:
    """The commit without its history, in a file in `folder`.

    With `patches`, it is a commit that has these changes as well, each on top of the one before.
    Raises `UnusablePatchError`.

    Without `configs`, a commit that has files that configure a run in AMP is replaced by one with
    all others. So nothing of a commit that its author chose runs in the box before the agent does.

    Nothing of the commit is checked out or run here. The token goes to git in its environment, so
    that neither the arguments nor the bundle hold it.
    """
    bundle = folder / "start.bundle"
    repository = fetched(url, token, commit, folder)
    if patches:
        message = (
            f"The files of {commit} with what is proven so far: tests, and what builds on them"
        )
        commit = _commit(repository, tree_after(repository, commit, patches), message)
    if not configs:
        commit = _without_configs(repository, commit)
    git(repository, "update-ref", _REF, commit)
    git(repository, "bundle", "create", "--quiet", str(bundle), _REF)
    return Bundle(bundle, commit)


def fetched(url: str, token: str | None, commit: str, folder: Path) -> Path:
    """A repository in `folder` that has this commit alone."""
    git(folder, "init", "--quiet", "--bare", "repository")
    repository = folder / "repository"
    git(repository, "fetch", "--quiet", "--no-tags", "--depth=1", url, commit, token=token)
    return repository


def rewritten(
    url: str,
    token: str | None,
    commit: str,
    folder: Path,
    patch: bytes,
    *,
    before: Sequence[str],
    whole: bool = False,
) -> bytes:
    """What this patch changes, in the words of the git that runs here. It is for the files of
    `commit` with the patches `before`. With `whole` it is what it changes together with these,
    for a patch that takes their place. Raises `UnusablePatchError`."""
    repository = fetched(url, token, commit, folder)
    start = tree_after(repository, commit, before)
    tree = tree_with(repository, start, patch.decode(errors="surrogateescape"))
    if whole:
        start = commit
    changes_between(repository, start, tree)
    how = ("-r", "-p", "--binary", "--find-renames", "--no-ext-diff", "--no-textconv")
    return git(repository, "diff-tree", *how, start, tree)


def tree_after(repository: Path, start: str, patches: Sequence[str]) -> str:
    """`start` with these patches, one after the other: each is for the files with those before."""
    for patch in patches:
        start = tree_with(repository, start, patch)
    return start


def tree_with(repository: Path, start: str, patch: str) -> str:
    """The id of the files of `start`, a commit or a tree, with this patch. It has every byte that
    is not UTF-8 as Python's `surrogateescape` has it. Nothing is written but git's own files."""
    git(repository, "read-tree", start)
    try:
        # What a line ends with is the business of the target repository.
        changes = patch.encode(errors="surrogateescape")
        git(
            repository,
            "apply",
            "--cached",
            "--whitespace=nowarn",
            "-",
            stdin=changes,
            memory=_MOST_MEMORY,
        )
    except RefusedByGitError as error:
        raise UnusablePatchError(f"its patch does not fit: {error}") from error
    return git(repository, "write-tree").decode().strip()


def changes_between(repository: Path, old: str, new: str) -> list[FileChange]:
    """Raises `UnusablePatchError` when they are too large, or are about another repository."""
    # For each file: `:<mode> <mode> <id> <id> <what happened>`, its name, each with a zero byte.
    parts = git(repository, "diff-tree", "-r", "-z", "--no-renames", old, new).split(b"\0")
    changes = list[FileChange]()
    for facts, name in zip(parts[0:-1:2], parts[1::2], strict=True):
        old_mode, new_mode, before, after, _ = facts.decode().removeprefix(":").split(" ")
        if _SUBMODULE in (old_mode, new_mode):
            raise UnusablePatchError("it changes a submodule")
        ids = (blob if blob.strip("0") else None for blob in (before, after))
        changes.append(FileChange(name, old_mode, new_mode, *ids))
    blobs = [blob for change in changes for blob in (change.old, change.new) if blob]
    asked = "\n".join(blobs).encode()
    sizes = git(repository, "cat-file", "--batch-check=%(objectsize)", stdin=asked).split()
    if sum(map(int, sizes)) > _LARGEST:
        raise UnusablePatchError("it changes too much for a pull request")
    return changes


def _commit(repository: Path, tree: str, message: str) -> str:
    return git(repository, "commit-tree", tree, "-m", message).decode().strip()


def _without_configs(repository: Path, commit: str) -> str:
    # Each entry ends with a tab, its name and a zero byte.
    entries = git(repository, "ls-tree", "-z", commit).split(b"\0")
    kept = [entry for entry in entries if entry.partition(b"\t")[2] not in _CONFIGS]
    if kept == entries:
        return commit
    tree = git(repository, "mktree", "-z", stdin=b"\0".join(kept)).decode().strip()
    message = f"The files of {commit} without what configures a run in AMP"
    return _commit(repository, tree, message)


def git(
    folder: Path,
    *arguments: str,
    token: str | None = None,
    stdin: bytes | None = None,
    memory: int | None = None,
) -> bytes:
    """What it prints. `memory` is the most that it may take, in KiB."""
    # Without the operator's settings for git: one of them could write the token to a trace.
    environment = {name: v for name, v in os.environ.items() if not name.startswith("GIT_")}
    environment |= {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    # For the commit that is made here.
    for role in ("AUTHOR", "COMMITTER"):
        environment[f"GIT_{role}_NAME"] = "factory"
        environment[f"GIT_{role}_EMAIL"] = "factory@localhost"
    if token is not None:
        login = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        settings = {
            "http.extraHeader": f"Authorization: Basic {login}",
            "http.followRedirects": "false",
        }
        environment["GIT_CONFIG_COUNT"] = str(len(settings))
        for number, (key, value) in enumerate(settings.items()):
            environment[f"GIT_CONFIG_KEY_{number}"] = key
            environment[f"GIT_CONFIG_VALUE_{number}"] = value
    command = ["git", *arguments]
    if memory is not None:
        command = ["sh", "-c", 'ulimit -v "$0" && exec "$@"', str(memory), *command]
    try:
        done = subprocess.run(  # noqa: S603 - fixed arguments, a URL and a commit from GitHub
            command,
            cwd=folder,
            env=environment,
            input=stdin,
            capture_output=True,
            timeout=_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ServiceError(f"git {arguments[0]} did not work: {type(error).__name__}") from error
    if done.returncode != 0:
        said = done.stderr.decode(errors="replace").strip()
        raise RefusedByGitError(f"git {arguments[0]} did not work: {said}")
    return done.stdout
