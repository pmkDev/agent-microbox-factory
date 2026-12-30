"""The commits of a proven fix or feature: first the tests that fail, then what makes them pass, and
then one for each rework after a review.

GitHub signs a commit of the App only when its interface makes it (docs/github-app.md), so git
pushes nothing. What GitHub has to make is worked out here, from the same commit and the same
patches as the runs had. The id of a tree stands for all files in it: when GitHub comes to the same
one, the draft holds what was proven.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from factory.criteria import changes_in_words
from factory.findings import as_text, credentials_in
from factory.handover import UnusablePatchError, changes_between, fetched, git, tree_with
from factory.patch import matching, read_patch
from factory.state import Assignment, ProvenPatch

# What a table shows of a text that somebody else wrote, and how many tests of one criterion.
_LONGEST_CELL = 300
_MOST_TESTS = 10
# The same when the text is too long otherwise. GitHub takes 65,536 characters.
_SHORT_CELL = 60
_LONGEST_TEXT = 60_000
_STATES = {"proven": "proven", "heldBefore": "held before", "byHand": "by hand"}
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


def feature_text(
    issue: int,
    commit: str,
    checked: str | None,
    assignment: Assignment,
    tests: ProvenPatch,
    feature: ProvenPatch,
    result: str,
) -> str:
    """The text of a draft for a feature. The rest is as in `text_of`. When it is too long for
    GitHub, the criteria stay, and what can be read elsewhere is left out."""
    text = _feature_text(issue, commit, checked, assignment, tests, feature, result)
    if len(text) <= _LONGEST_TEXT:
        return text
    pointer = (
        "What the agents say about it is left out here, because this text would be too long for "
        f"GitHub. AMP has it with the run `{feature.run_id}`."
    )
    text = _feature_text(issue, commit, checked, assignment, tests, feature, pointer)
    if len(text) <= _LONGEST_TEXT:
        return text
    return _feature_text(issue, commit, checked, assignment, tests, feature, pointer, is_short=True)


def _feature_text(
    issue: int,
    commit: str,
    checked: str | None,
    assignment: Assignment,
    tests: ProvenPatch,
    feature: ProvenPatch,
    result: str,
    *,
    is_short: bool = False,
) -> str:
    longest = _SHORT_CELL if is_short else _LONGEST_CELL
    rows = [
        f"| {one.criterion.number} | {_in_cell(one.criterion.text, longest)} | "
        f"{_STATES[one.state]} | "
        f"{len(one.tests) if is_short else _tests_in_cell([name for name, _ in one.tests])} |"
        for one in feature.criteria
    ]
    by_hand = [one.criterion for one in feature.criteria if one.state == "byHand"]
    paths = {path for change in read_patch(tests.patch) for path in change.paths}
    shells = sorted(paths - set(matching(paths, assignment.test_paths)))
    parts = [
        f"Closes #{issue}",
        "Agents wrote the tests and the feature, each in a run of its own, and another one "
        "compared the tests with the ticket before the feature was built. A program judged the "
        "proof by the results of the repository's checks.",
        "**The acceptance criteria**",
        "\n".join(["| | Criterion | State | Tests |", "|---|---|---|---|", *rows]),
        "Proven: at least one of its tests failed before, and every check passes with the feature. "
        "Held before: its tests did not fail without the feature either.",
    ]
    if by_hand:
        listed = "\n".join(f"- [ ] {one.number}. {_in_cell(one.text, longest)}" for one in by_hand)
        parts += ["**Not tested, to be checked by hand**", listed]
    if tests.changed_tests:
        names = "\n".join(f"{file}, for {number}." for file, number in tests.changed_tests)
        parts += [
            "**Tests that were there and are changed**",
            as_text(
                names if is_short else changes_in_words(tests.changed_tests, assignment.criteria)
            ),
        ]
    if shells:
        parts += [
            "**Shells:** outside of the tests, the first commit only adds lines, without which the "
            "tests could not run. They are in",
            as_text("\n".join(shells)),
        ]
    parts += [
        "**The proof**",
        f"1. On {commit}, before anything was changed, every check passes"
        f"{f' (run `{checked}`)' if checked else ''}.\n"
        "2. With the first commit, checks fail and name each test that is to fail (run "
        f"`{tests.run_id}`).\n"
        f"3. With the second commit, which touches no test, every check passes (run "
        f"`{feature.run_id}`).",
        result,
        "Each later commit of the factory answers a review, and a comment here has its proof.",
        "Please judge whether the tests show what the criteria say. The factory does not merge.",
    ]
    return "\n\n".join(parts) + "\n"


def _in_cell(text: str, longest: int = _LONGEST_CELL) -> str:
    """Foreign text in a table that stays text, as `as_text` does it for a whole block: GitHub makes
    no link and no mention of what is in `code`. Only of an address for mail it would, which the
    comment after each @ takes apart."""
    line = " ".join(text.split())
    if len(line) > longest:
        line = f"{line[:longest]}…"
    clean = (c if c.isalnum() or c == " " else f"&#{ord(c)};" for c in line if c.isprintable())
    return f"<code>{''.join(clean).replace('&#64;', '&#64;<!-- -->')}</code>"


def _tests_in_cell(names: Sequence[str]) -> str:
    more = [f"and {len(names) - _MOST_TESTS} more"] if len(names) > _MOST_TESTS else []
    return "<br>".join([*map(_in_cell, names[:_MOST_TESTS]), *more]) or "none"
