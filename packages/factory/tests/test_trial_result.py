"""`factory trial`: when it passes, what its result says, and when that counts for a version."""

import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from factory.cli import main
from factory.schema import violations
from fake_amp import FakeAmp

EXAMPLE = Path(__file__).parent / "examples/review"
CASE = """\
title: Raise the price
issue: {title: Too cheap, text: It has to be 2.}
planted:
  - bug: The price is 3.
    places:
      - {file: price.py, first: "return 3", last: "return 3"}
"""
NOTHING_PLANTED = "title: Raise it\nissue: {title: Too cheap, text: It has to be 3.}\nplanted: []\n"
Agent = Callable[[Path, str], None]


class Desk:
    """A factory, a trial set with the cases `bug` and `clean`, and where the results go."""

    def __init__(self, folder: Path, amp: FakeAmp, capsys: pytest.CaptureFixture[str]) -> None:
        self.folder = folder
        self.amp = amp
        self.factory = folder / "factory"
        self.cases = folder / "own-cases"
        self.out = ""
        self.err = ""
        self._capsys = capsys
        shutil.copytree(EXAMPLE, self.factory)
        self.case("bug", CASE)
        self.case("clean", NOTHING_PLANTED)

    def case(self, name: str, text: str) -> None:
        for file, content in {
            "case.yaml": text,
            "base/price.py": "return 1\n",
            "pull/price.py": "return 3\n",
        }.items():
            (self.cases / name / file).parent.mkdir(parents=True, exist_ok=True)
            (self.cases / name / file).write_text(content)

    def try_it(self, *options: str) -> int:
        command = ["trial", str(self.factory), str(self.cases), "--amp-url", self.amp.url]
        code = main([*command, "--poll-seconds", "0.01", *options])
        self.out, self.err = self._capsys.readouterr()
        return code

    def result(self, *options: str) -> dict[str, Any]:
        """The file of one more trial."""
        before = set(self.folder.glob("*.json"))
        file = self.folder / f"result-{len(before)}.json"
        self.try_it("--result", str(file), *options)
        assert set(self.folder.glob("*.json")) - before == {file}
        result = json.loads(file.read_text())
        assert list(violations(result, "trial-result.schema.json")) == []
        return result

    def change(self, file: str, old: str, new: str) -> None:
        text = (self.factory / file).read_text()
        assert old in text
        (self.factory / file).write_text(text.replace(old, new))


def answers(*rounds: list[tuple[int, bool]]) -> Agent:
    """A reviewer with these findings in price.py, for one run after the other."""
    left = list(rounds)

    def agent(folder: Path, _task: str) -> None:
        findings = [
            {
                "file": "price.py",
                "line": line,
                "problem": "Wrong.",
                "consequence": "Loss.",
                "mustFix": must_fix,
            }
            for line, must_fix in left.pop(0)
        ]
        (folder / ".factory").mkdir()
        text = json.dumps({"schemaVersion": 1, "findings": findings})
        (folder / ".factory/findings.json").write_text(text)

    return agent


FOUND = [(1, True)]
NOTHING: list[tuple[int, bool]] = []


def costs(usd: float) -> dict[str, Any]:
    return {
        "models": [],
        "cost_usd": usd,
        "free_of_charge": False,
        "prices_of": "2026-12-27",
        "incomplete": None,
    }


@pytest.fixture
def desk(
    tmp_path: Path,
    amp: FakeAmp,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> Desk:
    monkeypatch.chdir(tmp_path)
    amp.agent, amp.usage = answers(FOUND, NOTHING), costs(0.4)
    return Desk(tmp_path, amp, capsys)


def test_a_trial_passes_when_all_its_cases_do(desk: Desk) -> None:
    assert desk.try_it("--result", "result.json") == 0
    assert "the trial passed\n" in desk.out
    assert "does not count" not in desk.out
    assert "cost: $0.80\n" in desk.out
    result = json.loads((desk.folder / "result.json").read_text())
    assert list(violations(result, "trial-result.schema.json")) == []
    digests = [result.pop("behaviour"), result["set"].pop("digest")]
    assert all(len(digest) == 64 for digest in digests)
    assert result.pop("endedAt").endswith("Z")
    assert result.pop("controllerVersion")
    assert result == {
        "schemaVersion": 1,
        "factory": "Example review factory",
        "withoutSkills": False,
        "model": "real",
        "set": {"name": "own-cases"},
        "cases": [
            {"name": "bug", "passed": True, "repeated": False},
            {"name": "clean", "passed": True, "repeated": False},
        ],
        "notTried": [],
        "passed": True,
        "countsForVersion": True,
        "cost": {"usd": 0.8, "incomplete": False},
    }


@pytest.mark.parametrize(
    ("bug", "clean", "passes"),
    [
        ([(1, False)], NOTHING, True),  # found, whatever the reviewer thinks of it
        ([(1, True), (1, True)], [(1, False)], True),  # further findings fail nothing
        (NOTHING, NOTHING, False),
        (FOUND, [(1, True)], False),  # a false alarm that stops a right change
    ],
)
def test_what_a_case_needs_to_pass(
    desk: Desk, bug: list[tuple[int, bool]], clean: list[tuple[int, bool]], passes: bool
) -> None:
    desk.amp.agent = answers(bug, clean)
    result = desk.result()
    assert (result["passed"], result["countsForVersion"]) == (passes, passes)


def test_a_failed_case_is_repeated_once_and_the_result_says_so(desk: Desk) -> None:
    desk.amp.agent = answers(NOTHING, FOUND, NOTHING)
    result = desk.result("--repeat-failed")
    assert result["passed"]
    assert [case["repeated"] for case in result["cases"]] == [True, False]
    assert result["cost"] == {"usd": 1.2, "incomplete": False}
    assert "bug: FAILED\n" in desk.out
    assert "bug, repeated: passed\n" in desk.out
    assert "cases passed: 2 of 2, 1 repeated\n" in desk.out


def test_a_case_that_fails_twice_is_not_tried_again(desk: Desk) -> None:
    desk.amp.agent = answers(NOTHING, NOTHING, NOTHING)
    result = desk.result("--repeat-failed")
    assert len(desk.amp.runs) == 3
    assert result["cases"][0] == {"name": "bug", "passed": False, "repeated": True}
    assert not result["passed"]


def test_a_failed_case_is_not_repeated_unasked(desk: Desk) -> None:
    desk.amp.agent = answers(NOTHING, NOTHING)
    assert not desk.result()["passed"]
    assert len(desk.amp.runs) == 2


def test_some_of_the_cases_never_pass(desk: Desk) -> None:
    result = desk.result("--case", "bug")
    assert (result["passed"], result["countsForVersion"]) == (False, False)
    assert result["notTried"] == ["clean"]
    assert "cases not tried: clean\n" in desk.out


def test_a_trial_with_the_mock_model_does_not_count(desk: Desk) -> None:
    desk.amp.upstream = {"name": "mock", "leaving": None}
    result = desk.result("--allow-mock-model")
    assert (result["model"], result["passed"], result["countsForVersion"]) == ("mock", True, False)


def test_a_trial_without_the_skills_does_not_count(desk: Desk) -> None:
    skill = desk.factory / "skills/house-rules/SKILL.md"
    rule = skill.read_text().strip().splitlines()[-1]
    result = desk.result("--without-skills")
    assert all(rule not in task for task in desk.amp.tasks())
    assert (result["withoutSkills"], result["passed"]) == (True, True)
    assert not result["countsForVersion"]
    assert "it does not count for a version: the skills were left out\n" in desk.out

    desk.amp.agent = answers(FOUND, NOTHING)
    assert desk.result()["behaviour"] != result["behaviour"]
    assert rule in desk.amp.tasks()[-1]


def behaviour(desk: Desk) -> str:
    desk.amp.agent = answers(FOUND, NOTHING)
    return desk.result()["behaviour"]


@pytest.mark.parametrize(
    ("file", "old", "new"),
    [
        ("factory.yaml", "Review the pull request", "Skim the pull request"),
        ("workers/reviewer/worker.md", "You review", "You glance at"),
        ("workers/reviewer/worker.md", "claude-opus-5-6", "claude-sonnet-5-6"),
    ],
)
def test_a_change_of_what_the_agents_get_is_another_behaviour(
    desk: Desk, file: str, old: str, new: str
) -> None:
    before = behaviour(desk)
    desk.change(file, old, new)
    assert behaviour(desk) != before


def test_a_change_in_a_skill_or_an_automation_is_another_behaviour(desk: Desk) -> None:
    seen = [behaviour(desk)]
    for file in ("skills/house-rules/SKILL.md", "automations/review-requested/automation.md"):
        with (desk.factory / file).open("a") as text:
            text.write("\nLook twice.\n")
        seen.append(behaviour(desk))
    notes = desk.factory / "skills/house-rules/notes.sh"
    notes.write_text("echo a\n")
    seen.append(behaviour(desk))
    notes.write_text("echo b\n")
    seen.append(behaviour(desk))
    notes.chmod(0o755)
    seen.append(behaviour(desk))
    assert len(set(seen)) == len(seen)


def test_limits_repositories_and_texts_for_people_are_no_behaviour(desk: Desk) -> None:
    before = behaviour(desk)
    desk.change("factory.yaml", "name: shop", "name: store")
    desk.change("factory.yaml", "with fresh eyes", "carefully")
    desk.change(
        "factory.yaml",
        "workerDefaults: {}",
        "workerDefaults: {}\nx-amp:\n  limits:\n    workItemsPerDay: 7",
    )
    desk.change("skills/house-rules/SKILL.md", "description: ", "description: Really. ")
    (desk.factory / "README.md").write_text("For people.\n")
    assert behaviour(desk) == before


def test_an_automation_that_is_switched_off_is_no_behaviour(desk: Desk) -> None:
    first = desk.factory / "automations/review-requested/automation.md"
    second = desk.factory / "automations/another/automation.md"
    second.parent.mkdir()
    text = first.read_text().replace("ready-for-review", "look-again")
    second.write_text(text + "\nLook twice.\n")
    both = behaviour(desk)
    first.write_text(first.read_text().replace("---\n", "---\nenabled: false\n", 1))
    one = behaviour(desk)
    assert one != both
    first.write_text(first.read_text() + "\nNobody reads this.\n")
    assert behaviour(desk) == one


def test_the_digest_of_the_set_covers_every_file_of_its_cases(desk: Desk) -> None:
    def digest() -> str:
        desk.amp.agent = answers(FOUND)
        return desk.result("--case", "bug")["set"]["digest"]

    before = digest()
    (desk.cases / "README.md").write_text("For people.\n")
    assert digest() == before
    (desk.cases / "clean/base/other.py").write_text("pass\n")  # also of one that is left out
    assert digest() != before


@pytest.mark.parametrize(("link", "target"), [("bug/base/link", "price.py"), ("another", "bug")])
def test_a_link_in_a_set_is_refused(desk: Desk, link: str, target: str) -> None:
    (desk.cases / link).symlink_to(target)
    assert desk.try_it() == 1
    assert "symbolic links are not followed" in desk.err
    assert desk.amp.runs == {}


def test_without_an_option_the_result_is_kept_where_the_command_was_called(desk: Desk) -> None:
    assert desk.try_it() == 0
    (file,) = desk.folder.glob("trial-*.json")
    assert file.name in desk.err


@pytest.mark.parametrize("place", ["there.json", "missing/result.json"])
def test_a_place_that_cannot_take_the_result_is_refused_before_anything_starts(
    desk: Desk, place: str
) -> None:
    (desk.folder / "there.json").write_text("mine")
    assert desk.try_it("--result", place) == 1
    assert place in desk.err
    assert desk.amp.runs == {}
    assert (desk.folder / "there.json").read_text() == "mine"


def test_a_cost_that_amp_does_not_know_is_not_made_up(desk: Desk) -> None:
    desk.amp.usage = None
    assert desk.result()["cost"] == {"usd": None, "incomplete": False}
    assert "cost: an unknown amount\n" in desk.out


def test_a_run_that_may_go_on_makes_the_cost_incomplete(desk: Desk) -> None:
    def agent(folder: Path, task: str) -> None:
        answers(FOUND)(folder, task)
        if desk.amp.runs:  # the second start and every question for its run
            desk.amp.faults_after_start = 1000

    desk.amp.agent = agent
    assert desk.result()["cost"] == {"usd": 0.4, "incomplete": True}
    assert "clean: AMP did not answer the start: a run may go on\n" in desk.err


def test_a_start_that_amp_refuses_costs_nothing(desk: Desk) -> None:
    desk.amp.refusal = (422, "invalid_request")
    result = desk.result()
    assert (result["passed"], result["cost"]) == (False, None)


class Interrupted:
    """The command as a program of its own, which is stopped while it waits for its first run."""

    def __init__(self, desk: Desk) -> None:
        self.file = desk.folder / "result.json"
        command = [sys.executable, "-m", "factory.cli", "trial", str(desk.factory)]
        options = ["--amp-url", desk.amp.url, "--poll-seconds", "0.01", "--result", str(self.file)]
        self.process = subprocess.Popen(
            [*command, str(desk.cases), *options],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            cwd=desk.folder,
            # With it, Python has nothing left to write when the output is gone.
            env={k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"},
        )

    def end(self) -> dict[str, Any]:
        try:
            assert self.process.wait(timeout=30) == 1
        finally:
            self.process.kill()
            self.process.wait()
            assert self.process.stdout
            self.process.stdout.close()
        result = json.loads(self.file.read_text())
        assert list(violations(result, "trial-result.schema.json")) == []
        return result


def wait_until(is_so: Callable[[], bool]) -> None:
    end = time.monotonic() + 30
    while not is_so():
        assert time.monotonic() < end
        time.sleep(0.02)


def test_an_interrupted_trial_keeps_its_result(desk: Desk) -> None:
    desk.amp.still_running = 1_000_000
    program = Interrupted(desk)
    wait_until(lambda: bool(desk.amp.runs))
    program.process.terminate()
    result = program.end()
    assert result["notTried"] == ["bug", "clean"]
    assert (result["passed"], result["countsForVersion"]) == (False, False)
    assert result["cost"]["usd"] is None  # it was started, and stopped before its cost was known


def test_the_result_is_kept_when_nobody_reads_the_output(desk: Desk) -> None:
    desk.amp.still_running = 1_000_000
    program = Interrupted(desk)
    wait_until(lambda: bool(desk.amp.runs))
    assert program.process.stdout
    program.process.stdout.close()
    next(iter(desk.amp.runs.values())).still_running = 0
    result = program.end()
    assert result["cases"] == [{"name": "bug", "passed": True, "repeated": False}]
    assert result["cost"] == {"usd": 0.4, "incomplete": False}
