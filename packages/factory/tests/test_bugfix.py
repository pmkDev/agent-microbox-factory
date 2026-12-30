"""The bugfix factory of this repository, for the platform: what starts it, what it may touch."""

from pathlib import Path

import pytest
from factories import (
    REWORKED,
    SHIPPED,
    SHOP,
    Start,
    attempts,
    fixes,
    for_the_shop,
    in_turn,
    leaves,
    looks_again,
)
from factory.cli import main
from factory.patch import matching
from factory.plan import load_plan
from fake_amp import FakeAmp
from fake_github import FakeGitHub

FINDING = {
    "file": "price.py",
    "line": 2,
    "problem": "The price is written down twice.",
    "consequence": "One of them gets old.",
    "mustFix": True,
}


@pytest.fixture
def bugfix(github: FakeGitHub, tmp_path: Path) -> Path:
    """`factories/bugfix` for the repository of the fake, whose tests are in `tests/`."""
    github.push_main(SHOP)
    factory = for_the_shop("bugfix", tmp_path)
    file = factory / "factory.yaml"
    text = file.read_text()
    assert text.count("- workers/sandbox/test/**") == 1
    file.write_text(text.replace("- workers/sandbox/test/**", "- tests/**"))
    return factory


def test_the_check_command_accepts_the_bugfix_factory(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", str(SHIPPED / "bugfix")]) == 0
    assert "accepted" in capsys.readouterr().out


def test_both_factories_of_this_repository_bring_a_bug_to_a_pull_request_that_is_ready(
    github: FakeGitHub, amp: FakeAmp, start: Start, bugfix: Path, tmp_path: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes(), leaves(FINDING), fixes(REWORKED), leaves())
    issue = github.open_issue("bug", "ready-for-factory")
    with start((bugfix, for_the_shop("review", tmp_path))) as controller:
        controller.wait_until(lambda: issue.said() and "in-progress" not in issue.labels)
    (pull,) = github.pulls.values()
    assert not pull.draft
    assert issue.labels == ["bug", "ready-for-human"]


@pytest.mark.parametrize(
    "labels", [["bug"], ["ready-for-factory"], ["bug", "ready-for-agent"]], ids=" and ".join
)
def test_without_both_labels_nothing_starts(
    labels: list[str], github: FakeGitHub, amp: FakeAmp, start: Start, bugfix: Path
) -> None:
    issue = github.open_issue(*labels)
    with start(bugfix) as controller:
        looks_again(github, controller)
    assert not amp.runs
    assert issue.labels == labels
    assert not issue.said()


@pytest.mark.parametrize(
    "name", ["conftest.py", "a/pytest.ini", "rust-toolchain.toml", "docs/adr/0001-one.md"]
)
def test_a_fix_cannot_change_how_the_checks_run(
    name: str, github: FakeGitHub, amp: FakeAmp, start: Start, bugfix: Path
) -> None:
    amp.agent = in_turn(attempts(), fixes({"price.py": REWORKED["price.py"], name: "x\n"}))
    issue = github.open_issue("bug", "ready-for-factory")
    with start(bugfix) as controller:
        controller.wait_until(issue.said)
    assert "The fix touches" in issue.said()[0]
    assert not github.pulls


def test_the_paths_fit_the_files_of_the_platform() -> None:
    plan = load_plan(SHIPPED / "bugfix")
    tests = [
        "packages/amp-corpus/tests/test_job_radar.py",
        "packages/amp-corpus/tests/fixtures/job-radar-snapshot.json",
        "crates/key-proxy/tests/support/mod.rs",
        "workers/sandbox/test/events.test.ts",
    ]
    protected = [
        "conftest.py",
        "packages/amp-pii-service/tests/conftest.py",
        "packages/amp-sandbox/src/amp_sandbox/testing/contract.py",
        "packages/amp-cli/src/amp_cli/testing.py",
        "packages/amp-eval/src/amp_eval/baselines/pii.json",
        "packages/amp-pii-service/src/amp_pii_service/spacy-models.env",
        "workers/sandbox/tsconfig.json",
        ".gitignore",
        "crates/key-proxy/build.rs",
        "deploy/pins.env",
    ]
    free = [
        "packages/amp-corpus/src/amp_corpus/job_radar.py",
        "packages/amp-sandbox/src/amp_sandbox/microvm_runner.py",
        "crates/key-proxy/src/main.rs",
        "docs/setup.md",
    ]
    files = [*tests, *protected, *free]
    assert set(tests) <= set(matching(files, plan.test_paths))
    assert not set(free) & set(matching(files, plan.test_paths))
    assert matching(files, plan.protected_paths) == sorted(protected)
