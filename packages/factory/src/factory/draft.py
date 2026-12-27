"""The two commits of a proven fix: first the test that fails, then the fix that ends that.

GitHub signs a commit of the App only when its interface makes it (docs/github-app.md), so git
pushes nothing. What GitHub has to make is worked out here, from the same commit and the same
patches as the runs had. The id of a tree stands for all files in it: when GitHub comes to the same
one, the draft holds what was proven.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from factory.findings import as_text, credentials_in
from factory.handover import UnusablePatchError, fetched, git, tree_with
from factory.state import ProvenPatch

# Of one commit. GitHub gets each file in a request of its own, and takes 80 a minute that write:
# both commits together stay below that, so that a new try does not end where the last one did.
_MOST_FILES = 30
# Of the changed files, before and after the commit together.
_LARGEST = 20 * 1024 * 1024


@dataclass(frozen=True)
class File:
    path: str
    # As git writes it, for example 100755 for a program.
    mode: str
    # None: it is deleted.
    content: bytes | None


@dataclass(frozen=True)
class CommitFiles:
    """What one commit makes of the files before it."""

    # The id of all files after it.
    tree: str
    files: tuple[File, ...]


@dataclass(frozen=True)
class DraftCommits:
    # The id of all files of the commit that both build on.
    start: str
    test: CommitFiles
    fix: CommitFiles


def commits_of(
    url: str, token: str, commit: str, folder: Path, *, test: str, fix: str
) -> DraftCommits:
    """Raises `UnusablePatchError`."""
    repository = fetched(url, token, commit, folder)
    start = git(repository, "rev-parse", f"{commit}^{{tree}}").decode().strip()
    with_test = tree_with(repository, start, test)
    with_fix = tree_with(repository, with_test, fix)
    return DraftCommits(
        start,
        CommitFiles(with_test, tuple(_files(repository, start, with_test))),
        CommitFiles(with_fix, tuple(_files(repository, with_test, with_fix))),
    )


def _files(repository: Path, old: str, new: str) -> Iterator[File]:
    # For each file: `:<mode> <mode> <id> <id> <what happened>`, its name, each with a zero byte.
    parts = git(repository, "diff-tree", "-r", "-z", "--no-renames", old, new).split(b"\0")
    changes = [
        (*facts.decode().removeprefix(":").split(" "), name)
        for facts, name in zip(parts[0:-1:2], parts[1::2], strict=True)
    ]
    blobs = [blob for _, _, before, after, _, _ in changes for blob in (before, after)]
    sizes = [_size(repository, blob) for blob in blobs if blob.strip("0")]
    if len(changes) > _MOST_FILES or sum(sizes) > _LARGEST:
        raise UnusablePatchError("it changes too much for a pull request")
    # A credential that the files had before is not the agent's.
    known = {c for _, _, blob, _, _, _ in changes for c in _credentials(repository, blob)}
    for old_mode, mode, _, blob, what, name in changes:
        try:
            path = name.decode()
        except UnicodeDecodeError as error:
            raise UnusablePatchError("the name of a file is not UTF-8") from error
        if what == "D":
            yield File(path, old_mode, None)
        elif _credentials(repository, blob) - known:
            raise UnusablePatchError("it adds something that looks like a credential")
        else:
            yield File(path, mode, git(repository, "cat-file", "blob", blob))


def _size(repository: Path, blob: str) -> int:
    return int(git(repository, "cat-file", "-s", blob))


def _credentials(repository: Path, blob: str) -> set[str]:
    """Those in this file. A patch shows them only where git takes the file for text."""
    if not blob.strip("0"):
        return set()
    text = git(repository, "cat-file", "blob", blob).decode(errors="replace")
    # Without its zero bytes, a text in UTF-16 can be read as well.
    return credentials_in(text) | credentials_in(text.replace("\0", ""))


def text_of(
    issue: int, commit: str, checked: str | None, test: ProvenPatch, fix: ProvenPatch, result: str
) -> str:
    """The text of a draft. GitHub closes the issue that its first line names with the merge.
    `checked` is the run of the checks on `commit` alone, `result` what came of the fix."""
    return (
        f"Fixes #{issue}\n\n"
        "Agents wrote the test and the fix, each in a run of its own. A program judged the proof "
        "by the results of the repository's checks.\n\n"
        "**The proof**\n\n"
        f"1. On {commit}, before anything was changed, every check passes"
        f"{f' (run `{checked}`)' if checked else ''}.\n"
        "2. With the first commit, which touches tests only, a check fails and names the new test "
        f"(run `{test.run_id}`).\n"
        f"3. With the second commit every check passes (run `{fix.run_id}`).\n\n"
        f"The new test:\n\n{as_text(test.test_name)}\n\n{result}\n\n"
        "Please judge whether the test fails for the reason that the issue reports. "
        "The factory does not merge.\n"
    )
