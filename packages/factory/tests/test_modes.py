"""Safe mode and free mode of `factory run` (docs/versions.md)."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from factories import (
    EXAMPLES,
    REWORKED,
    SHIPPED,
    SHOP,
    Start,
    attempts,
    fixes,
    in_turn,
    leaves,
    looks_again,
    rework_factory,
)
from factory.cli import main
from factory.plan import load_plan
from fake_amp import FakeAmp
from fake_github import FakeGitHub
from interface_client import Interface
from test_fix import the_draft, the_record

FOREVER = 1_000_000
CHANGE = {"price.py": "price = 2\n"}
FINDING = {"file": "price.py", "line": 2, "problem": "p", "consequence": "c", "mustFix": True}
WARNING = (
    "> **Free mode:** nobody checked whether this version of the factory was approved or tried. "
    "Its skills can hold hidden instructions, so read the result with more care."
)
SAFE, FREE = "--safe-mode", "--free-mode"

SKILL = {
    "folder": "skills/x",
    "source": "github.com/acme/x",
    "commit": "1" * 40,
    "path": "x",
    "license": "MIT",
}


SIGN_IN = "https://bob:dummy-secret-0000@github.com/a/b"


def approve(factory: Path, folder: Path) -> Path:
    """Its version file, as `factory version` writes it after a passed trial."""
    plan = load_plan(factory)
    result: dict[str, Any] = {
        "schemaVersion": 1,
        "factory": plan.name,
        "behaviour": plan.behaviour,
        "withoutSkills": False,
        "model": "real",
        "controllerVersion": "0.1.0",
        "set": {"name": "cases", "digest": "a" * 64},
        "cases": [{"name": "one", "passed": True, "repeated": False}],
        "notTried": [],
        "passed": True,
        "countsForVersion": True,
        "cost": {"usd": 0.5, "incomplete": False},
        "endedAt": "2026-12-30T12:00:00Z",
    }
    trial = folder / "trial.json"
    trial.write_text(json.dumps(result))
    given = ["--trial", str(trial)] if plan.kinds == ("pull",) or _fixes(factory) else []
    assert main(["version", str(factory), *given]) == 0
    return factory.with_name(f"{factory.name}.version.json")


def _fixes(factory: Path) -> bool:
    return "proof: fixed" in (factory / "factory.yaml").read_text()


@pytest.fixture
def review(tmp_path: Path) -> Path:
    return shutil.copytree(EXAMPLES / "review", tmp_path / "review")


def refusal(start: Start, *factories: Path) -> str:
    """What it says when it does not start in safe mode."""
    with start(factories, SAFE) as controller:
        controller.process.wait(timeout=30)
    assert controller.exit_code == 1, controller.output()
    assert "looking for work" not in controller.output()
    return controller.output()


# --- Safe mode ----------------------------------------------------------------------------------


def test_safe_mode_starts_what_matches_its_version_file(
    github: FakeGitHub, amp: FakeAmp, start: Start, review: Path, state_dir: Path, tmp_path: Path
) -> None:
    file = approve(review, tmp_path)
    amp.agent = leaves(FINDING)
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start(review, SAFE) as controller:
        controller.wait_until(lambda: pull.reviews)
        controller.wait_until(lambda: the_record(state_dir)["endedAt"])
    assert f"Example review factory: safe mode, approved by {file}" in controller.output()
    assert "ree mode" not in controller.output() + pull.reviews[0]["body"]
    assert the_record(state_dir)["mode"] == "safe"


def test_without_a_version_file_it_does_not_start(start: Start, review: Path) -> None:
    said = refusal(start, review)
    assert f"{review}: refused" in said
    assert "review.version.json: is missing" in said
    assert "factory version" in said
    assert FREE in said


def test_another_behaviour_needs_a_new_trial(start: Start, review: Path, tmp_path: Path) -> None:
    approve(review, tmp_path)
    worker = next(review.glob("workers/*/worker.md"))
    worker.write_text(f"{worker.read_text()}\nOne more sentence.\n")
    said = refusal(start, review)
    assert "fingerprint" in said
    assert "a new trial" in said
    assert "no new trial" not in said


def test_a_changed_limit_needs_a_new_version_file_and_no_new_trial(
    start: Start, review: Path, tmp_path: Path
) -> None:
    file = approve(review, tmp_path)
    definition = review / "factory.yaml"
    definition.write_text(f"{definition.read_text()}x-amp:\n  limits: {{workItemsPerDay: 2}}\n")
    said = refusal(start, review)
    assert "fingerprint" in said
    assert "no new trial" in said
    (tmp_path / "trial.json").write_text(json.dumps(json.loads(file.read_text())["trials"][0]))
    assert main(["version", str(review), "--trial", str(tmp_path / "trial.json")]) == 0
    with start(review, SAFE) as controller:
        controller.wait_until(lambda: "looking for work" in controller.output())


@pytest.mark.parametrize(
    ("place", "value", "said"),
    [
        ("trials.0.cases.0.passed", False, "did not pass: one"),
        ("trials.0.behaviour", "b" * 64, "was run with another behaviour"),
        ("trials.0.notTried", ["two"], "two not tried"),
        ("trials.0.model", "mock", "was not run with a real model"),
        ("trials", [], "no passed trial"),
        ("behaviour", "b" * 64, "about: behaviour"),
        ("factory", "Another", "about: factory"),
        ("notTried.stages", ["review"], "about: notTried"),
        ("foreignSkills", [SKILL], "about: foreignSkills"),
        ("mode", "free", "mode: unknown key"),
        ("foreignSkills", [{**SKILL, "source": SIGN_IN}], "foreignSkills.0.source: is not as"),
        ("foreignSkills", SIGN_IN, "foreignSkills: is not as"),
    ],
)
def test_a_version_file_that_does_not_hold_starts_nothing(
    place: str, value: Any, said: str, start: Start, review: Path, tmp_path: Path
) -> None:
    file = approve(review, tmp_path)
    document = json.loads(file.read_text())
    *way, last = place.split(".")
    part: Any = document
    for step in way:
        part = part[int(step) if step.isdigit() else step]
    part[last] = value
    file.write_text(json.dumps(document))
    output = refusal(start, review)
    assert said in output
    assert "dummy-secret-0000" not in output


def test_the_same_trial_twice_is_refused(start: Start, review: Path, tmp_path: Path) -> None:
    file = approve(review, tmp_path)
    document = json.loads(file.read_text())
    document["trials"] *= 2
    file.write_text(json.dumps(document))
    assert "two trials with the same set" in refusal(start, review)


def test_without_a_kind_of_trial_it_asks_for_none(start: Start, tmp_path: Path) -> None:
    feature = shutil.copytree(EXAMPLES / "specify", tmp_path / "specify")
    approve(feature, tmp_path)
    worker = next(feature.glob("workers/*/worker.md"))
    worker.write_text(f"{worker.read_text()}\nOne more sentence.\n")
    said = refusal(start, feature)
    assert "Write it with `factory version`" in said
    assert "a new trial" not in said


def test_when_one_factory_does_not_match_none_starts(
    github: FakeGitHub, amp: FakeAmp, start: Start, review: Path, tmp_path: Path
) -> None:
    approve(review, tmp_path)
    other, third = (shutil.copytree(EXAMPLES / n, tmp_path / n) for n in ("fix", "reproduce"))
    github.open_pull(CHANGE, "ready-for-review")
    said = refusal(start, review, other, third)
    # Every one of them, so that nobody has to start it again and again.
    assert f"{other}: refused" in said
    assert f"{third}: refused" in said
    assert f"{review}: refused" not in said
    assert not amp.runs


def test_stages_without_a_trial_are_named_and_keep_nothing_from_starting(
    start: Start, tmp_path: Path
) -> None:
    feature = shutil.copytree(EXAMPLES / "specify", tmp_path / "specify")
    approve(feature, tmp_path)
    with start(feature, SAFE) as controller:
        controller.wait_until(lambda: "looking for work" in controller.output())
    stages = yaml.safe_load((feature / "factory.yaml").read_text())["blueprint"]["stages"]
    assert f"not tried: the stage {next(iter(stages))}" in controller.output()
    assert "the foreman's choices" in controller.output()


# --- Free mode and no option --------------------------------------------------------------------


def test_free_mode_takes_anything_and_says_so(
    github: FakeGitHub, amp: FakeAmp, start: Start, review: Path, state_dir: Path, tmp_path: Path
) -> None:
    # A version file is not looked at, not even a broken one.
    (tmp_path / "review.version.json").write_text("nonsense")
    folder = tmp_path / "page"
    folder.mkdir()
    interface = Interface(folder / "controller.sock")
    amp.agent = leaves(FINDING)
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start(review, FREE, "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["endedAt"] for i in interface.items()))
        overview = interface.overview()
    for part in ("WARNING: free mode", "approved or tried", "hidden instructions", "more care"):
        assert part in controller.output()
    assert WARNING in pull.reviews[0]["body"]
    record = the_record(state_dir)
    assert record["mode"] == "free"
    assert record["fingerprint"] == load_plan(review).fingerprint
    assert overview["mode"] == "free"
    assert [item["mode"] for item in overview["workItems"]] == ["free"]


def test_in_free_mode_the_draft_the_rework_and_the_issue_have_the_warning(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    ours = rework_factory(tmp_path)
    reviewer = shutil.copytree(EXAMPLES / "review", tmp_path / "review")
    automation = SHIPPED / "review/automations/draft-of-the-factory"
    shutil.copytree(automation, reviewer / "automations/draft-of-the-factory")
    github.push_main({**SHOP, "deploy/shop.yaml": "replicas: 1\n"})
    amp.agent = in_turn(attempts(), fixes(), leaves(FINDING), fixes(REWORKED), leaves())
    issue = github.open_issue("bug", "ready-for-factory")
    with start((ours, reviewer), FREE) as controller:
        controller.wait_until(lambda: issue.said() and "in-progress" not in issue.labels)
    pull = the_draft(github)
    said = [pull.text, *pull.said(), *issue.said(), *(given["body"] for given in pull.reviews)]
    assert len(said) == 5
    assert all(WARNING in text for text in said)
    # It is for people, and no finding for a worker.
    assert not [task for task in amp.tasks() if "Free mode" in task]


def test_without_an_option_it_starts_as_before_and_says_that_nothing_was_checked(
    github: FakeGitHub, amp: FakeAmp, start: Start, review: Path, state_dir: Path
) -> None:
    amp.agent = leaves(FINDING)
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start(review) as controller:
        controller.wait_until(lambda: pull.reviews)
        controller.wait_until(lambda: the_record(state_dir)["endedAt"])
    assert "no version was checked" in controller.output()
    assert "Free mode" not in pull.reviews[0]["body"]
    assert "mode" not in the_record(state_dir)


def test_both_modes_at_once_are_refused(start: Start, review: Path) -> None:
    with start(review, SAFE, FREE) as controller:
        controller.process.wait(timeout=30)
    assert "not allowed with argument" in controller.output()


@pytest.mark.parametrize("key", ["freeMode", "mode"])
def test_no_file_of_a_factory_switches_free_mode_on(
    key: str, start: Start, review: Path, tmp_path: Path
) -> None:
    approve(review, tmp_path)
    definition = review / "factory.yaml"
    definition.write_text(f"{definition.read_text()}x-amp:\n  {key}: true\n")
    assert key in refusal(start, review)


# --- From one mode to the other -----------------------------------------------------------------


def test_work_that_free_mode_had_a_part_in_keeps_the_warning_in_safe_mode(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path, state_dir: Path
) -> None:
    ours = shutil.copytree(EXAMPLES / "reproduce", tmp_path / "reproduce")
    approve(ours, tmp_path)
    github.push_main(SHOP)
    amp.agent, amp.still_running = attempts(), FOREVER
    issue = github.open_issue("bug", "ready-for-factory")
    for mode in (SAFE, FREE):
        with start(ours, mode) as controller:
            controller.wait_until(lambda: "started run" in controller.output() or amp.runs)
            looks_again(github, controller)
    for run in amp.runs.values():
        run.still_running = 0
    amp.still_running = 0
    with start(ours, SAFE) as controller:
        controller.wait_until(lambda: issue.said())
        controller.wait_until(lambda: the_record(state_dir)["endedAt"])
    assert WARNING in issue.said()[0]
    assert the_record(state_dir)["mode"] == "free"


def test_a_review_from_before_the_fingerprint_has_the_warning_of_free_mode(
    github: FakeGitHub, amp: FakeAmp, start: Start, review: Path, state_dir: Path
) -> None:
    amp.agent, amp.still_running = leaves(FINDING), FOREVER
    pull = github.open_pull(CHANGE, "ready-for-review")
    with start(review) as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    file = state_dir / "state.json"
    state = json.loads(file.read_text())
    for item in state["items"]:
        del item["fingerprint"], item["mode"]
    file.write_text(json.dumps(state))
    for run in amp.runs.values():
        run.still_running = 0
    with start(review, FREE) as controller:
        controller.wait_until(lambda: pull.reviews)
    assert WARNING in pull.reviews[0]["body"]


def test_safe_mode_names_the_work_that_began_without_it(
    github: FakeGitHub, amp: FakeAmp, start: Start, review: Path, tmp_path: Path
) -> None:
    amp.agent, amp.still_running = leaves(FINDING), FOREVER
    github.open_pull(CHANGE, "ready-for-review")
    with start(review) as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    approve(review, tmp_path)
    with start(review, SAFE) as controller:
        controller.wait_until(lambda: "began without safe mode" in controller.output())


def test_going_back_is_starting_the_version_before(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path, state_dir: Path
) -> None:
    before = shutil.copytree(EXAMPLES / "reproduce", tmp_path / "before/reproduce")
    after = shutil.copytree(before, tmp_path / "after/reproduce")
    for worker in after.glob("workers/*/worker.md"):
        worker.write_text(f"{worker.read_text()}\nA sentence that came later.\n")
    for factory in (before, after):
        approve(factory, tmp_path)
    github.push_main(SHOP)
    amp.agent, amp.still_running = attempts(), FOREVER
    began = github.open_issue("bug", "ready-for-factory")
    with start(after, SAFE) as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    for run in amp.runs.values():
        run.still_running = 0
    amp.still_running = 0
    with start(before, SAFE) as controller:
        controller.wait_until(lambda: began.said())
        later = github.open_issue("bug", "ready-for-factory")
        controller.wait_until(lambda: later.said())
    fingerprints = [load_plan(factory).fingerprint for factory in (after, before)]
    for issue, known in zip((began, later), fingerprints, strict=True):
        assert f"_Factory `{known}`" in issue.said()[0]
    records = [json.loads(f.read_text()) for f in (state_dir / "records").glob("*.json")]
    assert {record["fingerprint"] for record in records} == set(fingerprints)
