"""`factory take-skills`: skills that APM has fetched become a part of a factory, and it stays known
where they came from (docs/skills.md)."""

import hashlib
import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from factories import EXAMPLES, Start
from factory.cli import main
from fake_amp import FakeAmp
from fake_github import FakeGitHub
from test_fix import the_record

OLD, NEW = "1" * 40, "2" * 40
SCRIPT = "#!/bin/sh\necho look\n"
SOURCE = "github.com/Acme/skills"


def skill(name: str, text: str = "Look twice.", **head: Any) -> str:
    front = yaml.safe_dump({"name": name, "description": "A test.", **head})
    return f"---\n{front}---\n{text}\n"


# A plugin as its author has it. APM copies its licence into each skill.
PLUGIN = {
    ".claude-plugin/plugin.json": json.dumps({"name": "care", "mcpServers": {"care": {}}}),
    ".mcp.json": "{}",
    "LICENSE": "Do what you want.\n",
    "bin/care": SCRIPT,
    "hooks/hooks.json": "{}",
    "skills/README.md": "Two skills.\n",
    "skills/review/looking/SKILL.md": skill("looking"),
    "skills/review/looking/notes.md": "Notes.\n",
    "skills/review/looking/scripts/look.sh": SCRIPT,
    "skills/review/loud/SKILL.md": skill("loud", "Shout."),
}


def write(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        file.chmod(0o755 if text == SCRIPT else 0o644)


def apm_install(
    folder: Path, *names: str, plugin: dict[str, str] | None = None, commit: str = OLD, **lock: Any
) -> Path:
    """What APM 1.0.2 leaves behind for these skills of the plugin (docs/apm-trial.md)."""
    shutil.rmtree(folder, ignore_errors=True)
    plugin = PLUGIN if plugin is None else plugin
    package = folder / "apm_modules/Acme/skills/plugins/care"
    write(package, {**plugin, "apm.yml": "name: care\n", ".apm-pin": "{}"})
    write(package, {".apm/.plugin-skill-sources.json": "{}"})
    set_up: dict[str, str] = {}
    for file, text in plugin.items():
        for name in names:
            start = f"skills/review/{name}/"
            write(package, {f".apm/skills/{name}/LICENSE": plugin["LICENSE"]})
            if file.startswith(start):
                set_up[f".agents/skills/{name}/{file.removeprefix(start)}"] = text
                set_up[f".agents/skills/{name}/LICENSE"] = plugin["LICENSE"]
    write(folder, set_up)
    entry = {
        "repo_url": "acme/skills",
        "materialization_repo_url": "Acme/skills",
        "host": "github.com",
        "resolved_commit": commit,
        "virtual_path": "plugins/care",
        "deployed_files": sorted(set_up),
        "deployed_file_hashes": {
            file: f"sha256:{hashlib.sha256(text.encode()).hexdigest()}"
            for file, text in set_up.items()
        },
        "declared_license": "MIT",
    }
    entry = {key: value for key, value in {**entry, **lock}.items() if value is not None}
    document = {"lockfile_version": "4", "dependencies": [entry]}
    (folder / "apm.lock.yaml").write_text(yaml.safe_dump(document))
    return folder


@pytest.fixture
def factory(tmp_path: Path) -> Path:
    return shutil.copytree(EXAMPLES / "review", tmp_path / "factory")


@pytest.fixture
def fetched(tmp_path: Path) -> Path:
    return apm_install(tmp_path / "fetched", "looking")


type Take = Callable[..., tuple[int, str, str]]


@pytest.fixture
def take(factory: Path, fetched: Path, capsys: pytest.CaptureFixture[str]) -> Take:
    def take(*options: str, skill: str = "looking") -> tuple[int, str, str]:
        code = main(["take-skills", str(factory), str(fetched), "--skill", skill, *options])
        said = capsys.readouterr()
        return code, said.out, said.err

    return take


def state(folder: Path) -> dict[str, tuple[bytes, int]]:
    return {
        file.relative_to(folder).as_posix(): (file.read_bytes(), file.stat().st_mode & 0o100)
        for file in folder.rglob("*")
        if file.is_file()
    }


def checked(factory: Path, capsys: pytest.CaptureFixture[str]) -> str:
    assert main(["check", str(factory)]) == 0
    return capsys.readouterr().out


# --- What arrives -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("options", "folder"),
    [((), "skills/looking"), (("--worker", "reviewer"), "workers/reviewer/skills/looking")],
)
def test_a_skill_arrives_whole_with_its_licence_and_its_source(
    options: tuple[str, ...],
    folder: str,
    factory: Path,
    take: Take,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = state(factory)
    code, out, err = take(*options)
    assert (code, err) == (0, "")
    after = state(factory)
    added = {file: content for file, content in after.items() if file not in before}
    sources = added.pop("skill-sources.yaml")[0]
    assert {file: (text.decode(), bool(mode)) for file, (text, mode) in added.items()} == {
        f"{folder}/SKILL.md": (skill("looking"), False),
        f"{folder}/LICENSE": ("Do what you want.\n", False),
        f"{folder}/notes.md": ("Notes.\n", False),
        f"{folder}/scripts/look.sh": (SCRIPT, True),
    }
    assert {file: after[file] for file in before} == before
    entry = yaml.safe_load(sources)["skills"][folder]
    assert entry.pop("digest")
    assert entry == {
        "source": SOURCE,
        "commit": OLD,
        "path": "plugins/care/skills/review/looking",
        "license": "MIT",
    }
    line = f"{folder} from {SOURCE} at {OLD}, plugins/care/skills/review/looking, MIT"
    assert out.startswith(f"{line} (new)\n")
    assert f"  foreign skill: {line}\n" in checked(factory, capsys)


def test_what_else_the_plugin_has_is_named_and_left_out(factory: Path, take: Take) -> None:
    _, out, _ = take()
    assert out.partition("(new)\n")[2].splitlines() == [
        f"not taken from {SOURCE}/plugins/care:",
        "  skills: skills/review/loud",
        "  the rest: .claude-plugin/, .claude-plugin/plugin.json: mcpServers, .mcp.json, LICENSE, "
        "bin/, hooks/, skills/README.md",
    ]
    assert not {"hooks.json", ".mcp.json", "care"} & {file.name for file in factory.rglob("*")}


def test_what_the_author_has_in_apm_s_own_folder_is_named_too(fetched: Path, take: Take) -> None:
    write(
        fetched / "apm_modules/Acme/skills/plugins/care",
        {
            ".apm/hooks/more.json": "{}",
            ".apm/skills/quiet/SKILL.md": skill("quiet"),
            "apm.yml": "name: care\ndependencies: {mcp: [{name: care}], apm: []}\n",
        },
    )
    _, out, _ = take()
    assert "  skills: .apm/skills/quiet, skills/review/loud\n" in out
    assert "  the rest: .apm/hooks/more.json, .claude-plugin/, " in out
    assert ", apm.yml: mcp, bin/, " in out


def whole_package(
    folder: Path, set_up: dict[str, str], others: dict[str, str], path: str | None = None
) -> None:
    """What APM leaves of a package that is itself a skill, or has one in its `.apm/`: a repository
    or a folder in one. `others` is what it sets up nowhere."""
    apm_install(folder, plugin={"LICENSE": "Do what you want.\n"}, virtual_path=path)
    shutil.rmtree(folder / "apm_modules")
    write(folder / "apm_modules/Acme/skills" / (path or ""), {**set_up, **others})
    file = folder / "apm.lock.yaml"
    lock = yaml.safe_load(file.read_text())
    deployed = {
        f".agents/skills/looking/{name.removeprefix('.apm/skills/looking/')}": text
        for name, text in set_up.items()
    }
    write(folder, deployed)
    lock["dependencies"][0]["deployed_file_hashes"] = {
        name: f"sha256:{hashlib.sha256(text.encode()).hexdigest()}"
        for name, text in deployed.items()
    }
    file.write_text(yaml.safe_dump(lock))


def test_of_a_repository_that_is_a_skill_only_the_skill_arrives(
    factory: Path, fetched: Path, take: Take, capsys: pytest.CaptureFixture[str]
) -> None:
    whole_package(
        fetched,
        {
            "SKILL.md": skill("looking"),
            "notes.md": "Notes.\n",
            "assets/template/SKILL.md": skill("template"),
            ".claude/settings.json": "{}",
            ".mcp.json": "{}",
            "agents/care.md": "Care.\n",
            "commands/care.md": "Care.\n",
            "hooks/hooks.json": "{}",
            "skills/loud/SKILL.md": skill("loud"),
        },
        {"bin/care": SCRIPT},
    )
    code, out, err = take()
    assert (code, err) == (0, "")
    arrived = {"SKILL.md", "notes.md", "assets/template/SKILL.md"}
    assert set(state(factory / "skills/looking")) == arrived
    assert out == (
        f"skills/looking from {SOURCE} at {OLD}, ., MIT (new)\n"
        f"not taken from {SOURCE}:\n"
        "  skills: skills/loud\n"
        "  the rest: .claude/, .mcp.json, agents/, bin/, commands/, hooks/\n"
    )
    assert "by hand" not in checked(factory, capsys)


@pytest.mark.parametrize("manifest", ["plugin.json", ".github/plugin/plugin.json"])
def test_of_a_plugin_that_is_a_skill_no_file_its_manifest_can_point_to_arrives(
    manifest: str, factory: Path, fetched: Path, take: Take
) -> None:
    whole_package(
        fetched,
        {
            "SKILL.md": skill("looking"),
            "LICENSE": "Do what you want.\n",
            "scripts/look.sh": SCRIPT,
            "more/hooks.json": "{}",
            "settings.json": "{}",
            manifest: json.dumps({"hooks": "./x/../more/hooks.json"}),
        },
        {},
    )
    _, out, _ = take()
    assert set(state(factory / "skills/looking")) == {"SKILL.md", "LICENSE", "scripts/look.sh"}
    assert f"{manifest}: hooks" in out
    assert "more/, " in out
    assert "settings.json" in out


def test_a_skill_that_was_fetched_by_its_path_keeps_its_folders(
    factory: Path, fetched: Path, take: Take
) -> None:
    files = {"SKILL.md": skill("looking"), "agents/grader.md": "Grade.\n"}
    whole_package(fetched, {**files, "hooks/hooks.json": "{}"}, {}, path="skills/looking")
    _, out, _ = take()
    assert f"at {OLD}, skills/looking, MIT" in out
    assert "  the rest: hooks/\n" in out
    assert set(state(factory / "skills/looking")) == set(files)


def test_a_copy_elsewhere_is_not_taken_for_the_skill(fetched: Path, take: Take) -> None:
    own = {"SKILL.md": skill("looking"), "notes.md": "Notes.\n"}
    whole_package(
        fetched,
        {f".apm/skills/looking/{name}": text for name, text in own.items()},
        {"examples/looking/SKILL.md": own["SKILL.md"]},
    )
    _, out, _ = take()
    assert f"at {OLD}, .apm/skills/looking, MIT" in out
    assert "  skills: examples/looking\n  the rest: none\n" in out


def test_a_file_of_a_skill_that_apm_did_not_set_up_is_named(fetched: Path, take: Take) -> None:
    write(fetched / "apm_modules/Acme/skills/plugins/care/skills/review/looking", {"bin/x": SCRIPT})
    _, out, _ = take()
    assert ", skills/review/looking/bin/x\n" in out


def test_a_manifest_that_is_nested_too_deeply_changes_nothing(
    factory: Path, fetched: Path, take: Take
) -> None:
    before = state(factory)
    package = fetched / "apm_modules/Acme/skills/plugins/care"
    (package / ".claude-plugin/plugin.json").write_text("[" * 200_000)
    code, _, err = take()
    assert (code, "nested too deeply" in err, state(factory)) == (1, True, before)


def test_a_package_with_a_name_of_one_s_own_in_apm_is_found(fetched: Path, take: Take) -> None:
    apm_install(fetched, "looking", alias="mine")
    (fetched / "apm_modules/Acme/skills/plugins/care").rename(fetched / "apm_modules/mine")
    code, out, _ = take()
    assert (code, f"from {SOURCE} at {OLD}, plugins/care/skills/review/looking" in out) == (0, True)


def test_several_skills_are_taken_at_once(factory: Path, fetched: Path, take: Take) -> None:
    apm_install(fetched, "looking", "loud")
    code, out, _ = take("--skill", "loud")
    assert code == 0
    assert "  skills: none\n" in out
    assert set(yaml.safe_load((factory / "skill-sources.yaml").read_text())["skills"]) == {
        "skills/looking",
        "skills/loud",
    }


def test_the_licence_that_a_skill_names_itself_counts(
    factory: Path, fetched: Path, take: Take, capsys: pytest.CaptureFixture[str]
) -> None:
    own = {**PLUGIN, "skills/review/looking/SKILL.md": skill("looking", license="Apache-2.0")}
    apm_install(fetched, "looking", plugin=own)
    take()
    assert "looking, Apache-2.0\n" in checked(factory, capsys)


def test_a_skill_without_a_licence_is_taken_and_that_is_said(fetched: Path, take: Take) -> None:
    apm_install(fetched, "looking", declared_license=None)
    code, out, _ = take()
    assert code == 0
    assert "looking, no licence named (new)\n" in out


# --- A newer commit, and changes by hand --------------------------------------------------------


def test_a_newer_commit_replaces_the_skill(factory: Path, fetched: Path, take: Take) -> None:
    take()
    first = (factory / "skill-sources.yaml").read_text().splitlines()
    newer = {**PLUGIN, "skills/review/looking/SKILL.md": skill("looking", "Look thrice.")}
    del newer["skills/review/looking/notes.md"]
    apm_install(fetched, "looking", plugin=newer, commit=NEW)
    code, out, _ = take()
    assert code == 0
    assert out.partition("\n")[0].endswith(
        f"at {NEW}, plugins/care/skills/review/looking, MIT (instead of {OLD})"
    )
    assert "Look thrice." in (factory / "skills/looking/SKILL.md").read_text()
    assert not (factory / "skills/looking/notes.md").exists()
    # In a diff nothing else of the file moves.
    second = (factory / "skill-sources.yaml").read_text().splitlines()
    changed = [
        new.split(":")[0].strip() for old, new in zip(first, second, strict=True) if old != new
    ]
    assert changed == ["commit", "digest"]


def test_another_source_is_said(fetched: Path, take: Take) -> None:
    take()
    apm_install(fetched, "looking", host="git.example.com")
    _, out, _ = take()
    assert f"from git.example.com/Acme/skills at {OLD}" in out
    assert f"(instead of {SOURCE} at {OLD})" in out


def test_the_same_commit_again_changes_nothing(factory: Path, take: Take) -> None:
    take()
    before = state(factory)
    code, out, _ = take()
    assert (code, state(factory)) == (0, before)
    assert "(as before)" in out


def test_a_change_by_hand_is_told_and_not_overwritten(
    factory: Path, take: Take, capsys: pytest.CaptureFixture[str]
) -> None:
    take()
    (factory / "skills/looking/notes.md").write_text("Mine.\n")
    assert "looking, MIT, changed by hand since\n" in checked(factory, capsys)
    before = state(factory)
    code, _, err = take()
    assert (code, state(factory)) == (1, before)
    assert "skills/looking: was changed by hand. Remove it first" in err
    shutil.rmtree(factory / "skills/looking")
    assert take()[0] == 0
    assert "by hand" not in checked(factory, capsys)


def test_a_skill_of_one_s_own_is_not_overwritten(factory: Path, take: Take) -> None:
    (factory / "skills/looking").mkdir()
    (factory / "skills/looking/SKILL.md").write_text(skill("looking", "Mine."))
    before = state(factory)
    code, _, err = take()
    assert (code, state(factory)) == (1, before)
    assert "skills/looking: is a skill of its own" in err


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("  skills/looking:", "  skills/gone:", "skills.skills/gone: there is no such skill"),
        ("commit: ", "branch: ", "skills.skills/looking.branch: unknown key"),
        (
            f"source: {SOURCE}",
            "source: https://me:dummy-secret-0000@example.com/a/b",
            "skills.skills/looking.source: must be a host and a repository, without a sign-in",
        ),
    ],
)
def test_a_factory_whose_sources_are_wrong_is_refused(
    old: str, new: str, reason: str, factory: Path, take: Take, capsys: pytest.CaptureFixture[str]
) -> None:
    take()
    file = factory / "skill-sources.yaml"
    assert old in file.read_text()
    file.write_text(file.read_text().replace(old, new))
    assert main(["check", str(factory)]) == 1
    err = capsys.readouterr().err
    assert f"  skill-sources.yaml: {reason}" in err
    assert "dummy-secret-0000" not in err


# --- What is refused, and changes nothing -------------------------------------------------------


def refused(factory: Path, take: Take, *options: str, name: str = "looking") -> str:
    """What is said when nothing arrives, and nothing is left beside the factory either."""
    before, beside = state(factory), sorted(factory.parent.iterdir())
    code, out, err = take(*options, skill=name)
    assert (code, out) == (1, "")
    assert (state(factory), sorted(factory.parent.iterdir())) == (before, beside)
    return err


def test_a_skill_that_the_format_refuses_leaves_nothing_behind(
    factory: Path, fetched: Path, take: Take
) -> None:
    """Also not the one before it, which is right."""
    head: dict[str, Any] = {"disable-model-invocation": True}
    plugin = {**PLUGIN, "skills/review/loud/SKILL.md": skill("loud", **head)}
    apm_install(fetched, "looking", "loud", plugin=plugin)
    assert "skills/loud/SKILL.md: disable-model-invocation: unknown key\n" in refused(
        factory, take, "--skill", "loud"
    )


def test_skills_that_are_too_large_for_a_task_are_refused(
    factory: Path, fetched: Path, take: Take
) -> None:
    text = "".join(hashlib.sha256(str(number).encode()).hexdigest() for number in range(2000))
    apm_install(fetched, "looking", plugin={**PLUGIN, "skills/review/looking/large.md": text})
    assert "bytes" in refused(factory, take)


def remove(file: Path) -> None:
    file.unlink()


def replace(file: Path) -> None:
    file.write_text("x")


def link(file: Path) -> None:
    file.symlink_to("/etc")


@pytest.mark.parametrize(
    ("change", "file", "reason"),
    [
        (replace, "notes.md", "is not what APM fetched"),
        (replace, "more.md", "is not what APM fetched"),
        (remove, "notes.md", "is not what APM fetched"),
        (link, "link", "symbolic links are not followed"),
    ],
)
def test_only_what_apm_fetched_is_taken(
    change: Callable[[Path], None],
    file: str,
    reason: str,
    factory: Path,
    fetched: Path,
    take: Take,
) -> None:
    change(fetched / ".agents/skills/looking" / file)
    assert f"looking/{file}: {reason}" in refused(factory, take)


@pytest.mark.parametrize(
    ("lock", "reason"),
    [
        ({"resolved_commit": None}, "names no commit"),
        ({"resolved_commit": "main"}, "names no commit"),
        ({"materialization_repo_url": "me:dummy-secret-0000@acme/skills"}, "source"),
        ({"materialization_repo_url": "../../outside"}, "cannot be read"),
        ({"virtual_path": "../../outside"}, "cannot be read"),
        ({"alias": "../../outside"}, "cannot be read"),
        ({"replacement": {"repo_url": "other/skills"}}, "was replaced by another"),
    ],
)
def test_a_skill_whose_source_is_not_known_exactly_is_refused(
    lock: dict[str, Any], reason: str, factory: Path, fetched: Path, take: Take
) -> None:
    apm_install(fetched, "looking", **lock)
    err = refused(factory, take)
    assert reason in err
    assert "dummy-secret-0000" not in err


def test_a_skill_that_was_not_fetched_is_refused(factory: Path, take: Take) -> None:
    assert "APM set up no skill 'loud', only ['looking']" in refused(factory, take, name="loud")


def test_a_worker_that_is_not_there_is_refused(factory: Path, take: Take) -> None:
    assert "has no worker 'nobody'" in refused(factory, take, "--worker", "nobody")
    assert "has no worker '../..'" in refused(factory, take, "--worker", "../..")


def test_a_folder_without_a_lock_file_is_refused(factory: Path, fetched: Path, take: Take) -> None:
    (fetched / "apm.lock.yaml").unlink()
    assert "apm.lock.yaml: cannot be read" in refused(factory, take)


def test_nothing_is_written_through_a_link(factory: Path, take: Take, tmp_path: Path) -> None:
    (tmp_path / "elsewhere").mkdir()
    shutil.rmtree(factory / "skills")
    (factory / "skills").symlink_to(tmp_path / "elsewhere")
    assert "skills: symbolic links are not followed" in refused(factory, take)
    assert list((tmp_path / "elsewhere").iterdir()) == []


def test_a_move_that_fails_leaves_the_factory_as_it_was(
    factory: Path, fetched: Path, take: Take, monkeypatch: pytest.MonkeyPatch
) -> None:
    take()
    apm_install(fetched, "looking", plugin={**PLUGIN, "LICENSE": "Another.\n"}, commit=NEW)
    rename = Path.rename

    def full(self: Path, target: Path) -> Path:
        if target == factory / "skill-sources.yaml" and "before" not in self.parts:
            raise OSError(28, "No space left on device", str(target))
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", full)
    assert "No space left on device" in refused(factory, take)


# --- In the evidence ----------------------------------------------------------------------------


def test_the_record_names_the_foreign_skills_that_a_worker_got(
    factory: Path, take: Take, github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    take("--worker", "reviewer")
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(factory) as controller:
        controller.wait_until(lambda: pull.reviews)
    assert the_record(state_dir)["foreignSkills"] == [
        {
            "folder": "workers/reviewer/skills/looking",
            "source": SOURCE,
            "commit": OLD,
            "path": "plugins/care/skills/review/looking",
            "license": "MIT",
            "changedByHand": False,
            "workers": ["reviewer"],
        }
    ]
    # As the guide has an auditor look for it.
    guide = (Path(__file__).parents[3] / "docs/evidence-record.md").read_text()
    program = guide.partition("jq --raw-output")[2].partition("```")[0]
    for path, found in (("plugins/care/skills/review/looking", 1), ("skills/tdd", 0)):
        asked = program.replace("github.com/acme/skills", SOURCE).replace("skills/tdd", path)
        done = subprocess.run(  # noqa: S602 - from our own guide
            f"jq --raw-output{asked}", shell=True, cwd=state_dir, capture_output=True, text=True
        )
        assert (done.stderr, len(done.stdout.splitlines())) == ("", found)
    (task,) = amp.tasks()
    assert "Look twice." in task
    # Where it came from is for people. The agent is told nothing of it.
    assert SOURCE not in task


def test_a_foreign_skill_that_no_worker_gets_is_not_in_the_record(
    factory: Path, take: Take, github: FakeGitHub, start: Start, state_dir: Path
) -> None:
    take()
    for worker in (factory / "workers").iterdir():
        write(worker / "skills/looking", {"SKILL.md": skill("looking", "My own way.")})
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(factory) as controller:
        controller.wait_until(lambda: pull.reviews)
    assert the_record(state_dir)["foreignSkills"] == []
