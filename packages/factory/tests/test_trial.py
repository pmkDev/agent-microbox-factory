"""`factory trial`: which planted bugs a review factory finds, and whether it passed."""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from factory.amp import Amp
from factory.cli import main
from factory.plan import load_plan
from factory.service import Service, ServiceError
from factory.trial import read_cases
from factory.trial_review import ReviewTrial
from fake_amp import FakeAmp
from program import SIGNAL_IN_A_DESTRUCTOR

ROOT = Path(__file__).parents[3]
FACTORY = ROOT / "factories/review"
CASES = ROOT / "trials/review"

CASE = """\
title: Raise the price
issue:
  title: Too cheap
  text: It has to be 2.
planted:
  - bug: The price is 3.
    places:
      - {file: price.py, first: "def price", last: "return 3"}
  - bug: Nobody tests it.
    places:
      - {file: shop.py, first: "import price", last: "import price"}
"""

FOREVER = 1_000_000
Trial = Callable[..., tuple[int, str, str]]
Program = Callable[..., subprocess.Popen[str]]


@pytest.fixture
def cases(tmp_path: Path) -> Path:
    """A trial set with one case, `raise-price`."""
    case = tmp_path / "cases/raise-price"
    files = {
        "case.yaml": CASE,
        "base/price.py": "def price() -> int:\n    return 1\n",
        "base/shop.py": "import price\n",
        "base/AGENTS.md": "Prices are whole cents.\n",
        "pull/price.py": '"""Prices."""\n\n\ndef price() -> int:\n    return 3\n',
    }
    for name, text in files.items():
        (case / name).parent.mkdir(parents=True, exist_ok=True)
        (case / name).write_text(text)
    return case.parent


@pytest.fixture
def trial(
    cases: Path,
    amp: FakeAmp,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Trial:
    results = tmp_path / "results"
    results.mkdir()
    monkeypatch.chdir(results)

    def trial(*options: str, factory: Path = FACTORY) -> tuple[int, str, str]:
        command = ["trial", str(factory), str(cases), "--amp-url", amp.url]
        code = main([*command, "--poll-seconds", "0.01", *options])
        said = capsys.readouterr()
        return code, said.out, said.err

    return trial


def finds(*places: tuple[str, int, bool]) -> Callable[[Path, str], None]:
    """A reviewer with a finding at each place."""

    def agent(folder: Path, _task: str) -> None:
        findings: list[dict[str, Any]] = [
            {
                "file": file,
                "line": line,
                "problem": f"Wrong\nin {file}.",
                "consequence": "Loss.",
                "mustFix": must_fix,
            }
            for file, line, must_fix in places
        ]
        (folder / ".factory").mkdir()
        text = json.dumps({"schemaVersion": 1, "findings": findings})
        (folder / ".factory/findings.json").write_text(text)

    return agent


FINDS_ALL = finds(("price.py", 5, True), ("shop.py", 1, False))


def test_it_says_which_planted_bugs_were_found(amp: FakeAmp, trial: Trial) -> None:
    amp.agent = finds(("price.py", 5, True), ("price.py", 1, False), ("shop.py", 9, True))
    code, out, _ = trial()
    assert code == 1
    assert out == (
        "raise-price: FAILED\n"
        "  found      The price is 3.\n"
        "             price.py:5 (must fix) Wrong in price.py.\n"
        "  MISSED     Nobody tests it.\n"
        "  other      price.py:1 (optional) Wrong in price.py.\n"
        "  other      shop.py:9 (must fix) Wrong in shop.py.\n"
        "\n"
        "planted bugs found: 1 of 2\n"
        "other findings: 2, of which must fix: 1\n"
        "cases passed: 0 of 1\n"
        "cost: an unknown amount\n"
        "the trial DID NOT PASS\n"
        "it does not count for a version: a case failed\n"
    )


def test_the_reviewer_gets_what_the_controller_gives_and_not_the_answers(
    amp: FakeAmp, trial: Trial
) -> None:
    files: dict[str, str] = {}

    def agent(folder: Path, task: str) -> None:
        for file in folder.iterdir():
            if file.is_file():
                files[file.name] = file.read_text()
        finds()(folder, task)

    amp.agent = agent
    code, out, _ = trial()
    assert (code, "found: 0 of 2" in out) == (1, True)
    assert set(files) == {"price.py", "shop.py", "AGENTS.md"}
    assert "return 3" in files["price.py"]
    (task,) = amp.tasks()
    for expected in (
        "--tools Read,Grep,Glob,Write",
        "The title: Raise the price",
        "Issue 1: Too cheap\n\nIt has to be 2.",
        "Prices are whole cents.",
        "-    return 1\n",
        "+    return 3\n",
    ):
        assert expected in task
    assert "The price is 3" not in task
    assert "planted" not in task


def test_a_change_of_the_same_size_and_time_reaches_the_reviewer(
    cases: Path, amp: FakeAmp, trial: Trial
) -> None:
    """As a checkout can leave the files of a set. git takes such a file for unchanged."""
    amp.agent = finds()
    (cases / "raise-price/base/price.py").write_text(
        '"""Prices."""\n\n\ndef price() -> int:\n    return 1\n'
    )
    for file in cases.rglob("*.py"):
        os.utime(file, (1_700_000_000, 1_700_000_000))
    trial()
    (task,) = amp.tasks()
    assert "+    return 3" in task


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        ({"status": "failed", "error": "out of money"}, "the run ended as failed: out of money"),
        ({"agent": lambda _folder, _task: None}, "the run changed no file"),  # pyright: ignore
        ({"models": {"value": ["claude-haiku-5-5"]}}, "answered instead of claude-opus-5-6"),
        ({"refusal": (422, "invalid_request")}, "refused by the test"),
    ],
    ids=["a failed run", "no findings", "another model", "a refused start"],
)
def test_a_case_without_a_result_is_not_counted_as_missed(
    prepare: dict[str, Any], reason: str, amp: FakeAmp, trial: Trial
) -> None:
    amp.agent = finds()
    for name, value in prepare.items():
        setattr(amp, name, value)
    code, out, _ = trial()
    assert code == 1
    assert "NO RESULT" in out
    assert reason in out
    assert "MISSED" not in out
    assert "found: 0 of 0" in out
    assert "cases without a result: 1 of 1" in out


def test_the_mock_model_reviews_only_when_that_is_allowed(amp: FakeAmp, trial: Trial) -> None:
    amp.agent = FINDS_ALL
    amp.upstream = {"name": "mock", "leaving": None}
    code, _, err = trial()
    assert (code, amp.runs) == (1, {})
    assert "--allow-mock-model" in err
    code, out, _ = trial("--allow-mock-model")
    assert (code, len(amp.runs)) == (0, 1)
    assert "it does not count for a version: the mock model answered\n" in out


@pytest.fixture
def program(cases: Path, amp: FakeAmp) -> Iterator[Program]:
    """The trial as a program of its own, which a signal can reach."""
    started: list[subprocess.Popen[str]] = []

    def program(*wrapper: str, **environment: str) -> subprocess.Popen[str]:
        command = [sys.executable, "-m", "factory.cli", "trial", str(FACTORY), str(cases)]
        process = subprocess.Popen(
            [*wrapper, *command, "--amp-url", amp.url, "--poll-seconds", "0.01"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env={**os.environ, **environment},
            cwd=cases.parent,
        )
        started.append(process)
        return process

    yield program
    for process in started:
        process.kill()
        process.communicate()


def interrupt(
    process: subprocess.Popen[str], amp: FakeAmp, by: signal.Signals = signal.SIGTERM
) -> None:
    """Once it asks for the status it knows the run."""
    end = time.monotonic() + 30
    while not any(run.still_running < FOREVER for run in list(amp.runs.values())):
        assert time.monotonic() < end
        time.sleep(0.02)
    process.send_signal(by)


def wait_for_the_stop(amp: FakeAmp) -> None:
    end = time.monotonic() + 30
    while not amp.asked_to_stop:
        assert time.monotonic() < end
        time.sleep(0.02)


def test_a_trial_that_is_interrupted_stops_its_run(amp: FakeAmp, program: Program) -> None:
    amp.still_running = FOREVER
    process = program()
    interrupt(process, amp)
    assert process.wait(timeout=30) == 1
    assert amp.stopped == list(amp.runs)


@pytest.mark.parametrize("by", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_a_signal_ends_a_trial_also_when_python_loses_it(
    by: signal.Signals, cases: Path, amp: FakeAmp, program: Program, tmp_path: Path
) -> None:
    """While the second case is reviewed. The first one is still summed up."""
    shutil.copytree(cases / "raise-price", cases / "second")
    amp.still_running = 0

    def agent(folder: Path, task: str) -> None:
        finds(("price.py", 5, True))(folder, task)
        amp.still_running = FOREVER if amp.runs else 0

    amp.agent = agent
    (tmp_path / "sitecustomize.py").write_text(SIGNAL_IN_A_DESTRUCTOR.format(name=by.name))
    process = program(PYTHONPATH=str(tmp_path))
    output, _ = process.communicate(timeout=20)
    assert process.returncode == 1
    assert amp.stopped == list(amp.runs)[1:]
    assert "stopped\n" in output
    assert "planted bugs found: 1 of 2\n" in output


def test_a_trial_that_is_interrupted_waits_for_the_answer_that_its_run_may_go_on(
    amp: FakeAmp, program: Program
) -> None:
    amp.still_running, amp.cannot_stop_after = FOREVER, 2.5
    process = program()
    interrupt(process, amp)
    output, _ = process.communicate(timeout=30)
    assert process.returncode == 1
    assert f"run {next(iter(amp.runs))} may go on" in output


@pytest.fixture
def starting(amp: FakeAmp) -> Iterator[threading.Event]:
    """Set once AMP has started a run. It does not tell the caller the id before the test ends."""
    started, over = threading.Event(), threading.Event()

    def started_run() -> None:
        started.set()
        over.wait(60)

    amp.started_run = started_run
    yield started
    over.set()


def test_a_trial_that_is_interrupted_while_it_starts_a_run_stops_it(
    amp: FakeAmp, program: Program, starting: threading.Event
) -> None:
    amp.still_running = FOREVER
    process = program()
    assert starting.wait(30)
    process.terminate()
    output, _ = process.communicate(timeout=30)
    assert process.returncode == 1
    assert len(amp.runs) == 1
    assert amp.stopped == list(amp.runs)
    assert "may go on" not in output


def test_a_trial_that_is_interrupted_while_it_starts_a_run_says_when_it_cannot_find_it(
    amp: FakeAmp, program: Program, starting: threading.Event
) -> None:
    amp.still_running, amp.faults_after_start = FOREVER, 1000
    process = program()
    assert starting.wait(30)
    process.terminate()
    output, _ = process.communicate(timeout=30)
    assert process.returncode == 1
    assert "raise-price: a run may go on: " in output


def test_a_trial_that_is_interrupted_right_after_the_start_stops_its_run(
    cases: Path, amp: FakeAmp
) -> None:
    amp.still_running = FOREVER
    trial = ReviewTrial(load_plan(FACTORY), Amp(amp.url), mock_model=False, poll_seconds=0.01)

    def say(line: str) -> None:
        if "started run" in line:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        trial.attempt(read_cases(cases, trial.read_case)[0], say)
    assert len(amp.runs) == 1
    assert amp.stopped == list(amp.runs)


def test_a_trial_that_is_interrupted_before_amp_lists_the_run_says_that_one_may_go_on(
    cases: Path, amp: FakeAmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    def start(*_: str) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(Amp, "start", start)
    trial = ReviewTrial(load_plan(FACTORY), Amp(amp.url), mock_model=False, poll_seconds=0.01)
    said: list[str] = []
    with pytest.raises(KeyboardInterrupt):
        trial.attempt(read_cases(cases, trial.read_case)[0], said.append)
    assert len(said) == 1
    assert said[0].startswith("raise-price: a run may go on: ")


def test_a_trial_that_is_interrupted_again_while_it_stops_its_run_says_that_it_may_go_on(
    amp: FakeAmp, program: Program
) -> None:
    amp.still_running, amp.cannot_stop_after = FOREVER, 5
    process = program()
    interrupt(process, amp)
    wait_for_the_stop(amp)
    process.terminate()
    output, _ = process.communicate(timeout=30)
    assert process.returncode == 1
    assert f"run {next(iter(amp.runs))} may go on: this was interrupted again" in output


@pytest.mark.parametrize("first", [signal.SIGHUP, signal.SIGINT])
def test_a_trial_whose_terminal_is_closed_finishes_stopping_its_run(
    first: signal.Signals, amp: FakeAmp, program: Program
) -> None:
    """The shell and the kernel can both send the signal, and it can follow a Ctrl-C."""
    amp.still_running, amp.cannot_stop_after = FOREVER, 2.5
    process = program()
    interrupt(process, amp, first)
    wait_for_the_stop(amp)
    process.send_signal(signal.SIGHUP)
    output, _ = process.communicate(timeout=30)
    assert process.returncode == 1
    assert f"run {next(iter(amp.runs))} may go on: AMP answered 500" in output


def test_a_trial_under_nohup_goes_on_when_its_terminal_is_closed(
    amp: FakeAmp, program: Program
) -> None:
    amp.agent, amp.still_running = FINDS_ALL, FOREVER
    process = program("nohup")
    interrupt(process, amp, signal.SIGHUP)
    next(iter(amp.runs.values())).still_running = 20
    output, _ = process.communicate(timeout=30)
    assert (process.returncode, amp.asked_to_stop) == (0, [])
    assert "planted bugs found: 2 of 2\n" in output


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ('"return 3"', '"return 4"', "price.py: 0 lines hold 'return 4', and it must be one"),
        ('"return 3"', '"r"', "price.py: 3 lines hold 'r', and it must be one"),
        ('first: "def price"', 'line: 4, first: "def price"', "line: unknown key"),
        ("planted:", "planned:", "planned: unknown key"),
        ("file: shop.py", "file: gone.py", "cannot be read"),
    ],
)
def test_a_case_that_is_wrong_is_refused_before_anything_starts(
    old: str, new: str, reason: str, cases: Path, amp: FakeAmp, trial: Trial
) -> None:
    file = cases / "raise-price/case.yaml"
    file.write_text(file.read_text().replace(old, new))
    code, _, err = trial()
    assert (code, amp.runs) == (1, {})
    assert "raise-price/case.yaml: " in err
    assert reason in err


def test_a_case_without_the_files_of_its_pull_request_is_refused(cases: Path, trial: Trial) -> None:
    shutil.rmtree(cases / "raise-price/pull")
    assert "the folder pull/ is missing" in trial()[2]


def test_a_start_without_an_answer_is_found_again(amp: FakeAmp, trial: Trial) -> None:
    amp.agent, amp.faults_after_start = FINDS_ALL, 1
    assert trial()[0] == 0
    assert len(amp.runs) == 1


def test_a_start_that_is_never_answered_is_reported(amp: FakeAmp, trial: Trial) -> None:
    amp.agent, amp.faults_after_start = finds(), 1000
    code, out, err = trial()
    assert (code, len(amp.runs)) == (1, 1)
    assert "a run may go on" in out + err


def test_a_run_survives_that_amp_is_silent_for_a_moment(
    amp: FakeAmp, trial: Trial, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each question about the run gets no answer at first."""
    amp.agent = FINDS_ALL
    asked: set[str] = set()
    ask = Service.ask

    def sometimes(self: Service, method: str, path: str, **options: Any) -> bytes:
        if method == "GET" and "/runs/" in path and path not in asked:
            asked.add(path)
            raise ServiceError("AMP cannot be reached")
        return ask(self, method, path, **options)

    monkeypatch.setattr(Service, "ask", sometimes)
    code, out, _ = trial()
    assert (code, len(asked), len(amp.runs)) == (0, 3, 1)
    assert "found: 2 of 2" in out


def test_one_case_can_be_chosen(cases: Path, amp: FakeAmp, trial: Trial) -> None:
    shutil.copytree(cases / "raise-price", cases / "second")
    amp.agent = finds()
    assert trial("--case", "second")[1].startswith("second: FAILED\n")
    assert len(amp.runs) == 1
    assert "third: is no case" in trial("--case", "third")[2]


def test_the_trial_set_of_the_review_factory_can_be_read() -> None:
    cases = read_cases(CASES, ReviewTrial.read_case)
    assert sum(len(case.planted) for case in cases) >= 8
    assert any(not case.planted for case in cases), "one without a bug shows false alarms"
