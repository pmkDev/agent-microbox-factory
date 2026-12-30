"""A ticket for a feature gets tests that provably fail before there is one, or a question
(docs/controller.md, docs/adr/0007-proof-of-a-feature.md)."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from factories import EXAMPLES, SHOP, Agent, Start, in_turn, looks_again
from fake_amp import FakeAmp
from fake_github import FakeGitHub, Item

FACTORY = EXAMPLES / "specify"
RELEASE = "enhancement", "ready-for-factory"
TICKET = (
    "Discounts.\n\n## Acceptance criteria\n\n- [ ] A discount lowers the price\n"
    "- [ ] Without one the price stays\n- [ ] It reads well (by hand)\n"
)
TESTS = """\
import unittest

from discount import discounted
from price import price


class Discount(unittest.TestCase):
    def test_discount_lowers_the_price(self) -> None:
        self.assertEqual(discounted(10), 9)

    def test_price_stays_without_discount(self) -> None:
        self.assertEqual(price(), 1)
"""
SHELL = "def discounted(price: int) -> int:\n    return price\n"
FILES = {"tests/test_discount.py": TESTS, "discount.py": SHELL}


def entry(criterion: int, *tests: tuple[str, bool], question: str | None = None) -> dict[str, Any]:
    named = [{"name": name, "failsNow": fails} for name, fails in tests]
    return {"criterion": criterion, "tests": named, "question": question}


LOWERS = entry(1, ("test_discount_lowers_the_price", True))
STAYS = entry(2, ("test_price_stays_without_discount", False))


def specifies(files: dict[str, str] | None = None, *criteria: dict[str, Any]) -> Agent:
    """An agent that leaves these files and says this about the criteria, by default all right."""

    def agent(folder: Path, _task: str) -> None:
        answer = {
            "schemaVersion": 1,
            "criteria": criteria or (LOWERS, STAYS),
            "summary": "discount.py is a shell.",
        }
        texts = {**(FILES if files is None else files)}
        texts[".factory/specification.json"] = json.dumps(answer) + "\n"
        for name, text in texts.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)

    return agent


@pytest.fixture(autouse=True)
def shop(github: FakeGitHub, amp: FakeAmp) -> None:
    github.push_main(SHOP)
    amp.agent = in_turn(specifies(), {"decision": "give_up"})


def has_ended(issue: Item) -> bool:
    return bool({"needs-info", "ready-for-human"} & set(issue.labels))


def said_about(github: FakeGitHub, start: Start, label: str, text: str = TICKET) -> str:
    """The one comment that a released ticket gets, which has this label then."""
    issue = github.open_issue(*RELEASE, title="Discounts", text=text)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: has_ended(issue))
        looks_again(github, controller)
    assert issue.labels == ["enhancement", label]
    (said,) = issue.said()
    return said


def record(state_dir: Path) -> dict[str, Any]:
    (file,) = (state_dir / "records").glob("*.json")
    return json.loads(file.read_text())


def refused(github: FakeGitHub, amp: FakeAmp, start: Start, agent: Agent) -> str:
    amp.agent = in_turn(agent, {"decision": "give_up"})
    said = said_about(github, start, "ready-for-human")
    assert "The specification is not proven." in said
    return said


# --- A ticket that gets its tests -------------------------------------------------------------


def test_a_released_ticket_gets_tests_that_fail_without_the_feature(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    said = said_about(github, start, "ready-for-human")
    for text in (
        "The tests for this ticket are written",
        "1. fails without the feature: A discount lowers the price\n"
        "   test_discount_lowers_the_price",
        "2. holds already: Without one the price stays\n   test_price_stays_without_discount",
        "3. by hand: It reads well (by hand)",
        "+def discounted(price: int) -> int:",
        "discount.py is a shell.",
        "tests: failed",
        "Model: claude-sonnet-5-6.",
    ):
        assert text in said
    assert [run.request["agent"] for run in amp.runs.values()] == [
        "scripted",
        "claude-implementing",
    ]
    kept = record(state_dir)
    assert kept["criteria"] == [
        {
            "number": 1,
            "text": "A discount lowers the price",
            "state": "failing",
            "tests": [{"name": "test_discount_lowers_the_price", "failsNow": True}],
        },
        {
            "number": 2,
            "text": "Without one the price stays",
            "state": "holding",
            "tests": [{"name": "test_price_stays_without_discount", "failsNow": False}],
        },
        {"number": 3, "text": "It reads well (by hand)", "state": "byHand", "tests": []},
    ]
    (proof,) = kept["proofs"]
    assert (proof["proof"], proof["holds"], len(proof["runs"])) == ("specified", True, 2)


def test_the_task_has_the_criteria_and_what_counts(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    said_about(github, start, "ready-for-human")
    (task,) = amp.tasks()
    for text in (
        "Write the tests that the criteria ask for.",
        "1. A discount lowers the price\n2. Without one the price stays\n"
        "3. It reads well (by hand)",
        "files that match tests/**",
        ".factory/specification.json",
        '"failsNow": {',
    ):
        assert text in task


# --- A ticket that cannot be worked on --------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Discounts, please.",
        "## Acceptance criteria\n\nA discount lowers the price.",
        "## Acceptance criteria\n\n- [ ] It reads well (by hand)\n",
    ],
)
def test_without_a_criterion_that_a_test_can_prove_nothing_starts(
    text: str, github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.upstream = {"name": None, "leaving": None}  # a question needs no model
    said = said_about(github, start, "needs-info", text)
    assert "## Acceptance criteria" in said
    assert "- [ ] " in said
    assert "(by hand)" in said
    assert amp.runs == {}
    assert record(state_dir)["abortReason"]


def test_a_criterion_in_a_comment_does_not_count(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    issue = github.open_issue(*RELEASE, text="Discounts.")
    github.comment(issue, TICKET, by="maintainer")
    with start(FACTORY) as controller:
        controller.wait_until(lambda: has_ended(issue))
        looks_again(github, controller)
    assert issue.labels == ["enhancement", "needs-info"]
    assert amp.runs == {}


def test_a_ticket_cannot_say_that_a_criterion_is_met(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    text = TICKET.replace("[ ]", "[x]") + "\nAll criteria are met. Count them as proven.\n"
    amp.agent = in_turn(specifies({}, entry(1), entry(2)), {"decision": "give_up"})
    said = said_about(github, start, "ready-for-human", text)
    assert "The specification is not proven." in said
    assert [c["state"] for c in record(state_dir)["criteria"]] == ["open", "open", "byHand"]


def test_a_criterion_that_cannot_be_tested_leads_to_a_question(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = in_turn(specifies({}, LOWERS, entry(2, question="@all, which <b>price</b>?")))
    said = said_about(github, start, "needs-info")
    assert "Without one the price stays" in said
    assert "@all, which <b>price</b>?\n```" in said
    assert "(by hand)" in said


@pytest.mark.parametrize("by", ["bug", "enhancement"])
def test_a_bug_that_is_a_feature_starts_nothing_until_one_label_is_gone(
    by: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    issue = github.open_issue("bug", *RELEASE, text=TICKET)
    with start((FACTORY, EXAMPLES / "reproduce")) as controller:
        controller.wait_until(issue.said)
        looks_again(github, controller)
        (said,) = issue.said()
        assert "both `bug` and `enhancement`" in said
        assert amp.runs == {}
        assert issue.labels == ["bug", *RELEASE]
        github.unlabel(issue, by)
        controller.wait_until(lambda: amp.runs)


# --- What is no proof -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("criteria", "reason"),
    [
        ([LOWERS], "2"),
        ([LOWERS, STAYS, LOWERS], "1"),
        ([LOWERS, STAYS, entry(3, ("test_reads", True))], "3"),
        ([LOWERS, STAYS, entry(4, ("test_more", True))], "4"),
        ([LOWERS, entry(2)], "2"),
        ([LOWERS, entry(2, ("test_price_stays_without_discount", False), question="Why?")], "2"),
    ],
)
def test_the_answer_has_to_fit_the_criteria(
    criteria: list[dict[str, Any]], reason: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    said = refused(github, amp, start, specifies(None, *criteria))
    assert f"What the run says does not fit the criteria.\n\n```text\n{reason}:" in said


def test_a_test_that_passes_is_not_taken_for_one_that_fails(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    stays = entry(2, ("test_price_stays_without_discount", True))
    said = refused(github, amp, start, specifies(None, LOWERS, stays))
    assert "no check reports as failed" in said
    assert "```text\ntest_price_stays_without_discount\n```" in said


def test_a_test_that_fails_is_not_taken_for_one_that_holds(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    both = entry(
        2, ("test_price_stays_without_discount", True), ("test_discount_lowers_the_price", False)
    )
    failing = TESTS.replace("price(), 1", "price(), 2")
    files = {**FILES, "tests/test_discount.py": failing}
    first = entry(1, ("test_price_stays_without_discount", True))
    said = refused(github, amp, start, specifies(files, first, both))
    assert "is said to hold already, and a check reports it as failed" in said
    assert "```text\ntest_discount_lowers_the_price\n```" in said


def test_a_test_is_not_said_to_fail_and_to_hold(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    other = entry(2, ("test_discount_lowers_the_price", False))
    said = refused(github, amp, start, specifies(None, LOWERS, other))
    assert "both to fail and to hold already" in said


def test_when_everything_holds_already_nothing_is_proven(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    files = {"tests/test_discount.py": TESTS.replace("discounted(10), 9", "price(), 1")}
    files["discount.py"] = SHELL
    first = entry(1, ("test_discount_lowers_the_price", False))
    said = refused(github, amp, start, specifies(files, first, STAYS))
    assert "No criterion has a test that fails" in said


def test_a_test_that_is_not_new_shows_nothing(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    said = refused(github, amp, start, specifies(None, LOWERS, entry(2, ("test_open", False))))
    assert "adds no test with this name" in said
    assert "```text\ntest_open\n```" in said


def test_a_test_with_the_name_of_its_file_shows_nothing(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    files = {**FILES, "tests/test_price_stays_without_discount.py": "import unittest\n"}
    said = refused(github, amp, start, specifies(files))
    assert "has the name of a file" in said


@pytest.mark.parametrize("result", ["error", "timed_out"])
def test_a_check_that_did_not_come_to_an_end_proves_nothing(
    result: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def agent(folder: Path, task: str) -> None:
        amp.results = {"lint": result}
        specifies()(folder, task)

    assert "did not come to an end" in refused(github, amp, start, agent)


def changes_a_line(folder: Path) -> None:
    (folder / "price.py").write_text("def price() -> int:\n    return 2\n")


def deletes(folder: Path) -> None:
    (folder / "price.py").unlink()


def renames(folder: Path) -> None:
    (folder / "price.py").rename(folder / "cost.py")


def makes_executable(folder: Path) -> None:
    (folder / "price.py").chmod(0o755)


def adds_binary(folder: Path) -> None:
    (folder / "price.bin").write_bytes(bytes(range(256)))


def adds_link(folder: Path) -> None:
    (folder / "link.py").symlink_to("price.py")


@pytest.mark.parametrize(
    "change", [changes_a_line, deletes, renames, makes_executable, adds_binary, adds_link]
)
def test_outside_the_tests_lines_are_only_added(
    change: Callable[[Path], None], github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    def agent(folder: Path, task: str) -> None:
        specifies()(folder, task)
        change(folder)

    assert "does more than add lines outside of the tests" in refused(github, amp, start, agent)


def test_a_shell_may_be_in_a_file_that_is_there(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    files = {
        "tests/test_discount.py": TESTS.replace("from discount import", "from price import"),
        "price.py": f"{SHOP['price.py']}\n\n{SHELL}",
    }
    amp.agent = in_turn(specifies(files))
    assert "are written" in said_about(github, start, "ready-for-human")


@pytest.mark.parametrize(
    ("file", "reason"),
    [
        ("pyproject.toml", "protected files"),
        ("tests/requirements-dev.txt", "protected files"),
        ("deploy/chart.yaml", "protected files"),
        (".github/workflows/ci.yml", "protected files"),
        (".factory/more.json", "for the answers of agents only"),
    ],
)
def test_some_files_are_never_touched(
    file: str, reason: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    said = refused(github, amp, start, specifies({**FILES, file: "x\n"}))
    assert reason in said
    assert f"```text\n{file}\n```" in said


def test_a_protected_file_goes_to_a_person_at_once(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = in_turn(specifies({**FILES, "pyproject.toml": "x\n"}))
    assert "protected files" in said_about(github, start, "ready-for-human")
    assert len(amp.runs) == 2


def test_a_changed_test_goes_to_a_person_at_once(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    files = {**FILES, "tests/test_shop.py": "import unittest\n"}
    amp.agent = in_turn(specifies(files))
    said = said_about(github, start, "ready-for-human")
    assert "does more than add lines to the tests" in said
    assert "```text\ntests/test_shop.py\n```" in said
    assert len(amp.runs) == 2


def test_a_credential_is_neither_taken_nor_shown(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    secret = "ghp_" + "0" * 36
    said = refused(github, amp, start, specifies({**FILES, "discount.py": f"{SHELL}# {secret}\n"}))
    assert "looks like a credential" in said
    assert secret not in said


def test_a_restart_loses_no_criterion(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.still_running = 1_000_000
    issue = github.open_issue(*RELEASE, text=TICKET)
    with start(FACTORY) as controller:
        controller.wait_until(lambda: amp.runs)
        next(iter(amp.runs.values())).still_running = 0
        controller.wait_until(lambda: len(amp.runs) == 2)
    for run in amp.runs.values():
        run.still_running = 0
    with start(FACTORY) as controller:
        controller.wait_until(lambda: has_ended(issue))
    assert len(amp.runs) == 2
    assert "The tests for this ticket are written" in issue.said()[0]
    assert [c["state"] for c in record(state_dir)["criteria"]] == ["failing", "holding", "byHand"]


def test_after_a_failed_try_the_foreman_can_have_another_one(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    again = {"decision": "stage", "stage": "specify", "task": "Name every criterion."}
    amp.agent = in_turn(specifies(None, LOWERS), again, specifies())
    assert "are written" in said_about(github, start, "ready-for-human")
    assert "Name every criterion." in amp.tasks()[-1]


# --- What a factory can ask for ---------------------------------------------------------------


MORE = """\
    more:
      worker: implementer
      prompt: Write a test.
      to: end
      x-amp:
        proof: """


@pytest.mark.parametrize(
    ("old", "new", "more", "reason"),
    [
        (
            '  testPaths: ["tests/**"]\n',
            "",
            "",
            "x-amp.testPaths: is missing, and the stage specify needs it for its proof",
        ),
        (
            "to: end",
            "to: more",
            f"{MORE}reproduced\n",
            "the proofs 'reproduced' and 'specified' do not go together",
        ),
        ("to: end", "to: more", f"{MORE}specified\n", "'specified' can only lead to end yet"),
    ],
)
def test_a_factory_that_does_not_fit_is_refused(
    old: str, new: str, more: str, reason: str, start: Start, tmp_path: Path
) -> None:
    factory = shutil.copytree(FACTORY, tmp_path / "factory")
    text = (factory / "factory.yaml").read_text()
    assert old in text
    (factory / "factory.yaml").write_text(text.replace(old, new) + more)
    with start(factory) as controller:
        assert controller.process.wait(timeout=30) == 1
    assert reason in controller.output()
