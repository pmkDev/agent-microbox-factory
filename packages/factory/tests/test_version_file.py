"""`factory version`: what a version file says, and what has none (docs/versions.md)."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from factories import EXAMPLES, SHIPPED
from factory.cli import main
from factory.digest import digest_of_files
from factory.plan import load_plan
from factory.schema import violations
from test_trial_result import FOUND, NOTHING, Desk, answers, costs

SOURCE = "github.com/acme/skills"
COMMIT = "1" * 40


class Shelf:
    """A folder with factories, and the command that is called there."""

    def __init__(self, folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.folder = folder
        self.out = ""
        self.err = ""
        self._capsys = capsys

    def factory(self, kind: Path) -> Path:
        """A copy, without the foreign skills that a shipped factory may have."""
        factory = shutil.copytree(kind, self.folder / kind.name)
        sources = factory / "skill-sources.yaml"
        if sources.exists():
            for folder in yaml.safe_load(sources.read_text())["skills"]:
                shutil.rmtree(factory / folder)
            sources.unlink()
        return factory

    def result(self, factory: Path, **changed: Any) -> Path:
        """What a passed trial of this factory leaves."""
        result = {
            "schemaVersion": 1,
            "factory": "A factory",
            "behaviour": load_plan(factory).behaviour,
            "withoutSkills": False,
            "model": "real",
            "controllerVersion": "0.1.0",
            "set": {"name": "cases", "digest": "a" * 64},
            "cases": [
                {"name": "one", "passed": True, "repeated": False},
                {"name": "two", "passed": True, "repeated": True},
            ],
            "notTried": [],
            "passed": True,
            "countsForVersion": True,
            "cost": {"usd": 0.00005, "incomplete": False},
            "endedAt": "2026-12-30T12:00:00Z",
            **changed,
        }
        file = self.folder / "trial.json"
        file.write_text(json.dumps(result))
        return file

    def version(self, factory: Path, *trials: Path, options: tuple[str, ...] = ()) -> int:
        given = [text for trial in trials for text in ("--trial", str(trial))]
        code = main(["version", str(factory), *given, *options])
        self.out, self.err = self._capsys.readouterr()
        return code

    def file(self, factory: Path) -> Path:
        return self.folder / f"{factory.name}.version.json"

    def written(self, factory: Path) -> dict[str, Any]:
        document = json.loads(self.file(factory).read_text())
        assert list(violations(document, "version-file.schema.json")) == []
        return document

    def fingerprint(self, factory: Path) -> str:
        assert main(["check", str(factory)]) == 0
        lines = self._capsys.readouterr().out.splitlines()
        return next(line.split()[-1] for line in lines if "fingerprint: " in line)

    def allow(self, *sources: str, name: str = "allowed-skill-sources.yaml") -> Path:
        file = self.folder / name
        file.write_text(yaml.safe_dump({"schemaVersion": 1, "sources": list(sources)}))
        return file


@pytest.fixture
def shelf(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Shelf:
    return Shelf(tmp_path, capsys)


Take = Callable[..., None]


@pytest.fixture
def take(shelf: Shelf) -> Take:
    """Puts a foreign skill into a factory, as `factory take-skills` leaves it."""

    def take(factory: Path, folder: str, **source: str) -> None:
        text = "---\nname: tdd\ndescription: Tests.\n---\nTest first.\n"
        (factory / folder).mkdir(parents=True)
        (factory / folder / "SKILL.md").write_text(text + source.pop("more", ""))
        file = factory / "skill-sources.yaml"
        if not file.exists():
            file.write_text("schemaVersion: 1\nskills: {}\n")
        document = yaml.safe_load(file.read_text())
        entry = {"source": SOURCE, "commit": COMMIT, "path": "skills/tdd", "license": "MIT"}
        document["skills"][folder] = {**entry, "digest": digest(factory / folder), **source}
        file.write_text(yaml.safe_dump(document))

    return take


def digest(folder: Path) -> str:
    return digest_of_files(folder, [file.name for file in folder.iterdir()], [])


# --- What it says -------------------------------------------------------------------------------


def test_the_file_lies_next_to_the_factory_and_says_what_the_version_consists_of(
    shelf: Shelf, take: Take
) -> None:
    factory = shelf.factory(SHIPPED / "bugfix")
    take(factory, "workers/implementer/skills/tdd")
    shelf.allow(SOURCE)
    trial = shelf.result(factory)
    before = shelf.fingerprint(factory)
    assert shelf.version(factory, trial) == 0
    result = json.loads(trial.read_text())
    assert shelf.written(factory) == {
        "schemaVersion": 1,
        "factory": "Bugfix factory",
        "fingerprint": before,
        "behaviour": result["behaviour"],
        "foreignSkills": [
            {
                "folder": "workers/implementer/skills/tdd",
                "source": SOURCE,
                "commit": COMMIT,
                "path": "skills/tdd",
                "license": "MIT",
            }
        ],
        "trials": [result],
        "notTried": {"stages": ["rework"], "foreman": "foreman"},
    }
    assert shelf.fingerprint(factory) == before
    assert shelf.out == (
        f"{shelf.file(factory)}: written\n"
        "  name: Bugfix factory\n"
        f"  fingerprint: {before}\n"
        f"  foreign skill: workers/implementer/skills/tdd from {SOURCE} at {COMMIT}, skills/tdd, "
        "MIT\n"
        f"  sources allowed by: {shelf.folder / 'allowed-skill-sources.yaml'}\n"
        "  trial: cases, 2 cases passed, 1 repeated, $0.00005, 2026-12-30T12:00:00Z\n"
        "  not tried: the stage rework, the foreman's choices\n"
    )


def test_a_factory_without_a_kind_of_trial_has_a_version_that_says_so(shelf: Shelf) -> None:
    factory = shelf.factory(SHIPPED / "feature")
    assert shelf.version(factory) == 0
    document = shelf.written(factory)
    assert document["trials"] == []
    assert document["notTried"]["stages"] == ["specify", "agree", "build", "rework"]
    assert shelf.version(factory, shelf.result(factory)) == 1
    assert "there is no kind of trial for a factory like this" in shelf.err


def test_the_result_of_a_trial_is_taken_as_the_command_wrote_it(
    tmp_path: Path, shelf: Shelf, desk: Desk
) -> None:
    assert desk.try_it("--result", "result.json") == 0
    assert shelf.version(desk.factory, tmp_path / "result.json") == 0
    document = shelf.written(desk.factory)
    assert document["trials"] == [json.loads((tmp_path / "result.json").read_text())]
    assert document["notTried"]["stages"] == []


@pytest.fixture
def desk(
    tmp_path: Path, amp: Any, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Desk:
    monkeypatch.chdir(tmp_path)
    amp.agent, amp.usage = answers(FOUND, NOTHING), costs(0.4)
    return Desk(tmp_path, amp, capsys)


def test_a_changed_limit_needs_a_new_file_and_no_new_trial(shelf: Shelf) -> None:
    factory = shelf.factory(SHIPPED / "bugfix")
    trial = shelf.result(factory)
    assert shelf.version(factory, trial) == 0
    before = shelf.written(factory)
    file = factory / "factory.yaml"
    file.write_text(file.read_text().replace("reworkRounds: 2", "reworkRounds: 1"))
    assert shelf.version(factory, trial) == 0
    after = shelf.written(factory)
    assert after["fingerprint"] != before["fingerprint"]
    assert after["behaviour"] == before["behaviour"]


def test_the_command_can_be_called_in_the_factory(
    shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = shelf.factory(SHIPPED / "feature")
    monkeypatch.chdir(factory)
    assert shelf.version(Path()) == 0
    assert shelf.written(factory)["factory"] == "Feature factory"


def test_of_a_linked_factory_the_file_lies_next_to_the_link(shelf: Shelf) -> None:
    factory = shelf.factory(SHIPPED / "feature")
    (shelf.folder / "there").mkdir()
    link = shelf.folder / "there/linked"
    link.symlink_to(factory)
    assert shelf.version(link) == 0
    assert (shelf.folder / "there/linked.version.json").is_file()
    # The system follows the link before it goes up, so this is the factory itself.
    assert shelf.version(link / "../feature") == 0
    assert shelf.file(factory).is_file()


# --- Trials that do not count -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({"behaviour": "b" * 64}, "was run with another behaviour"),
        ({"cases": [{"name": "one", "passed": False, "repeated": True}]}, "did not pass: one"),
        ({"notTried": ["three"]}, "is not complete: three not tried"),
        ({"cases": []}, "has no cases"),
        ({"withoutSkills": True}, "was run without the skills"),
        ({"model": "mock"}, "was not run with a real model"),
        ({"model": "unknown"}, "was not run with a real model"),
        ({"passed": False}, "says itself that it does not count"),
        ({"countsForVersion": False}, "says itself that it does not count"),
        ({"endedAt": 1}, "endedAt"),
        ({"endedAt": "yesterday"}, "does not say when it ended"),
        (
            {"cases": [{"name": "one", "passed": True, "repeated": r} for r in (False, True)]},
            "twice",
        ),
        ({"cost": None}, "names no cost"),
        ({"cost": {"usd": -3, "incomplete": False}}, "cost.usd"),
        ({"cost": {"usd": 10**30, "incomplete": False}}, "is too long"),
        ({"cost": {"usd": float("nan"), "incomplete": False}}, "not valid JSON"),
    ],
)
def test_a_trial_that_does_not_count_makes_no_version(
    changed: dict[str, Any], reason: str, shelf: Shelf
) -> None:
    factory = shelf.factory(SHIPPED / "bugfix")
    assert shelf.version(factory, shelf.result(factory)) == 0
    before = shelf.file(factory).read_bytes()
    assert shelf.version(factory, shelf.result(factory, **changed)) == 1
    assert f"{factory}: refused\n" in shelf.err
    assert "trial.json: " in shelf.err
    assert reason in shelf.err
    assert shelf.file(factory).read_bytes() == before


def test_a_trial_set_counts_once(shelf: Shelf) -> None:
    factory = shelf.factory(SHIPPED / "bugfix")
    trial = shelf.result(factory)
    assert shelf.version(factory, trial, trial) == 1
    assert "is of the same trial set as another one" in shelf.err
    first = trial.rename(shelf.folder / "first.json")
    second = shelf.result(factory, set={"name": "own", "digest": "b" * 64})
    assert shelf.version(factory, first, second) == 0
    assert [trial["set"]["name"] for trial in shelf.written(factory)["trials"]] == ["cases", "own"]


def test_a_changed_word_needs_a_new_trial(shelf: Shelf) -> None:
    factory = shelf.factory(SHIPPED / "bugfix")
    trial = shelf.result(factory)
    with (factory / "stages/fix.md").open("a") as prompt:
        prompt.write("Look twice.\n")
    assert shelf.version(factory, trial) == 1
    assert "was run with another behaviour" in shelf.err


def test_a_factory_that_can_be_tried_needs_a_trial(shelf: Shelf) -> None:
    factory = shelf.factory(SHIPPED / "review")
    assert shelf.version(factory) == 1
    assert "there is no version without a passed trial" in shelf.err
    assert not shelf.file(factory).exists()


@pytest.mark.parametrize(
    "text", [None, "{", "[]", "[" * 200_000, '{"a": 1, "a": 2}', '{"a": 1e999}']
)
def test_a_result_that_cannot_be_read_is_refused(text: str | None, shelf: Shelf) -> None:
    factory = shelf.factory(SHIPPED / "review")
    file = shelf.folder / "own.json"
    if text is not None:
        file.write_text(text)
    assert shelf.version(factory, file) == 1
    assert "own.json: " in shelf.err


# --- Foreign skills that no version has ---------------------------------------------------------


def test_a_source_has_to_be_on_the_list(shelf: Shelf, take: Take) -> None:
    factory = shelf.factory(SHIPPED / "feature")
    take(factory, "workers/implementer/skills/tdd")
    refusal = f"tdd: comes from {SOURCE}, which is not on the list of allowed sources"
    assert shelf.version(factory) == 1
    assert refusal in shelf.err
    shelf.allow("github.com/acme/other", f"{SOURCE}-too")
    assert shelf.version(factory) == 1
    assert refusal in shelf.err
    own = shelf.allow(SOURCE, name="own.yaml")
    assert shelf.version(factory, options=("--allowed-sources", str(own))) == 0


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("sources: []\n", "'schemaVersion' is missing"),
        ("schemaVersion: 1\nsources: [https://me:dummy-secret-0000@a.example/b]\n", "sources.0"),
        ("schemaVersion: 1\nsources: https://me:dummy-secret-0000@a.example/b\n", "sources: "),
        ("schemaVersion: 1\nsources: []\nmore: 1\n", "more: unknown key"),
    ],
)
def test_a_list_that_is_wrong_is_refused_without_showing_a_sign_in(
    text: str, reason: str, shelf: Shelf
) -> None:
    factory = shelf.factory(SHIPPED / "feature")
    (shelf.folder / "allowed-skill-sources.yaml").write_text(text)
    assert shelf.version(factory) == 1
    assert reason in shelf.err
    assert "dummy-secret-0000" not in shelf.err


def test_a_list_that_was_named_has_to_be_there(shelf: Shelf) -> None:
    factory = shelf.factory(SHIPPED / "feature")
    assert shelf.version(factory, options=("--allowed-sources", "missing.yaml")) == 1
    assert "missing.yaml: is no file" in shelf.err


def test_a_skill_that_was_changed_by_hand_can_be_made_ones_own(shelf: Shelf, take: Take) -> None:
    factory = shelf.factory(SHIPPED / "feature")
    take(factory, "workers/implementer/skills/tdd")
    shelf.allow(SOURCE)
    with (factory / "workers/implementer/skills/tdd/SKILL.md").open("a") as text:
        text.write("Or later.\n")
    assert shelf.version(factory) == 1
    assert f"was changed by hand and is no longer what {SOURCE} has" in shelf.err
    assert "delete its entry in skill-sources.yaml" in shelf.err
    (factory / "skill-sources.yaml").write_text("schemaVersion: 1\nskills: {}\n")
    assert shelf.version(factory) == 0
    assert shelf.written(factory)["foreignSkills"] == []


IMPLEMENTER, REVIEWER = "workers/implementer/skills/tdd", "workers/reviewer/skills/tdd"


@pytest.mark.parametrize(
    "skills",
    [
        {"skills/tdd": {}},
        {IMPLEMENTER: {}, REVIEWER: {}},
        {IMPLEMENTER: {}, REVIEWER: {"commit": "2" * 40, "more": "Newer.\n"}},
        {IMPLEMENTER: {}, REVIEWER: {"source": "github.com/acme/copy"}},
        {IMPLEMENTER: {}, REVIEWER: {"source": "github.com/Acme/skills.git", "more": "Newer.\n"}},
        {IMPLEMENTER: {}, REVIEWER: {"path": "./skills/tdd/", "more": "Newer.\n"}},
    ],
)
def test_a_reviewer_shares_no_foreign_skill_with_the_worker_whose_work_it_reads(
    skills: dict[str, dict[str, str]], shelf: Shelf, take: Take
) -> None:
    factory = shelf.factory(EXAMPLES / "agree")
    shelf.allow(SOURCE, "github.com/acme/copy", "github.com/Acme/skills.git")
    for folder, source in skills.items():
        take(factory, folder, **source)
    assert shelf.version(factory) == 1
    assert "the reviewer 'reviewer' has it, and so has 'implementer'" in shelf.err


def test_a_reviewer_can_have_another_foreign_skill(shelf: Shelf, take: Take) -> None:
    factory = shelf.factory(EXAMPLES / "agree")
    shelf.allow(SOURCE)
    take(factory, IMPLEMENTER)
    take(factory, REVIEWER, path="skills/other", more="Another one.\n")
    assert shelf.version(factory) == 0


def test_every_reason_is_said_at_once(shelf: Shelf, take: Take) -> None:
    factory = shelf.factory(SHIPPED / "bugfix")
    take(factory, "skills/tdd", digest="c" * 64)
    assert shelf.version(factory) == 1
    for reason in ("without a passed trial", "not on the list", "changed by hand"):
        assert reason in shelf.err
    (shelf.folder / "allowed-skill-sources.yaml").write_text("sources: 1\n")
    assert shelf.version(factory) == 1
    for reason in ("without a passed trial", "'schemaVersion' is missing", "changed by hand"):
        assert reason in shelf.err
