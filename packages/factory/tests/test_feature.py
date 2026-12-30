"""The feature factory of this repository, for the platform: from a ticket to a pull request that is
ready, next to the other two factories."""

from pathlib import Path
from typing import Any

import pytest
from factories import (
    BUILT,
    FEATURE_FILES,
    REWORKED,
    SHELL,
    SHIPPED,
    SHOP,
    TICKET,
    Agent,
    Start,
    attempts,
    builds,
    fixes,
    for_the_shop,
    in_turn,
    leaves,
    looks_again,
    specifies,
)
from factory.cli import main
from factory.plan import load_plan
from fake_amp import FakeAmp
from fake_github import FakeGitHub, Item, Pull
from interface_client import Interface
from test_cost import costs

FINDING = {
    "file": "discount.py",
    "line": 2,
    "problem": "It rounds down.",
    "consequence": "The shop gets less.",
    "mustFix": True,
}
IN_TEST = {**FINDING, "file": "tests/test_discount.py", "problem": "The test proves nothing."}
BETTER = {"discount.py": "def discounted(price: int) -> int:\n    return round(price * 0.9)\n"}
MINOR: dict[str, Any] = {"problem": "No comment.", "mustFix": False}
MORE_RUNS = "--max-runs-per-work-item", "30"


def the_shop(name: str, folder: Path) -> Path:
    factory = for_the_shop(name, folder)
    file = factory / "factory.yaml"
    text = file.read_text()
    if name != "review":
        assert text.count("- workers/sandbox/test/**") == 1
    file.write_text(text.replace("- workers/sandbox/test/**", "- tests/**"))
    return factory


@pytest.fixture
def factories(github: FakeGitHub, amp: FakeAmp, tmp_path: Path) -> tuple[Path, ...]:
    """All that this repository ships, for the repository of the fake."""
    github.push_main(SHOP)
    amp.usage = costs(0.1)  # with an unknown cost the limit in dollars ends the work
    return tuple(the_shop(name, tmp_path) for name in ("feature", "bugfix", "review"))


def reworks(files: dict[str, str] | None = None) -> Agent:
    """An agent that finds the feature and leaves these files."""

    def agent(folder: Path, task: str) -> None:
        assert (folder / "discount.py").read_text() == BUILT["discount.py"]
        (folder / "discount.py").write_text(SHELL)
        builds(BETTER if files is None else files)(folder, task)

    return agent


def work(github: FakeGitHub, start: Start, factories: tuple[Path, ...]) -> tuple[Item, Pull, str]:
    issue = github.open_issue("enhancement", "ready-for-factory", title="Discounts", text=TICKET)
    with start(factories, *MORE_RUNS) as controller:
        controller.wait_until(lambda: issue.said() and "in-progress" not in issue.labels)
        looks_again(github, controller)
    (said,) = issue.said()
    assert github.pulls, said
    (pull,) = github.pulls.values()
    assert issue.labels == ["enhancement", "ready-for-human"]
    return issue, pull, said


def test_the_check_command_accepts_the_feature_factory(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", str(SHIPPED / "feature")]) == 0
    assert "accepted" in capsys.readouterr().out


def test_a_ticket_becomes_a_pull_request_that_is_ready_after_a_rework(
    github: FakeGitHub, amp: FakeAmp, start: Start, factories: tuple[Path, ...]
) -> None:
    amp.agent = in_turn(
        specifies(), leaves(), builds(), leaves(FINDING), reworks(), leaves({**FINDING, **MINOR})
    )
    _, pull, said = work(github, start, factories)
    assert not pull.draft
    assert f"The pull request #{pull.number} is ready. New tests fail without the feature" in said
    assert "after 1 round of rework" in said
    log = github.show("log", "--reverse", "--format=%s", f"{github.main}..{pull.head}")
    assert log.splitlines() == [
        "Add the tests for the feature of issue 1",
        "Build the feature of issue 1",
        "Rework the feature of issue 1, round 1",
    ]
    assert github.show("show", f"{pull.head}:discount.py") == BETTER["discount.py"]
    (comment,) = pull.said()
    assert "the same proof as the feature" in comment
    for text in (pull.text, comment, said):
        assert f"_Factory `{load_plan(factories[0]).fingerprint}`, controller " in text
    task = amp.tasks()[4]
    assert "Rework the feature after its review." in task
    assert "It rounds down." in task


def test_without_a_finding_that_must_be_fixed_the_draft_is_ready_at_once(
    github: FakeGitHub, amp: FakeAmp, start: Start, factories: tuple[Path, ...]
) -> None:
    amp.agent = in_turn(specifies(), leaves(), builds(), leaves())
    _, pull, _ = work(github, start, factories)
    assert not pull.draft
    assert pull.said() == []


def test_findings_in_tests_alone_go_to_a_person_without_a_rework(
    github: FakeGitHub, amp: FakeAmp, start: Start, factories: tuple[Path, ...]
) -> None:
    amp.agent = in_turn(specifies(), leaves(), builds(), leaves(IN_TEST))
    _, pull, said = work(github, start, factories)
    assert pull.draft
    assert "The test proves nothing." in said
    assert len(amp.by_agents()) == 4


def test_after_two_rounds_a_person_gets_the_open_findings(
    github: FakeGitHub, amp: FakeAmp, start: Start, factories: tuple[Path, ...]
) -> None:
    def reworks_again(folder: Path, task: str) -> None:
        (folder / "discount.py").write_text(SHELL)
        builds({"discount.py": f"{BETTER['discount.py']}\n"})(folder, task)

    found = leaves(FINDING)
    amp.agent = in_turn(
        specifies(), leaves(), builds(), found, reworks(), found, reworks_again, found
    )
    _, pull, said = work(github, start, factories)
    assert pull.draft
    assert "It rounds down." in said


def test_a_rework_that_touches_a_test_is_not_pushed(
    github: FakeGitHub, amp: FakeAmp, start: Start, factories: tuple[Path, ...]
) -> None:
    touches = reworks({**BETTER, "tests/test_discount.py": ""})
    amp.agent = in_turn(specifies(), leaves(), builds(), leaves(FINDING), touches)
    _, pull, said = work(github, start, factories)
    assert pull.draft
    assert "The feature touches tests." in said
    assert github.show("show", f"{pull.head}:discount.py") == BUILT["discount.py"]


def test_the_three_factories_work_in_one_controller(
    github: FakeGitHub, amp: FakeAmp, start: Start, factories: tuple[Path, ...]
) -> None:
    def by_task(folder: Path, task: str) -> None:
        about_bug = "asked for this bug" in task
        for sign, agent in (
            ("Write one test that fails", attempts()),
            ("Fix the bug at its cause", fixes(REWORKED)),
            ("Write the tests that show", specifies(FEATURE_FILES)),
            ("Build the feature that", builds()),
        ):
            if sign in task:
                return agent(folder, task)
        assert not about_bug
        return leaves()(folder, task)

    amp.agent = by_task
    bug = github.open_issue("bug", "ready-for-factory")
    ticket = github.open_issue("enhancement", "ready-for-factory", text=TICKET)
    with start(factories, *MORE_RUNS) as controller:
        controller.wait_until(
            lambda: all("ready-for-human" in issue.labels for issue in (bug, ticket))
        )
    assert sorted(pull.closes for pull in github.pulls.values()) == [[1], [2]]
    assert not any(pull.draft for pull in github.pulls.values())


def test_an_issue_that_becomes_a_ticket_during_its_work_waits_until_that_has_ended(
    github: FakeGitHub, amp: FakeAmp, start: Start, factories: tuple[Path, ...]
) -> None:
    issue = github.open_issue("bug", "ready-for-factory", text=TICKET)

    def meanwhile(folder: Path, task: str) -> None:
        github.unlabel(issue, "bug")
        github.label(issue, "enhancement")
        github.label(issue, "ready-for-factory")
        fixes()(folder, task)

    seen = list[int]()

    def specifies_now(folder: Path, task: str) -> None:
        seen.append(len(issue.said()))
        specifies()(folder, task)

    amp.agent = in_turn(
        attempts(), meanwhile, leaves(), specifies_now, leaves(), builds(), leaves()
    )
    with start(factories, *MORE_RUNS) as controller:
        controller.wait_until(lambda: seen)
    # The report on the bug was there before.
    assert seen == [1]


def test_the_page_gets_its_limits_stages_rounds_and_cost(
    github: FakeGitHub, amp: FakeAmp, start: Start, factories: tuple[Path, ...], tmp_path: Path
) -> None:
    folder = tmp_path / "page"
    folder.mkdir()
    interface = Interface(folder / "controller.sock")
    weak = leaves({**IN_TEST, "problem": "Any price would do."})
    amp.agent = in_turn(
        specifies(), weak, specifies(), leaves(), builds(), leaves(FINDING), reworks(), leaves()
    )
    github.open_issue("enhancement", "ready-for-factory", text=TICKET)
    with start(factories, *MORE_RUNS, "--interface", str(interface.path)) as controller:
        controller.wait_until(
            lambda: any(i["kind"] == "issue" and i["endedAt"] for i in interface.items())
        )
        overview = interface.overview()
    limits = next(f["limits"] for f in overview["factories"] if "Feature" in f["name"])
    assert (limits["runsPerWorkItem"], limits["dollarsPerWorkItem"]) == (30, 10)
    assert (limits["correctionRounds"], limits["reworkRounds"]) == (2, 2)
    item = next(i for i in overview["workItems"] if i["kind"] == "issue")
    stages = "baseline", "specify", "agree", "specify", "agree", "build", "rework"
    assert tuple(run["stage"] for run in item["runs"]) == stages
    assert [found["mustFix"] for found in item["testReviews"]] == [1, 0]
    assert item["reworkRounds"] == 1
    assert item["cost"]["usd"] == pytest.approx(0.7)
    assert not item["cost"]["incomplete"]


def test_its_models_and_limits_are_those_that_were_decided() -> None:
    plan = load_plan(SHIPPED / "feature")
    models = {stage.name: stage.model for stage in plan.stages if stage.proof != "reviewed"}
    assert models == {
        "specify": "claude-sonnet-5-6",
        "agree": "claude-opus-5-6",
        "build": "claude-sonnet-5-6",
        "rework": "claude-sonnet-5-6",
    }
    assert plan.foreman.model == "claude-opus-5-6"
    assert (plan.limits.runs, plan.limits.dollars) == (30, 10)
    assert (plan.limits.correction_rounds, plan.limits.rework_rounds) == (2, 2)


def test_it_touches_what_the_bugfix_factory_may_touch() -> None:
    feature, bugfix = (load_plan(SHIPPED / name) for name in ("feature", "bugfix"))
    assert feature.test_paths == bugfix.test_paths
    assert feature.protected_paths == bugfix.protected_paths
    assert feature.repositories == bugfix.repositories
