"""Restarting and stopping the controller, and its labels (docs/controller.md)."""

import signal
from pathlib import Path

import pytest
from factories import EXAMPLES, Start, leaves, looks_again, review_factory
from fake_amp import FakeAmp
from fake_github import APP_ID, FakeGitHub, Request
from program import factory

FOREVER = 1_000_000
CHANGE = {"price.py": "price = 2\n"}


# --- Restart ----------------------------------------------------------------------------------


# Python drops what is raised in a destructor. The standard library loses an exception elsewhere
# too, for example while it prepares a request.
# Here the signal is lost, and so is the first time that it is raised again.
SIGNAL_IN_A_DESTRUCTOR = """
import os, signal, time
sleep, losses = time.sleep, []
class Dropped:
    def __del__(self):
        if len(losses) == 1:
            os.kill(os.getpid(), signal.{name})
        sleep(5)
def sleep_and_lose_two(seconds):
    if len(losses) < 2:
        losses.append(True)
        Dropped()
    sleep(seconds)
time.sleep = sleep_and_lose_two
"""


@pytest.mark.parametrize("by", [signal.SIGTERM, signal.SIGINT])
def test_a_signal_ends_the_controller_also_when_python_loses_it(
    by: signal.Signals, start: Start, tmp_path: Path
) -> None:
    (tmp_path / "sitecustomize.py").write_text(SIGNAL_IN_A_DESTRUCTOR.format(name=by.name))
    with start(PYTHONPATH=str(tmp_path)) as controller:
        assert controller.process.wait(timeout=10) == 0
    assert controller.output().endswith("stopped\n")


@pytest.mark.parametrize("by", [signal.SIGTERM, signal.SIGKILL])
def test_a_run_goes_on_over_a_restart(
    by: signal.Signals, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent, amp.still_running = leaves(), FOREVER
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
        controller.process.send_signal(by)
        controller.process.wait(timeout=30)
    # Without its label no new work starts. What was begun is ended all the same.
    github.unlabel(pull, "ready-for-review")
    with start() as controller:
        looks_again(github, controller)
        assert pull.reviews == []
        next(iter(amp.runs.values())).still_running = 0
        controller.wait_until(lambda: pull.reviews)
    assert len(amp.runs) == 1
    assert "No findings." in pull.reviews[0]["body"]


def test_a_start_whose_answer_was_lost_with_the_controller_is_found_again(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent, amp.faults_after_start = leaves(), 2
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: amp.runs)
        controller.process.kill()
        controller.process.wait(timeout=30)
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        looks_again(github, controller)
    assert (len(amp.runs), len(pull.reviews)) == (1, 1)


def test_a_run_that_amp_forgot_while_the_controller_was_down_counts_as_failed(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.still_running = FOREVER
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    amp.runs.clear()
    with start() as controller:
        controller.wait_until(lambda: pull.reviews)
        looks_again(github, controller)
    assert amp.runs == {}
    assert "AMP no longer knows this run" in pull.reviews[0]["body"]


def test_a_run_of_a_factory_that_is_gone_is_ended_all_the_same(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    amp.agent, amp.still_running = leaves(), FOREVER
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    amp.still_running = 0
    next(iter(amp.runs.values())).still_running = 0
    with start(review_factory(tmp_path), "--max-amp-runs", "1") as controller:
        controller.wait_until(lambda: len(pull.reviews) == 2)
    assert len(amp.runs) == 2


def test_two_controllers_do_not_share_a_state(github: FakeGitHub, start: Start) -> None:
    with start() as first:
        looks_again(github, first, times=1)
        with start() as second:
            assert second.process.wait(timeout=30) == 1
        assert "another controller" in second.output()


@pytest.mark.parametrize("content", ["", "{}", "[]", '{"schemaVersion": 2}'])
def test_a_state_that_cannot_be_read_starts_nothing(
    content: str, github: FakeGitHub, start: Start, state_dir: Path
) -> None:
    (state_dir / "state.json").write_text(content)
    with start() as controller:
        assert controller.process.wait(timeout=30) == 1
    assert "state.json" in controller.output()
    assert github.requests == []


def test_a_state_that_cannot_be_kept_starts_nothing(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    (state_dir / "state.json.new").mkdir()
    github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        assert controller.process.wait(timeout=30) == 1
    assert "cannot be written" in controller.output()
    assert amp.runs == {}


def test_factories_of_one_name_are_refused(start: Start) -> None:
    with start((EXAMPLES / "review", EXAMPLES / "review")) as controller:
        assert controller.process.wait(timeout=30) == 1
    assert "same name" in controller.output()


# --- Stopping everything ----------------------------------------------------------------------


@pytest.mark.parametrize("controller_is_up", [True, False])
def test_one_command_stops_all_work(
    controller_is_up: bool, github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.agent, amp.still_running = leaves(), FOREVER
    pulls = [github.open_pull({"price.py": f"{n}\n"}, "ready-for-review") for n in range(4)]
    place = ["--state-dir", str(state_dir)]
    with start() as controller:
        controller.wait_until(lambda: controller.output().count("started run") == 3)
        if not controller_is_up:
            controller.process.terminate()
            controller.process.wait(timeout=30)
        done = factory("stop", *place, "--amp-url", amp.url)
        assert done.returncode == 0, done.stderr
        assert sorted(amp.stopped) == sorted(amp.runs)
        if controller_is_up:
            controller.wait_until(lambda: "stopped by the operator" in controller.output())

    # It stays stopped, also after a restart.
    amp.still_running = 0
    before = len(github.requests)
    with start() as controller:
        controller.wait_until(lambda: "stopped by the operator" in controller.output())
        assert factory("resume", *place).returncode == 0
        controller.wait_until(lambda: all(pull.reviews for pull in pulls))
    assert before < len(github.requests)
    assert len(amp.runs) == 4
    texts = [pull.reviews[0]["body"] for pull in pulls]
    assert ["ended as `stopped`" in text for text in texts] == [True, True, True, False]


def test_a_stop_while_a_run_is_prepared_starts_nothing(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    def stop(request: Request) -> None:
        if request.path.startswith("/acme/shop.git"):
            (state_dir / "stopped").touch()

    github.trouble = stop
    github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "stopped by the operator" in controller.output())
    assert amp.runs == {}


def test_a_run_whose_start_got_no_answer_is_stopped_too(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.still_running, amp.faults_after_start = FOREVER, 1
    github.open_pull(CHANGE, "ready-for-review")
    with start(EXAMPLES / "review", "--poll-seconds", "600") as controller:
        controller.wait_until(lambda: "trying again" in controller.output())
        done = factory("stop", "--state-dir", str(state_dir), "--amp-url", amp.url)
    assert done.returncode == 0, done.stderr
    assert amp.stopped == list(amp.runs)


def test_a_controller_that_sleeps_notices_the_stop_soon(
    github: FakeGitHub, start: Start, state_dir: Path
) -> None:
    with start(EXAMPLES / "review", "--poll-seconds", "600") as controller:
        looks = lambda: [r for r in github.requests if "/pulls?" in r.path]  # noqa: E731
        controller.wait_until(looks)
        (state_dir / "stopped").touch()
        controller.wait_until(lambda: "stopped by the operator" in controller.output())


def test_stop_holds_also_when_amp_does_not_answer(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.still_running = FOREVER
    github.open_pull(CHANGE, "ready-for-review")
    with start() as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    done = factory("stop", "--state-dir", str(state_dir), "--amp-url", "http://127.0.0.1:1")
    assert done.returncode == 1
    assert "AMP cannot be reached" in done.stderr
    with start() as controller:
        controller.wait_until(lambda: amp.stopped)


@pytest.mark.parametrize("command", ["stop", "resume"])
def test_a_state_that_is_not_there_is_said_to_be(command: str, tmp_path: Path) -> None:
    done = factory(command, "--state-dir", str(tmp_path / "nothing"))
    assert done.returncode == 1
    assert "nothing" in done.stderr


# --- Labels -----------------------------------------------------------------------------------


def test_the_missing_labels_of_a_factory_are_created_once(
    github: FakeGitHub, key_file: Path, tmp_path: Path
) -> None:
    command = ["labels", str(EXAMPLES / "bugfix"), str(review_factory(tmp_path))]
    command += ["--app-id", APP_ID, "--key-file", str(key_file)]
    command += ["--github-api-url", f"{github.url}/api"]
    for _ in range(2):
        done = factory(*command)
        assert done.returncode == 0, done.stderr
    assert [label["name"] for label in github.repository_labels] == [
        "Bug",
        "in-progress",
        "needs-info",
        "ready-for-agent",
        "ready-for-human",
        "ready-for-review",
    ]
    assert all(label["description"] for label in github.repository_labels[1:])
