"""What work costs, and the limit for it (docs/controller.md)."""

import json
from pathlib import Path
from typing import Any

import pytest
from factories import (
    EXAMPLES,
    SHOP,
    Start,
    attempts,
    leaves,
    limited_attempts,
    looks_again,
    review_factory,
)
from fake_amp import FakeAmp
from fake_github import FakeGitHub
from interface_client import Interface

RELEASE = "bug", "ready-for-factory"
FOUND_NOTHING = attempts({}, test=None)


def costs(usd: float | None, incomplete: str | None = None) -> dict[str, Any]:
    """A run's `usage`, as AMP's run interface has it."""
    return {
        "models": [],
        "cost_usd": usd,
        "free_of_charge": False,
        "prices_of": "2026-12-27",
        "incomplete": incomplete,
    }


def record(state_dir: Path) -> dict[str, Any]:
    (file,) = (state_dir / "records").glob("*.json")
    return json.loads(file.read_text())


def again(folder: Path, _task: str) -> None:
    """The foreman sends the work into another attempt, each time."""
    step = {"schemaVersion": 1, "decision": "stage", "stage": "reproduce", "task": "Again."}
    (folder / ".factory").mkdir()
    (folder / ".factory/step.json").write_text(json.dumps({**step, "reason": "Why not."}))


def goes_in_circles(folder: Path, task: str) -> None:
    (again if "step.json" in task else FOUND_NOTHING)(folder, task)


@pytest.mark.parametrize(
    ("usage", "of_a_run", "of_all"),
    [
        (costs(0.1), {"usd": 0.1, "incomplete": False}, {"usd": 0.2, "incomplete": False}),
        (costs(0), {"usd": 0, "incomplete": False}, {"usd": 0, "incomplete": False}),
        (
            costs(0.1, "an answer ended early"),
            {"usd": 0.1, "incomplete": True},
            {"usd": 0.2, "incomplete": True},
        ),
        (costs(None), {"usd": None, "incomplete": False}, {"usd": None, "incomplete": False}),
        # An older AMP.
        (None, {"usd": None, "incomplete": False}, {"usd": None, "incomplete": False}),
    ],
    ids=["known", "nothing", "at least", "no price", "not reported"],
)
def test_the_cost_of_runs_and_of_the_work_item_is_what_amp_reports(
    usage: dict[str, Any] | None,
    of_a_run: dict[str, Any],
    of_all: dict[str, Any],
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    state_dir: Path,
    tmp_path: Path,
) -> None:
    folder = tmp_path / "page"
    folder.mkdir()
    interface = Interface(folder / "controller.sock")
    github.push_main(SHOP)
    amp.agent, amp.usage = attempts(), usage
    github.open_issue(*RELEASE)
    with start(EXAMPLES / "reproduce", "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["endedAt"] for i in interface.items()))
        (item,) = interface.items()
    # The checks alone, and the reproduction.
    assert [run["cost"] for run in item["runs"]] == [of_a_run, of_a_run]
    assert item["cost"] == of_all
    assert record(state_dir)["cost"] == of_all


def test_work_without_a_run_that_has_ended_has_no_cost(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.usage, amp.still_running = costs(0.1), 1_000_000
    github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    assert record(state_dir)["cost"] is None


@pytest.mark.parametrize(
    ("limits", "options", "runs", "allowed"),
    [
        ("", [], 10, None),
        # The checks alone cost as much as each other run here.
        ("dollarsPerWorkItem: 1", [], 4, 1),
        ("dollarsPerWorkItem: 1", ["--max-dollars-per-work-item", "0.5"], 2, 0.5),
        ("dollarsPerWorkItem: 0.5", ["--max-dollars-per-work-item", "9"], 2, 0.5),
        ("", ["--max-dollars-per-work-item", "0.7"], 3, 0.7),
    ],
    ids=["none", "the factory's", "the operator's is lower", "the factory's is lower", "operator"],
)
def test_no_run_starts_after_the_limit_in_dollars(
    limits: str,
    options: list[str],
    runs: int,
    allowed: float | None,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    state_dir: Path,
    tmp_path: Path,
) -> None:
    github.push_main(SHOP)
    amp.agent, amp.usage = goes_in_circles, costs(0.25)
    issue = github.open_issue(*RELEASE)
    with start(limited_attempts(tmp_path, limits), *options) as controller:
        controller.wait_until(lambda: issue.said())
        looks_again(github, controller)
    (said,) = issue.said()
    kept = record(state_dir)
    if allowed is None:
        # The runs' own limit ended it: ten, and the checks alone.
        assert "allows no more runs" in said
        assert len(amp.runs) == 10
        return
    assert len(amp.runs) == runs
    assert f"cost ${runs * 0.25:.2f} so far, and the factory allows ${allowed:.2f}" in said
    # What came of it until then is there for the person who takes over.
    assert "Called price() and got 1." in said
    assert "ready-for-human" in issue.labels
    assert [(hit["limit"], hit["allowed"]) for hit in kept["limitsHit"]] == [
        ("dollarsPerWorkItem", allowed)
    ]
    assert "No further run was started." in kept["abortReason"]
    assert kept["cost"] == {"usd": runs * 0.25, "incomplete": False}


def test_with_a_limit_in_dollars_an_unknown_cost_ends_the_work(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path, tmp_path: Path
) -> None:
    github.push_main(SHOP)
    amp.agent, amp.usage = goes_in_circles, costs(None)
    issue = github.open_issue(*RELEASE)
    with start(limited_attempts(tmp_path, "dollarsPerWorkItem: 5")) as controller:
        controller.wait_until(lambda: "ready-for-human" in issue.labels)
    (said,) = issue.said()
    assert "No further run was started." in said
    assert "AMP does not know what its runs cost so far" in said
    assert "allows $5.00 for one work item" in said
    assert len(amp.runs) == 1
    assert record(state_dir)["cost"]["usd"] is None


def test_the_least_that_it_cost_counts_for_the_limit(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    github.push_main(SHOP)
    amp.agent, amp.usage = goes_in_circles, costs(0.25, "an answer ended early")
    issue = github.open_issue(*RELEASE)
    with start(limited_attempts(tmp_path, "dollarsPerWorkItem: 0.5")) as controller:
        controller.wait_until(lambda: issue.said())
    assert "Its runs cost at least $0.50 so far" in issue.said()[0]


def test_a_result_is_posted_whatever_it_cost(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    amp.agent, amp.usage = leaves(), costs(12.5)
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(review_factory(tmp_path, limits="{dollarsPerWorkItem: 1}")) as controller:
        controller.wait_until(lambda: pull.reviews)
    assert "No findings." in pull.reviews[0]["body"]


def test_a_start_of_which_amp_knows_no_run_may_have_cost_something(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path, tmp_path: Path
) -> None:
    """AMP forgets its runs when it restarts, so it may have been one. The work goes on."""
    amp.agent, amp.usage, amp.faults_before_start = leaves(), costs(0.25), 1
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(review_factory(tmp_path, limits="{dollarsPerWorkItem: 1}")) as controller:
        controller.wait_until(lambda: pull.reviews)
    assert "No findings." in pull.reviews[0]["body"]
    kept = record(state_dir)
    assert [run["status"] for run in kept["runs"]] == ["not_started", "succeeded"]
    assert kept["cost"] == {"usd": 0.25, "incomplete": True}


def test_what_it_cost_is_known_after_a_restart(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    github.push_main(SHOP)
    amp.agent, amp.usage = goes_in_circles, costs(0.25)
    factory = limited_attempts(tmp_path, "dollarsPerWorkItem: 0.5")

    def is_slow(folder: Path, task: str) -> None:
        amp.still_running = 1_000_000
        goes_in_circles(folder, task)

    amp.agent = is_slow
    issue = github.open_issue(*RELEASE)
    with start(factory) as controller:
        controller.wait_until(amp.by_agents)
        controller.wait_until(lambda: controller.output().count("started run") == 2)
    amp.by_agents()[0].still_running = 0
    with start(factory) as controller:
        controller.wait_until(lambda: issue.said())
    assert "Its runs cost $0.50 so far" in issue.said()[0]
    assert len(amp.runs) == 2


@pytest.mark.parametrize("dollars", ["0", "-1", "nan", "inf", "x"])
def test_the_operators_limit_is_an_amount(dollars: str, start: Start) -> None:
    with start(EXAMPLES / "review", f"--max-dollars-per-work-item={dollars}") as controller:
        assert controller.process.wait(timeout=30) == 2
