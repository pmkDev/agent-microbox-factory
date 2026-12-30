"""Which state of a factory and which controller did it: said by `factory check`, on GitHub, in the
evidence record and to the page (docs/spec/factory-versions.md)."""

import hashlib
import json
import re
import shutil
import subprocess
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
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
    rework_factory,
)
from factory.cli import main
from fake_amp import FakeAmp
from fake_github import FakeGitHub
from interface_client import Interface
from program import factory
from test_fix import the_draft, the_record

FOREVER = 1_000_000
COMMIT = "0123456789abcdef0123456789abcdef01234567"
PACKAGE = version("agent-microbox-factory")
NOTES = "skills/house-rules/notes.bin"
CONTROLLER = f"{PACKAGE} (commit {COMMIT})"
FINDING = {"file": "price.py", "line": 2, "problem": "p", "consequence": "c", "mustFix": True}


def fingerprint(directory: Path) -> str:
    """As `factory check` prints it."""
    done = factory("check", str(directory))
    assert done.returncode == 0, done.stderr
    (found,) = re.findall(r"^  fingerprint: ([0-9a-f]{64})$", done.stdout, re.MULTILINE)
    return str(found)


def line(known: str, controller: str = CONTROLLER) -> str:
    """What stands below everything that the factory writes."""
    return f"_Factory `{known}`, controller {controller}._"


@pytest.fixture
def review(tmp_path: Path) -> Path:
    """A copy of the review example, with a further file of a skill that is no text."""
    copy = shutil.copytree(EXAMPLES / "review", tmp_path / "review")
    (copy / NOTES).write_bytes(b"\xff\x00 no text")
    return copy


# --- The fingerprint ----------------------------------------------------------------------------


def test_it_is_the_digest_that_the_guide_describes(review: Path) -> None:
    (review / NOTES).chmod(0o744)
    files = sorted(
        (file.relative_to(review).as_posix().encode(), file)
        for file in review.rglob("*")
        if file.is_file()
    )
    listed = b"".join(
        hashlib.sha256(file.read_bytes()).hexdigest().encode()
        + (b" x " if file.name == "notes.bin" else b" - ")
        + name
        + b"\0"
        for name, file in files
    )
    assert fingerprint(review) == hashlib.sha256(listed).hexdigest()


def test_two_copies_have_the_same(review: Path, tmp_path: Path) -> None:
    other = tmp_path / "somewhere/else"
    # Other times, other rights for others, and an empty directory, which git does not keep.
    shutil.copytree(review, other, copy_function=shutil.copyfile)
    (other / "factory.yaml").chmod(0o600)
    (other / "nothing").mkdir()
    assert fingerprint(other) == fingerprint(review)


def test_every_change_of_a_file_gives_another(review: Path) -> None:
    notes = review / NOTES
    seen = [fingerprint(review)]
    notes.write_bytes(b"\xff\x01 no text")
    seen.append(fingerprint(review))
    notes = notes.rename(notes.with_name("other.bin"))
    seen.append(fingerprint(review))
    notes.chmod(0o755)
    seen.append(fingerprint(review))
    notes.unlink()
    seen.append(fingerprint(review))
    assert len(set(seen)) == 5


def test_a_file_that_cannot_be_read_is_refused(
    review: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """In this process, because file modes do not stop a test that runs as root."""

    def refuse(*_: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(hashlib, "file_digest", refuse)
    assert main(["check", str(review)]) == 1
    assert f"  {NOTES}: cannot be read: Permission denied" in capsys.readouterr().err


# --- The controller's version -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "said"),
    [
        (COMMIT, COMMIT),
        (f"{COMMIT}-dirty", f"{COMMIT}-dirty"),
        (None, "unknown"),
        ("", "unknown"),
        ("main", "unknown"),
        (f"{COMMIT}`\n# Approved", "unknown"),
    ],
)
def test_the_version_names_the_commit_or_says_that_it_is_unknown(
    given: str | None, said: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FACTORY_COMMIT", raising=False)
    if given is not None:
        monkeypatch.setenv("FACTORY_COMMIT", given)
    done = factory("--version")
    assert (done.returncode, done.stdout) == (0, f"factory {PACKAGE} (commit {said})\n")


# --- Where both are said ------------------------------------------------------------------------


def test_a_review_names_both(
    github: FakeGitHub, amp: FakeAmp, start: Start, review: Path, state_dir: Path
) -> None:
    amp.agent = leaves(FINDING)
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(review, FACTORY_COMMIT=COMMIT) as controller:
        controller.wait_until(lambda: pull.reviews)
        controller.wait_until(lambda: the_record(state_dir)["endedAt"])
    assert line(fingerprint(review)) in pull.reviews[0]["body"].splitlines()
    record = the_record(state_dir)
    assert record["fingerprint"] == fingerprint(review)
    assert [run["controllerVersion"] for run in record["runs"]] == [CONTROLLER]


def test_the_draft_and_the_comment_for_a_rework_name_both(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    ours = rework_factory(tmp_path)
    reviewer = shutil.copytree(EXAMPLES / "review", tmp_path / "review")
    automation = SHIPPED / "review/automations/draft-of-the-factory"
    shutil.copytree(automation, reviewer / "automations/draft-of-the-factory")
    github.push_main({**SHOP, "deploy/shop.yaml": "replicas: 1\n"})
    amp.agent = in_turn(attempts(), fixes(), leaves(FINDING), fixes(REWORKED), leaves())
    issue = github.open_issue("bug", "ready-for-factory")
    with start((ours, reviewer), FACTORY_COMMIT=COMMIT) as controller:
        controller.wait_until(lambda: issue.said() and "in-progress" not in issue.labels)
    pull = the_draft(github)
    (rework,) = pull.said()
    (said,) = issue.said()
    for text in (pull.text, rework, said):
        assert line(fingerprint(ours)) in text.splitlines()
    assert len(pull.reviews) == 2
    for given in pull.reviews:
        assert line(fingerprint(reviewer)) in given["body"].splitlines()


def test_a_ticket_that_nothing_starts_for_names_them_too(
    github: FakeGitHub, start: Start, state_dir: Path
) -> None:
    ours = EXAMPLES / "specify"
    issue = github.open_issue("enhancement", "ready-for-factory", text="No criteria.")
    with start(ours, FACTORY_COMMIT=COMMIT) as controller:
        controller.wait_until(lambda: issue.said())
        controller.wait_until(lambda: the_record(state_dir)["endedAt"])
    assert line(fingerprint(ours)) in issue.said()[0].splitlines()
    assert the_record(state_dir)["fingerprint"] == fingerprint(ours)


def test_an_auditor_finds_the_work_of_one_fingerprint_and_not_what_only_waits(
    github: FakeGitHub, amp: FakeAmp, start: Start, review: Path, state_dir: Path, tmp_path: Path
) -> None:
    amp.still_running = FOREVER
    began = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(review, "--max-work-items-at-once", "1") as controller:
        controller.wait_until(lambda: amp.runs)
        waits = github.open_pull({"price.py": "price = 3\n"}, "ready-for-review")
        controller.wait_until(lambda: "workItemsAtOnce" in _all_records(state_dir))
        target = tmp_path / "records"
        assert factory("export", str(target), "--state-dir", str(state_dir)).returncode == 0

    def grep(option: str, text: str) -> list[int]:
        """As docs/evidence-record.md says. The numbers of the pull requests."""
        files = [str(file) for file in target.glob("*.json")]
        done = subprocess.run(
            ["grep", option, text, *files],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
        )
        records = [json.loads(Path(name).read_text()) for name in done.stdout.splitlines()]
        return [record["workItem"]["number"] for record in records]

    assert grep("--files-with-matches", f'"fingerprint": "{fingerprint(review)}"') == [began.number]
    assert grep("--files-without-match", '"fingerprint":') == [waits.number]


def _all_records(state_dir: Path) -> str:
    return "".join(file.read_text() for file in (state_dir / "records").glob("*.json"))


# --- Over a change of the factory or of the controller ------------------------------------------


def test_an_issue_ends_with_the_factory_it_began_with(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path, state_dir: Path
) -> None:
    changing = shutil.copytree(EXAMPLES / "reproduce", tmp_path / "reproduce")
    before = fingerprint(changing)
    github.push_main(SHOP)
    amp.agent, amp.still_running = attempts(), FOREVER
    issue = github.open_issue("bug", "ready-for-factory")
    with start(changing, FACTORY_COMMIT=COMMIT) as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    for worker in changing.glob("workers/*/worker.md"):
        worker.write_text(f"{worker.read_text()}\nA sentence that came later.\n")
    assert fingerprint(changing) != before
    for run in amp.runs.values():
        run.still_running = 0
    amp.still_running = 0
    with start(changing) as controller:
        controller.wait_until(lambda: issue.said())
        controller.wait_until(lambda: the_record(state_dir)["endedAt"])

    assert not [task for task in amp.tasks() if "came later" in task]
    unknown = f"{PACKAGE} (commit unknown)"
    assert line(before, unknown) in issue.said()[0].splitlines()
    record = the_record(state_dir)
    assert record["fingerprint"] == before
    # Each run names the controller that started it.
    assert [run["controllerVersion"] for run in record["runs"]] == [CONTROLLER, unknown]


def test_work_from_before_the_fingerprint_goes_on_and_guesses_none(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path, state_dir: Path
) -> None:
    github.push_main(SHOP)
    amp.agent, amp.still_running = attempts(), FOREVER
    issue = github.open_issue("bug", "ready-for-factory")
    with start(EXAMPLES / "reproduce") as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    _without(state_dir / "state.json", "fingerprint", "controller_version")
    (file,) = (state_dir / "records").glob("*.json")
    _without(file, "fingerprint", "controllerVersion")
    for run in amp.runs.values():
        run.still_running = 0
    amp.still_running = 0
    with start(EXAMPLES / "reproduce") as controller:
        controller.wait_until(lambda: issue.said())
        controller.wait_until(lambda: the_record(state_dir)["endedAt"])

    unknown = f"_Factory with an unknown fingerprint, controller {PACKAGE} (commit unknown)._"
    assert unknown in issue.said()[0].splitlines()
    done = factory("export", str(tmp_path / "audit"), "--state-dir", str(state_dir))
    assert done.returncode == 0, done.stderr
    record = the_record(state_dir)
    assert "fingerprint" not in record
    assert ["controllerVersion" in run for run in record["runs"]] == [False, True]


def _without(file: Path, *names: str) -> None:
    """Takes these out of the file, wherever they are in it."""

    def cleaned(entries: dict[str, Any]) -> dict[str, Any]:
        return {name: value for name, value in entries.items() if name not in names}

    file.write_text(json.dumps(json.loads(file.read_text(), object_hook=cleaned)))


# --- On the page's interface --------------------------------------------------------------------


def test_the_interface_shows_both(
    github: FakeGitHub, amp: FakeAmp, start: Start, review: Path, tmp_path: Path
) -> None:
    folder = tmp_path / "page"
    folder.mkdir()
    interface = Interface(folder / "controller.sock")
    amp.agent = leaves()
    github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    options = "--interface", str(interface.path)
    with start(review, *options, FACTORY_COMMIT=COMMIT) as controller:
        controller.wait_until(lambda: any(i["endedAt"] for i in interface.items()))
        overview = interface.overview()
    ((shown,), (item,)) = overview["factories"], overview["workItems"]
    assert (shown["fingerprint"], shown["controllerVersion"]) == (fingerprint(review), CONTROLLER)
    assert item["fingerprint"] == fingerprint(review)
    assert [run["controllerVersion"] for run in item["runs"]] == [CONTROLLER]
