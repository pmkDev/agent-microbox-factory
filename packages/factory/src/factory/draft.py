"""The two commits of a proven fix: first the test that fails, then the fix that ends that.

GitHub signs a commit of the App only when its interface makes it (docs/github-app.md), so git
pushes nothing. What GitHub has to make is worked out here, from the same commit and the same
patches as the runs had. The id of a tree stands for all files in it: when GitHub comes to the same
one, the draft holds what was proven.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from factory.handover import UnusablePatchError, fetched, git, tree_with


@dataclass(frozen=True)
class File:
    path: str
    # As git writes it, for example 100755 for a program.
    mode: str
    # None: it is deleted.
    content: bytes | None


@dataclass(frozen=True)
class Step:
    """What one commit makes of the files before it."""

    # The id of all files after it.
    tree: str
    files: tuple[File, ...]


@dataclass(frozen=True)
class Steps:
    # The id of all files of the commit that both build on.
    start: str
    test: Step
    fix: Step


def steps(url: str, token: str, commit: str, folder: Path, *, test: str, fix: str) -> Steps:
    """Raises `UnusablePatchError`."""
    repository = fetched(url, token, commit, folder)
    start = git(repository, "rev-parse", f"{commit}^{{tree}}").decode().strip()
    with_test = tree_with(repository, start, test)
    with_fix = tree_with(repository, with_test, fix)
    return Steps(
        start,
        Step(with_test, tuple(_files(repository, start, with_test))),
        Step(with_fix, tuple(_files(repository, with_test, with_fix))),
    )


def _files(repository: Path, old: str, new: str) -> Iterator[File]:
    # For each file: `:<mode> <mode> <id> <id> <what happened>`, its name, each with a zero byte.
    parts = git(repository, "diff-tree", "-r", "-z", "--no-renames", old, new).split(b"\0")
    for facts, name in zip(parts[0:-1:2], parts[1::2], strict=True):
        old_mode, mode, _, blob, what = facts.decode().removeprefix(":").split(" ")
        try:
            path = name.decode()
        except UnicodeDecodeError as error:
            raise UnusablePatchError("the name of a file is not UTF-8") from error
        if what == "D":
            yield File(path, old_mode, None)
        else:
            yield File(path, mode, git(repository, "cat-file", "blob", blob))
