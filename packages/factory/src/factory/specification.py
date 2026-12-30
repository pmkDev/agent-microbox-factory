"""Whether the tests for a ticket prove something before its feature exists: judged by facts about
the run, not by what the agent says about them (docs/adr/0007-proof-of-a-feature.md).
"""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from factory.amp import Check
from factory.answer import NoAnswerError, read_answer, schema_text
from factory.criteria import Criterion, CriterionState
from factory.definitions import lost_tests
from factory.findings import as_text
from factory.labels import NEEDS_INFO
from factory.patch import Change, UnreadablePatchError, matching, read_patch
from factory.proof import (
    ALWAYS_PROTECTED,
    CREDENTIAL_ADDED,
    Outcome,
    Proof,
    adds_credential,
    has_ended,
    is_new,
    joined,
    mentions_failure,
    reports,
    shown_checks,
    shown_patch,
    shown_paths,
)

SPECIFICATION_FILE = ".factory/specification.json"
_SCHEMA = "specification.schema.json"
_ANSWER = (SPECIFICATION_FILE, '"failsNow"', '"changedTests"')
_IN_WORDS = {
    "failing": "fails without the feature",
    "holding": "holds already",
    "byHand": "by hand",
}
_EXAMPLE = """\
## Acceptance criteria

- [ ] `shop list --sold` shows only what is sold
- [ ] Without the option the list stays as it is
- [ ] The help text is easy to understand (by hand)"""


@dataclass(frozen=True)
class _Entry:
    """What the agent says about one criterion."""

    criterion: int
    # The names, and whether each fails now.
    tests: tuple[tuple[str, bool], ...]
    question: str | None


def specification_schema() -> str:
    return schema_text(_SCHEMA)


def no_criteria(criteria: Sequence[Criterion]) -> Outcome | None:
    """The question that a ticket gets instead of any run, or None when a test can prove something
    about it."""
    if any(not one.by_hand for one in criteria):
        return None
    reason = (
        "Every acceptance criterion of this ticket is marked with `(by hand)`, so no test could "
        "prove anything about the feature."
        if criteria
        else "This ticket has no acceptance criteria that the factory can read."
    )
    text = (
        f"{reason} Nothing was started.\n\n"
        "The factory reads the items with a checkbox under the heading `Acceptance criteria` in "
        "the issue's text, not in a comment. It reads none when a part of the text may be hidden, "
        "for example by a footnote, a table or an image in the list, or HTML other than comments "
        "and plain tags such as `<details>`. At least one has to be something that a test can "
        "prove. One that only a person can check ends with `(by hand)`. For example:\n\n"
        f"{as_text(_EXAMPLE)}"
    )
    return Outcome(text, NEEDS_INFO, aborted=reason)


def judge_specification(
    patch: bytes,
    checks: Sequence[Check],
    outputs: Mapping[str, str],
    criteria: Sequence[Criterion],
    test_paths: Sequence[str],
    protected_paths: Sequence[str],
) -> Outcome:
    """What the run of a worker proves that was to write the tests for a ticket, and shells where
    these need them. The checks passed on the start commit: without that, nobody asks."""
    try:
        answer = read_answer(patch.decode(errors="replace"), SPECIFICATION_FILE, _SCHEMA)
        everything = read_patch(patch.decode(errors="surrogateescape"))
    except NoAnswerError as error:
        return _unproven("The run did not say what came of it.", as_text(str(error)))
    except UnreadablePatchError as error:
        return _unproven("The patch of the run cannot be read.", as_text(str(error)))
    changes = [change for change in everything if change.paths != frozenset({SPECIFICATION_FILE})]
    said = f"**What the agent says about it**\n\n{as_text(answer['summary'])}"
    if refused := _wrong_files(changes, test_paths, protected_paths):
        return replace(refused, text=f"{refused.text}\n\n{said}")
    entries = [_entry(entry) for entry in answer["criteria"]]
    changed = sorted({(one["file"], int(one["criterion"])) for one in answer["changedTests"]})
    wrong = [*_not_fitting(entries, criteria), *_wrong_changes(changed, changes, criteria)]
    if wrong:
        reason = "What the run says does not fit the criteria."
        return _unproven(reason, shown_paths(wrong), said)
    if asked := [entry for entry in entries if entry.question is not None]:
        return _question(asked, criteria, said)

    if adds_credential(changes):
        return _unproven(CREDENTIAL_ADDED, said)
    shown = f"**The tests, and what they need to run**\n\n{shown_patch(changes)}"
    if wrong_names := _wrong_names(entries, changes, test_paths):
        reason, names = wrong_names
        return _unproven(reason, shown_paths(names), said, shown)
    if not checks:
        return _unproven("AMP ran no checks on the patch.", said, shown)
    if unfinished := [check for check in checks if not has_ended(check)]:
        reason = "A check did not come to an end, so nothing is proven."
        return _unproven(reason, shown_checks(checks, unfinished, outputs), said, shown)
    failed = [check for check in checks if check.result == "failed"]
    results = shown_checks(checks, failed, outputs)
    if wrong_results := _wrong_results(entries, [outputs.get(c.name, "") for c in failed], changes):
        reason, names = wrong_results
        return _unproven(reason, shown_paths(names), results, said, shown)
    states = _states(entries, criteria)
    if not any(one.state == "failing" for one in states):
        reason = (
            "No criterion has a test that fails, so nothing shows what the feature is to add. It "
            "may be there already."
        )
        return _unproven(reason, _shown(states), results, said, shown)
    proven = (
        "The tests for this ticket are written, and they fail where they have to: the feature is "
        "not there yet. Whether each test shows its criterion is for people to judge."
    )
    what_changed = [_shown_changes(changed, criteria)] if changed else []
    return Outcome(
        "\n\n".join([proven, _shown(states), *what_changed, said, shown, results]),
        proof=Proof(True),
        patch=joined(changes),
        criteria=states,
        changed_tests=tuple(changed),
    )


def _entry(entry: dict[str, Any]) -> _Entry:
    tests = tuple((test["name"], bool(test["failsNow"])) for test in entry["tests"])
    # JSON has no whole numbers of its own: 1.0 is one for the schema.
    return _Entry(int(entry["criterion"]), tests, entry["question"])


def _wrong_files(
    changes: Sequence[Change], test_paths: Sequence[str], protected_paths: Sequence[str]
) -> Outcome | None:
    paths = {path for change in changes for path in change.paths}
    if protected := matching(paths, [*ALWAYS_PROTECTED, *protected_paths]):
        return _for_a_person("The patch touches protected files.", protected)
    if own := sorted(path for path in paths if path.split("/")[0] == ".factory"):
        reason = "The patch touches .factory/, which is for the answers of agents only."
        return _unproven(reason, shown_paths(own))
    tests = [change for change in changes if matching(change.paths, test_paths)]
    if gone := sorted(path for c in tests if not c.is_about_lines for path in c.paths):
        reason = (
            "The patch deletes or renames a file with tests, or does something else to it than "
            "change its lines."
        )
        return _for_a_person(reason, gone)
    if lost := sorted(f"{next(iter(c.paths))}: {name}" for c in tests for name in lost_tests(c)):
        return _for_a_person("The patch takes a test away from a file.", lost)
    more = {path for change in changes if not change.only_adds for path in change.paths}
    if elsewhere := sorted(more - set(matching(more, test_paths))):
        reason = "The patch does more than add lines outside of the tests."
        return _unproven(reason, shown_paths(elsewhere))
    return None


def _wrong_changes(
    named: Sequence[tuple[str, int]], changes: Sequence[Change], criteria: Sequence[Criterion]
) -> Iterator[str]:
    """`named` are the files that the agent says it changed, each with a criterion. What is not
    only added to is a file with tests here."""
    changed = {path for change in changes if not change.only_adds for path in change.paths}
    for file in sorted(changed - {file for file, _ in named}):
        yield f"{file}: lines of it are changed or removed, and no criterion is named for it"
    for file in sorted({file for file, _ in named} - changed):
        yield f"{file}: is said to be changed, and none of its lines is"
    for number in sorted({number for _, number in named} - {one.number for one in criteria}):
        yield f"{number}: there is no such criterion"


def _not_fitting(entries: Sequence[_Entry], criteria: Sequence[Criterion]) -> Iterator[str]:
    to_test = {one.number for one in criteria if not one.by_hand}
    by_hand = {one.number for one in criteria if one.by_hand}
    named = [entry.criterion for entry in entries]
    for number in sorted(to_test - set(named)):
        yield f"{number}: nothing is said about it"
    for number in sorted(set(named)):
        if number in by_hand:
            yield f"{number}: is to be checked by hand"
        elif number not in to_test:
            yield f"{number}: there is no such criterion"
        elif named.count(number) > 1:
            yield f"{number}: is there more than once"
    for entry in entries:
        if bool(entry.tests) == (entry.question is not None):
            yield f"{entry.criterion}: needs either tests or a question"


def _question(asked: Sequence[_Entry], criteria: Sequence[Criterion], said: str) -> Outcome:
    texts = {one.number: one.text for one in criteria}
    reason = "Not every acceptance criterion can be tested as it is."
    questions = [
        f"**Criterion {entry.criterion}**\n\n"
        f"{as_text(f'{texts[entry.criterion]}\n\n{entry.question}')}"
        for entry in asked
    ]
    advice = (
        "Change the criterion in the issue's text so that a test can show it, or end it with "
        "`(by hand)` when a person is to check it."
    )
    text = "\n\n".join([reason, *questions, advice, said])
    # Only a person can change a criterion, so no other run is of use.
    return Outcome(text, NEEDS_INFO, aborted=reason, proof=Proof(False, reason), is_final=True)


def _wrong_names(
    entries: Sequence[_Entry], changes: Sequence[Change], test_paths: Sequence[str]
) -> tuple[str, list[str]] | None:
    tests = [test for entry in entries for test in entry.tests]
    names = sorted({name for name, _ in tests})
    if both := [name for name in names if {(name, True), (name, False)} <= set(tests)]:
        return "A test is said both to fail and to hold already.", both
    of_tests = [change for change in changes if matching(change.paths, test_paths)]
    if old := [name for name in names if not is_new(name, of_tests)]:
        return "The patch adds no test with this name.", old
    parts = {part for change in changes for path in change.paths for part in path.split("/")}
    files = parts | {part.partition(".")[0] for part in parts}
    if same := [name for name in names if name in files]:
        return "A test has the name of a file, so its name in a check says nothing.", same
    return None


def _wrong_results(
    entries: Sequence[_Entry], failed: Sequence[str], changes: Sequence[Change]
) -> tuple[str, list[str]] | None:
    """`failed` is what the checks that failed printed."""
    tests = {test for entry in entries for test in entry.tests}
    passing = sorted(
        name
        for name, fails in tests
        if fails and not any(reports(name, output, changes, _ANSWER) for output in failed)
    )
    if passing:
        return "There is a test that is said to fail, and that no check reports as failed.", passing
    failing = sorted(
        name
        for name, fails in tests
        if not fails and any(mentions_failure(name, output) for output in failed)
    )
    if failing:
        return "A test is said to hold already, and a check reports it as failed.", failing
    return None


def _states(entries: Sequence[_Entry], criteria: Sequence[Criterion]) -> tuple[CriterionState, ...]:
    tests = {entry.criterion: entry.tests for entry in entries}
    return tuple(
        CriterionState(one, "byHand")
        if one.by_hand
        else CriterionState(
            one,
            "failing" if any(fails for _, fails in tests[one.number]) else "holding",
            tests[one.number],
        )
        for one in criteria
    )


def _shown(states: Sequence[CriterionState]) -> str:
    return f"**The acceptance criteria**\n\n{as_text(in_words(states))}"


def in_words(states: Sequence[CriterionState]) -> str:
    """Each criterion with its state and its tests."""
    lines = list[str]()
    for one in states:
        number, text = one.criterion.number, one.criterion.text
        lines.append(f"{number}. {_IN_WORDS[one.state]}: {text}")
        is_mixed = len({fails for _, fails in one.tests}) > 1
        lines += [
            f"   {name}{' (holds already)' if is_mixed and not fails else ''}"
            for name, fails in one.tests
        ]
    return "\n".join(lines)


def changes_in_words(changed: Sequence[tuple[str, int]], criteria: Sequence[Criterion]) -> str:
    """Each file with tests that were there and are changed, with its criterion."""
    texts = {one.number: one.text for one in criteria}
    return "\n".join(f"{file}\n   for {number}. {texts[number]}" for file, number in changed)


def _shown_changes(changed: Sequence[tuple[str, int]], criteria: Sequence[Criterion]) -> str:
    return (
        "**Tests that were there and are changed**\n\nRead whether the criterion asks for it.\n\n"
        f"{as_text(changes_in_words(changed, criteria))}"
    )


def _unproven(reason: str, *parts: str) -> Outcome:
    text = "\n\n".join(["The specification is not proven.", reason, *parts])
    return Outcome(text, aborted=reason, proof=Proof(False, reason))


def _for_a_person(reason: str, paths: Sequence[str]) -> Outcome:
    return replace(_unproven(reason, shown_paths(paths)), is_final=True)
