"""How much the controller does at once and on one day (docs/controller.md)."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from factories import EXAMPLES, Start, leaves, looks_again, review_factory
from fake_amp import FakeAmp
from fake_github import FakeGitHub, Pull, Request

FOREVER = 1_000_000


def pulls(github: FakeGitHub, count: int) -> list[Pull]:
    return [
        github.open_pull({"price.py": f"price = {number}\n"}, "ready-for-review")
        for number in range(2, 2 + count)
    ]


def end_runs(amp: FakeAmp) -> None:
    for run in list(amp.runs.values()):
        run.still_running = 0


@pytest.mark.parametrize(
    ("limits", "options", "at_once"),
    [
        ("", ["--max-amp-runs", "9"], 3),
        ("{workItemsAtOnce: 1}", [], 1),
        ("{workItemsAtOnce: 9}", ["--max-amp-runs", "9"], 3),
        ("{workItemsAtOnce: 9}", ["--max-amp-runs", "9", "--max-work-items-at-once", "4"], 4),
        ("{workItemsAtOnce: 9}", ["--max-work-items-at-once", "9"], 3),
        ("", ["--max-amp-runs", "2"], 2),
    ],
    ids=[
        "default",
        "the factory's",
        "the operator's default wins",
        "the operator's wins",
        "default of AMP's runs",
        "AMP's runs",
    ],
)
def test_what_is_over_the_limit_at_once_waits_and_is_done_later(
    limits: str,
    options: list[str],
    at_once: int,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    tmp_path: Path,
) -> None:
    amp.agent, amp.still_running = leaves(), FOREVER
    waiting = pulls(github, 5)
    with start(review_factory(tmp_path, limits=limits), *options) as controller:
        controller.wait_until(lambda: len(amp.runs) == at_once)
        looks_again(github, controller)
        assert len(amp.runs) == at_once
        # The oldest release first.
        assert [r.request["base_commit"] for r in amp.runs.values()] == [
            pull.head for pull in waiting[:at_once]
        ]
        assert github.reviews() == []
        assert not [text for pull in waiting for text in pull.said()]
        # Said once for each, not at every look.
        assert controller.output().count("waits") == 5 - at_once
        amp.still_running = 0
        end_runs(amp)
        controller.wait_until(lambda: len(github.reviews()) == 5)
    assert all("No findings." in review["body"] for review in github.reviews())


def test_amps_runs_are_counted_over_all_factories(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    amp.agent, amp.still_running = leaves(), FOREVER
    pulls(github, 2)
    both = (EXAMPLES / "review", review_factory(tmp_path))
    with start(both) as controller:
        controller.wait_until(lambda: len(amp.runs) == 3)
        looks_again(github, controller)
        assert len(amp.runs) == 3
        amp.still_running = 0
        end_runs(amp)
        controller.wait_until(lambda: len(github.reviews()) == 4)
        looks_again(github, controller)
    # Each factory reviewed each pull request once.
    assert (len(amp.runs), len(github.reviews())) == (4, 4)


@pytest.mark.parametrize(
    ("limits", "options", "per_day"),
    [
        ("", [], 10),
        ("{workItemsPerDay: 2}", [], 2),
        ("{workItemsPerDay: 50}", ["--max-work-items-per-day", "3"], 3),
    ],
)
def test_what_is_over_the_limit_of_a_day_waits_for_the_next_also_after_a_restart(
    limits: str,
    options: list[str],
    per_day: int,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    tmp_path: Path,
    state_dir: Path,
) -> None:
    amp.agent, amp.still_running = leaves(), 0
    factory = review_factory(tmp_path, limits=limits)
    pulls(github, per_day + 1)
    with start(factory, *options) as controller:
        controller.wait_until(lambda: len(github.reviews()) == per_day)
        looks_again(github, controller)
    with start(factory, *options) as controller:
        looks_again(github, controller)
        assert "waits" in controller.output()
    assert len(github.reviews()) == per_day

    # The next day, as the state on the disk tells it.
    state = state_dir / "state.json"
    today = datetime.now(UTC)
    yesterday = f"{today - timedelta(days=1):%Y-%m-%d}"
    state.write_text(state.read_text().replace(f"{today:%Y-%m-%d}", yesterday))
    with start(factory, *options) as controller:
        controller.wait_until(lambda: len(github.reviews()) == per_day + 1)


@pytest.mark.parametrize(
    ("limits", "options", "runs"),
    [
        ("", [], 10),
        ("{runsPerWorkItem: 2}", [], 2),
        ("{runsPerWorkItem: 9}", ["--max-runs-per-work-item", "3"], 3),
    ],
)
def test_a_work_item_ends_when_its_runs_are_used_up(
    limits: str,
    options: list[str],
    runs: int,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    tmp_path: Path,
) -> None:
    amp.faults_before_start = FOREVER
    (pull,) = pulls(github, 1)
    with start(review_factory(tmp_path, limits=limits), *options) as controller:
        controller.wait_until(lambda: pull.reviews)
        looks_again(github, controller)
    assert FOREVER - amp.faults_before_start == runs
    (review,) = pull.reviews
    assert re.search(rf"\b{runs} runs", review["body"])


def test_a_start_that_amp_refuses_while_it_is_killed_uses_up_no_run(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    amp.agent, amp.refusal = leaves(), (503, "platform_killed")
    (pull,) = pulls(github, 1)
    with start(review_factory(tmp_path, limits="{runsPerWorkItem: 1}")) as controller:
        looks_again(github, controller, times=4)
        assert pull.reviews == []
        amp.refusal = None
        controller.wait_until(lambda: pull.reviews)
    assert "No findings." in pull.reviews[0]["body"]


@pytest.mark.parametrize("option", ["--max-amp-runs", "--max-work-items-per-day"])
def test_a_limit_is_a_whole_number_from_1(option: str, start: Start) -> None:
    with start(EXAMPLES / "review", option, "0") as controller:
        assert controller.process.wait(timeout=30) == 2


@pytest.mark.parametrize("status", [403, 410])
def test_a_result_that_github_does_not_take_keeps_no_other_work_from_starting(
    status: int, github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    amp.agent = leaves()
    first = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    reviews = f"/pulls/{first.number}/reviews"
    github.trouble = lambda r: status if reviews in r.path and amp.runs else None
    with start(review_factory(tmp_path, limits="{workItemsAtOnce: 1}")) as controller:
        controller.wait_until(lambda: f"GitHub answered {status}" in controller.output())
        second = github.open_pull({"price.py": "price = 3\n"}, "ready-for-review")
        controller.wait_until(lambda: second.reviews)


# --- The mock model ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("upstream", "reason"),
    [
        ({"name": "mock", "leaving": None}, "mock model"),
        ({"name": None, "leaving": None}, "does not know which model"),
        ({"name": "mock", "leaving": "anthropic"}, "switch"),
    ],
)
def test_work_waits_while_the_mock_model_answers(
    upstream: dict[str, str | None], reason: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent, amp.upstream = leaves(), upstream
    (pull,) = pulls(github, 1)
    with start() as controller:
        controller.wait_until(lambda: reason in controller.output())
        looks_again(github, controller)
        assert amp.runs == {}
        assert controller.output().count(reason) == 1
        amp.upstream = {"name": "anthropic", "leaving": None}
        controller.wait_until(lambda: pull.reviews)


def test_the_operator_can_allow_the_mock_model_but_no_unfinished_switch(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent, amp.upstream = leaves(), {"name": "mock", "leaving": "anthropic"}
    (pull,) = pulls(github, 1)
    with start(EXAMPLES / "review", "--allow-mock-model") as controller:
        looks_again(github, controller)
        assert amp.runs == {}
        amp.upstream = {"name": "mock", "leaving": None}
        controller.wait_until(lambda: pull.reviews)


def test_what_the_mock_model_answered_after_a_switch_before_the_start_is_not_used(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = leaves()

    def switch(request: Request) -> None:
        if request.path.startswith("/acme/shop.git"):  # the upstream was asked for before
            amp.upstream = {"name": "mock", "leaving": None}

    github.trouble = switch
    (pull,) = pulls(github, 1)
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
    assert "The mock model answered." in pull.reviews[0]["body"]


def test_a_review_says_when_the_mock_model_may_have_answered(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent, amp.still_running = leaves(), FOREVER
    (pull,) = pulls(github, 1)
    with start() as controller:
        controller.wait_until(lambda: amp.runs)
        amp.upstream = {"name": "mock", "leaving": None}
        end_runs(amp)
        controller.wait_until(lambda: pull.reviews)
    assert "AMP cannot tell whether that was the mock model." in pull.reviews[0]["body"]
