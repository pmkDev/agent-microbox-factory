"""One commit of a target repository on its way to AMP, as the git bundle AMP takes."""

import base64
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from factory.service import ServiceError

_TIMEOUT = 600.0
# The one ref AMP accepts in a bundle (its run interface, "Handing over a repository").
_REF = "refs/amp/base"
# At the root of a repository, these tell AMP what to install in the box, what to run there on the
# agent's patch, and how large the box is (AMP's docs/repository-config.md).
_CONFIGS = (b".amp.toml", b".microbox.toml")


@dataclass(frozen=True)
class Bundle:
    file: Path
    # The one in the file, which is where the run starts.
    commit: str


def bundle_commit(
    url: str, token: str | None, commit: str, folder: Path, *, configs: bool
) -> Bundle:
    """The commit without its history, in a file in `folder`.

    Without `configs`, a commit that has files that configure a run in AMP is replaced by one with
    all others. So nothing of a commit that its author chose runs in the box before the agent does.

    Nothing of the commit is checked out or run here. The token goes to git in its environment, so
    that neither the arguments nor the bundle hold it.
    """
    bundle = folder / "start.bundle"
    git(folder, "init", "--quiet", "--bare", "repository")
    repository = folder / "repository"
    git(repository, "fetch", "--quiet", "--no-tags", "--depth=1", url, commit, token=token)
    if not configs:
        commit = _without_configs(repository, commit)
    git(repository, "update-ref", _REF, commit)
    git(repository, "bundle", "create", "--quiet", str(bundle), _REF)
    return Bundle(bundle, commit)


def _without_configs(repository: Path, commit: str) -> str:
    # Each entry ends with a tab, its name and a zero byte.
    entries = git(repository, "ls-tree", "-z", commit).split(b"\0")
    kept = [entry for entry in entries if entry.partition(b"\t")[2] not in _CONFIGS]
    if kept == entries:
        return commit
    tree = git(repository, "mktree", "-z", stdin=b"\0".join(kept)).decode().strip()
    message = f"The files of {commit} without what configures a run in AMP"
    return git(repository, "commit-tree", tree, "-m", message).decode().strip()


def git(
    folder: Path, *arguments: str, token: str | None = None, stdin: bytes | None = None
) -> bytes:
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
    try:
        done = subprocess.run(  # noqa: S603 - fixed arguments, a URL and a commit from GitHub
            ["git", *arguments],  # noqa: S607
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
        raise ServiceError(f"git {arguments[0]} did not work: {said}")
    return done.stdout
