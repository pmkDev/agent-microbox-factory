"""The skills of a worker reach its agent, further files included (docs/factory-format.md)."""

import json
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
from factories import EXAMPLES, SHOP, Start, attempts, fixes, in_turn, proposes
from factory.cli import main
from factory.github import Subject
from factory.plan import load_plan
from factory.skills import FILES_FOLDER
from fake_amp import FakeAmp
from fake_github import FakeGitHub

RELEASE = "bug", "ready-for-factory"
SCRIPT = b"#!/bin/sh\necho 'from $HOME'\n"
BINARY = bytes(range(256))


def with_skill(factory: Path, folder: str, name: str, files: dict[str, bytes]) -> Path:
    """This factory with a skill in `folder`, whose files ending in `.sh` can be executed."""
    skill = factory / folder / name
    text = f"---\nname: {name}\ndescription: A test.\n---\nUse {name}. See [notes](notes.md).\n"
    for path, content in {"SKILL.md": text.encode(), **files}.items():
        (skill / path).parent.mkdir(parents=True, exist_ok=True)
        (skill / path).write_bytes(content)
        (skill / path).chmod(0o755 if path.endswith(".sh") else 0o644)
    return factory


def example(name: str, folder: Path) -> Path:
    return shutil.copytree(EXAMPLES / name, folder / "factory")


@dataclass
class Seen:
    """What an agent finds when the box starts its task."""

    arguments: str
    prompt: str
    # By their paths from the folder for the files of skills.
    files: dict[str, tuple[bytes, bool]]
    # What the task left in the folder that it was started in.
    workspace: list[str]


def started(task: str, folder: Path) -> Seen:
    """Runs a task as a box does, with a `claude` that only looks, and another place for the
    files, so that tests can run side by side."""
    box = folder / f"box-{len(list(folder.glob('box-*')))}"
    (box / "bin").mkdir(parents=True)
    (box / "workspace").mkdir()
    claude = box / "bin/claude"
    claude.write_text(f'#!/bin/sh\necho "$@" > {box}/arguments\ncat > {box}/prompt\n')
    claude.chmod(0o755)
    there = box / "skills"
    subprocess.run(
        ["/bin/sh", "-c", task.replace(FILES_FOLDER, str(there))],
        env={"PATH": f"{box}/bin:{os.environ['PATH']}"},
        cwd=box / "workspace",
        check=True,
    )
    return Seen(
        arguments=(box / "arguments").read_text(),
        prompt=(box / "prompt").read_text().replace(str(there), FILES_FOLDER),
        files={
            file.relative_to(there).as_posix(): (
                file.read_bytes(),
                bool(file.stat().st_mode & stat.S_IXUSR),
            )
            for file in there.rglob("*")
            if file.is_file()
        },
        workspace=os.listdir(box / "workspace"),
    )


def test_a_reviewer_finds_the_files_of_its_skills_and_can_only_read_them(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    factory = with_skill(
        example("review", tmp_path),
        "skills",
        "judging",
        {"notes.md": b"Look twice.\n", "scripts/look.sh": SCRIPT, "a b/'$x'.bin": BINARY},
    )
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(factory) as controller:
        controller.wait_until(lambda: pull.reviews)
    (task,) = amp.tasks()
    seen = started(task, tmp_path)
    assert seen.files == {
        "judging/notes.md": (b"Look twice.\n", False),
        "judging/scripts/look.sh": (SCRIPT, True),
        "judging/a b/'$x'.bin": (BINARY, False),
    }
    assert seen.workspace == []
    assert seen.arguments.endswith("--tools Read,Grep,Glob,Write\n")
    assert f"Its further files are in the folder {FILES_FOLDER}/judging," in seen.prompt


def test_skills_stand_behind_a_text_that_the_factory_comes_first(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    factory = with_skill(example("review", tmp_path), "skills", "one", {})
    with_skill(factory, "workers/reviewer/skills", "two", {})
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(factory) as controller:
        controller.wait_until(lambda: pull.reviews)
    (task,) = amp.tasks()
    # Neither has a further file, so there is nothing to unpack and no folder to name.
    assert task.startswith("claude -p ")
    assert FILES_FOLDER not in task
    worker, preface, one, two = (
        task.index(text)
        for text in ("You review pull requests.", "Skills follow.", "Use one.", "Use two.")
    )
    assert worker < preface < one < two
    for text in (
        "here nobody answers",
        "belongs into the file with your answer",
        "You cannot call other skills",
        "those count and not the skill",
    ):
        assert text in task[preface:one]


def test_a_worker_without_skills_is_told_nothing_about_them(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    factory = example("review", tmp_path)
    shutil.rmtree(factory / "skills")
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(factory) as controller:
        controller.wait_until(lambda: pull.reviews)
    assert "Skills follow." not in amp.tasks()[0]


def test_a_worker_s_own_skill_replaces_a_shared_one_with_all_its_files(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    factory = with_skill(example("review", tmp_path), "skills", "judging", {"shared.md": b"1"})
    with_skill(factory, "workers/reviewer/skills", "judging", {"own.md": b"2"})
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(factory) as controller:
        controller.wait_until(lambda: pull.reviews)
    assert list(started(amp.tasks()[0], tmp_path).files) == ["judging/own.md"]


def test_an_issue_in_work_keeps_the_files_it_began_with(
    github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    """The worker of both stages has a skill, and so has the foreman, who chooses between them."""
    factory = example("fix", tmp_path)
    file = factory / "factory.yaml"
    ways = "to: [{stage: fix, when: It is a bug.}, {stage: end, when: It is none.}]"
    file.write_text(file.read_text().replace("to: fix", ways))
    with_skill(factory, "workers/implementer/skills", "testing", {"notes.md": b"old\n"})
    with_skill(factory, "workers/foreman/skills", "choosing", {"notes.md": b"old, too\n"})
    chosen = proposes({"decision": "stage", "stage": "fix", "task": "Make it 2."})
    amp.agent, amp.still_running = in_turn(attempts(), chosen, fixes()), 1_000_000
    github.push_main(SHOP)
    issue = github.open_issue(*RELEASE)
    with start(factory) as controller:
        # The first run is the baseline.
        controller.wait_until(lambda: amp.runs)
        next(iter(amp.runs.values())).still_running = 0
        controller.wait_until(amp.by_agents)
        controller.wait_until(lambda: f"run {list(amp.runs)[-1]}" in controller.output())
    with_skill(factory, "workers/implementer/skills", "testing", {"notes.md": b"new\n"})
    with_skill(factory, "workers/foreman/skills", "choosing", {"notes.md": b"new, too\n"})
    amp.still_running = 0
    for run in amp.runs.values():
        run.still_running = 0
    with start(factory) as controller:
        controller.wait_until(lambda: "ready-for-human" in issue.labels)

    files = [started(task, tmp_path).files for task in amp.tasks()]
    testing = {"testing/notes.md": (b"old\n", False)}
    assert files == [testing, {"choosing/notes.md": (b"old, too\n", False)}, testing]
    # No part of the draft, whose commits hold what the runs changed.
    (pull,) = github.pulls.values()
    changed = github.show("log", "--format=", "--name-only", f"{github.main}..{pull.head}")
    assert set(changed.split()) == {"tests/test_price.py", "price.py"}


@pytest.mark.parametrize("broken", ["there already", "damaged"])
def test_an_agent_does_not_start_without_the_files_of_its_skills(
    broken: str, github: FakeGitHub, amp: FakeAmp, start: Start, tmp_path: Path
) -> None:
    factory = with_skill(example("review", tmp_path), "skills", "judging", {"notes.md": b"1"})
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(factory) as controller:
        controller.wait_until(lambda: pull.reviews)
    (task,) = amp.tasks()
    there = tmp_path / "there"
    if broken == "there already":
        there.mkdir()
    else:
        packed = task.split("\n")[1]
        task = task.replace(packed, packed[: len(packed) // 2])
    (tmp_path / "claude").write_text(f"#!/bin/sh\ntouch {tmp_path}/ran\n")
    (tmp_path / "claude").chmod(0o755)
    done = subprocess.run(
        ["/bin/sh", "-c", task.replace(FILES_FOLDER, str(there))],
        env={"PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        check=False,
    )
    assert done.returncode == 1
    assert not (tmp_path / "ran").exists()


@pytest.mark.parametrize("name", ["review", "bugfix", "fix", "specify"])
def test_there_is_a_task_for_the_largest_skill_that_the_check_accepts(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    factory = with_skill(example(name, tmp_path), "skills", "long", {"notes.md": BINARY})
    file = factory / "skills/long/SKILL.md"
    text, room = file.read_text(), 56 * 1024
    file.write_text(text + "a" * room)
    assert main(["check", str(factory)]) == 1
    # The most that any worker's task takes.
    most = max(map(int, re.findall(r"automations take (\d+) bytes", capsys.readouterr().err)))
    file.write_text(text + "a" * (room - (most - room) - 1))
    assert main(["check", str(factory)]) == 0

    plan = load_plan(factory)
    criteria = "## Acceptance criteria\n\n- [ ] It costs 2.\n"
    subject = Subject("pull", "acme/shop", 1, "Too cheap", criteria, frozenset(), (), "")
    prompt = plan.triggers[0].prompt
    if name == "review":
        assert plan.review(subject, prompt, "+2\n", [], "")
    else:
        assert plan.assignment(subject, "0" * 40, prompt, [])


def test_work_goes_on_that_a_controller_without_such_files_began(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.agent, amp.still_running = in_turn(attempts(), fixes()), 1_000_000
    github.push_main(SHOP)
    issue = github.open_issue(*RELEASE)
    with start(EXAMPLES / "fix") as controller:
        controller.wait_until(lambda: "started run" in controller.output())
    file = state_dir / "state.json"
    state = json.loads(file.read_text())
    assignment = state["items"][0]["assignment"]
    for part in (assignment["foreman"], *assignment["stages"].values()):
        assert part.pop("skill_files") == ""
    file.write_text(json.dumps(state))
    amp.still_running = 0
    for run in amp.runs.values():
        run.still_running = 0
    with start(EXAMPLES / "fix") as controller:
        controller.wait_until(lambda: "ready-for-human" in issue.labels)
