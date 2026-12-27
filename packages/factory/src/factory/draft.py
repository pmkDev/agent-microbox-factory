"""The commits of a proven fix: first the test that fails, then the fix that ends that, and then
one for each rework after a review.

GitHub signs a commit of the App only when its interface makes it (docs/github-app.md), so git
pushes nothing. What GitHub has to make is worked out here, from the same commit and the same
patches as the runs had. The id of a tree stands for all files in it: when GitHub comes to the same
one, the draft holds what was proven.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from factory.findings import as_text, credentials_in
from factory.handover import UnusablePatchError, changes_between, fetched, git, tree_with
from factory.state import ProvenPatch

# Of one commit. GitHub gets each file in a request of its own, and takes 80 a minute that write:
# both commits together stay below that, so that a new try does not end where the last one did.
_MOST_FILES = 30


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
    # The id of all files of the commit that they build on.
    start: str
    # One for each patch.
    commits: tuple[CommitFiles, ...]


def commits_of(
    url: str, token: str, commit: str, folder: Path, patches: Sequence[str]
) -> DraftCommits:
    """Raises `UnusablePatchError`."""
    repository = fetched(url, token, commit, folder)
    start = git(repository, "rev-parse", f"{commit}^{{tree}}").decode().strip()
    commits, before = list[CommitFiles](), start
    for patch in patches:
        after = tree_with(repository, before, patch)
        commits.append(CommitFiles(after, tuple(_files(repository, before, after))))
        before = after
    return DraftCommits(start, tuple(commits))


def _files(repository: Path, old: str, new: str) -> Iterator[File]:
    changes = changes_between(repository, old, new)
    if len(changes) > _MOST_FILES:
        raise UnusablePatchError("it changes too much for a pull request")
    # A credential that the files had before is not the agent's.
    known = {c for change in changes for c in _credentials(repository, change.old)}
    for change in changes:
        try:
            path = change.name.decode()
        except UnicodeDecodeError as error:
            raise UnusablePatchError("the name of a file is not UTF-8") from error
        if change.new is None:
            yield File(path, change.old_mode, None)
        elif _credentials(repository, change.new) - known:
            raise UnusablePatchError("it adds something that looks like a credential")
        else:
            yield File(path, change.new_mode, git(repository, "cat-file", "blob", change.new))


def _credentials(repository: Path, blob: str | None) -> set[str]:
    """Those in this file. A patch shows them only where git takes the file for text."""
    if blob is None:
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
        "Each later commit of the factory answers a review, and a comment here has its proof.\n\n"
        "Please judge whether the test fails for the reason that the issue reports. "
        "The factory does not merge.\n"
    )
