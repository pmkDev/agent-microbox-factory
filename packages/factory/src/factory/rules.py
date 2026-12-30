"""How the files of a factory directory have to fit together (docs/factory-format.md)."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from factory.documents import DocumentError
from factory.foreign import ForeignSkill
from factory.problem import Problem
from factory.skills import Skill, as_text, packed, skills_of, unpacking
from factory.subset import EXTENSION

FACTORY_FILE = "factory.yaml"
# The proofs of what makes the tests pass that were proven before it.
SOLUTIONS = "fixed", "built"
# AMP refuses a longer task (its run interface, "Starting a run").
_LONGEST_TASK = 64 * 1024
# Of these, what the controller says itself, about the proof of a stage for example.
_OWN_TEXT = 8 * 1024
# For people. The only file that may be there without a meaning for the factory.
README_FILE = "README.md"


@dataclass(frozen=True)
class Text:
    """A Markdown file: its path, its frontmatter and the text below it."""

    file: str
    head: dict[str, Any]
    body: str


@dataclass(frozen=True)
class Parts:
    """The files of a directory, each right on its own."""

    factory: dict[str, Any]
    workers: Mapping[str, Text]
    automations: Mapping[str, Text]
    skills: Mapping[str, Skill]
    # Those of the skills that came from elsewhere.
    foreign: tuple[ForeignSkill, ...]
    # Every other file: its text, or why it cannot be read.
    others: Mapping[str, str | DocumentError]
    # Over all of them, once they are accepted.
    fingerprint: str = ""


def wrong_between(parts: Parts) -> Iterator[Problem]:
    yield from _workers(parts)
    yield from _blueprint(parts)
    yield from _prompts(parts)
    yield from _automations(parts)
    yield from _skills(parts)
    yield from _task_lengths(parts)


def _workers(parts: Parts) -> Iterator[Problem]:
    foremen = _foremen(parts)
    if len(foremen) != 1:
        names = f" ({', '.join(foremen)})" if foremen else ""
        reason = f"exactly one worker must be the foreman, not {len(foremen)}{names}"
        yield Problem("workers/", "", reason)
    default = parts.factory.get("workerDefaults", {}).get("model")
    for worker in parts.workers.values():
        if not (worker.head.get("model") or default):
            yield Problem(worker.file, "model", "is missing, here and in workerDefaults")
    staffed = {stage["worker"] for stage in parts.factory["blueprint"]["stages"].values()}
    for name, worker in parts.workers.items():
        if len(foremen) == 1 and name not in {*staffed, *foremen}:
            yield Problem(worker.file, "", "no stage uses this worker")


def _blueprint(parts: Parts) -> Iterator[Problem]:
    blueprint = parts.factory["blueprint"]
    stages: dict[str, dict[str, Any]] = blueprint["stages"]

    yield from _must_be_foreman(parts, FACTORY_FILE, "blueprint.worker", blueprint["worker"])
    for name, stage in stages.items():
        if stage["worker"] not in parts.workers:
            reason = f"there is no worker {stage['worker']!r}"
            yield Problem(FACTORY_FILE, f"blueprint.stages.{name}.worker", reason)

    ways = {"start": _targets(blueprint["start"]["to"])}
    ways |= {name: _targets(stage["to"]) for name, stage in stages.items()}
    lost = False
    for origin, targets in ways.items():
        place = "blueprint.start" if origin == "start" else f"blueprint.stages.{origin}"
        for part, target in targets.items():
            if target not in stages and (target != "end" or origin == "start"):
                lost = True
                yield Problem(FACTORY_FILE, f"{place}.{part}", f"there is no stage {target!r}")
    if not lost:
        proofs = {name: stage[EXTENSION]["proof"] for name, stage in stages.items()}
        yield from _order(ways, proofs)
        yield from _reviews(parts, ways, proofs)
        yield from _test_reviews(stages, ways, proofs)
        if {"reproduced", "specified"} <= set(proofs.values()):
            reason = (
                "the proofs 'reproduced' and 'specified' do not go together: a factory works on "
                "bugs or on features"
            )
            yield Problem(FACTORY_FILE, "blueprint.stages", reason)

    needing = ("reproduced", "fixed", "specified", "built")
    proven = [name for name, stage in stages.items() if stage[EXTENSION]["proof"] in needing]
    if proven and "testPaths" not in parts.factory.get(EXTENSION, {}):
        *others, last = proven
        who = f"stages {', '.join(others)} and {last} need" if others else f"stage {last} needs"
        reason = f"is missing, and the {who} it for {'their' if others else 'its'} proof"
        yield Problem(FACTORY_FILE, f"{EXTENSION}.testPaths", reason)


def _targets(to: str | list[dict[str, str]]) -> dict[str, str]:
    """Where a transition leads, by the part of the file that says so."""
    if isinstance(to, str):
        return {"to": to}
    return {f"to.{number}.stage": edge["stage"] for number, edge in enumerate(to)}


def _order(ways: Mapping[str, Mapping[str, str]], proofs: Mapping[str, str]) -> Iterator[Problem]:
    reached = _reachable(ways)
    if "end" not in reached:
        yield Problem(FACTORY_FILE, "blueprint", "end cannot be reached from start")
        return
    # What has to be proven before, for each proof that builds on another one.
    before = {
        "fixed": ("reproduced",),
        "reviewed": SOLUTIONS,
        "agreed": ("specified",),
        "built": ("agreed",),
    }
    without = {
        proof: _reachable(ways, without={name for name, one in proofs.items() if one in needed})
        for proof, needed in before.items()
    }
    for name, proof in proofs.items():
        if name not in reached:
            reason = "cannot be reached from start"
            yield Problem(FACTORY_FILE, f"blueprint.stages.{name}", reason)
        elif name in without.get(proof, ()):
            needed = " or ".join(map(repr, before[proof]))
            reason = f"{proof!r} needs a stage with the proof {needed} on every way to it"
            yield Problem(FACTORY_FILE, f"blueprint.stages.{name}.{EXTENSION}.proof", reason)


def _reviews(
    parts: Parts, ways: Mapping[str, Mapping[str, str]], proofs: Mapping[str, str]
) -> Iterator[Problem]:
    """A stage that waits for a review. No agent works on it, so what it says has to fit what the
    controller does."""
    stages = parts.factory["blueprint"]["stages"]
    for name in (name for name, proof in proofs.items() if proof == "reviewed"):
        place = f"blueprint.stages.{name}"
        yield from _must_be_foreman(parts, FACTORY_FILE, f"{place}.worker", stages[name]["worker"])
        targets = list(ways[name].values())
        reworks = [target for target in targets if proofs.get(target) in SOLUTIONS]
        if len(targets) != 2 or "end" not in targets or len(reworks) != 1:
            reason = (
                "a stage with the proof 'reviewed' must lead to end and to one stage with the "
                "proof 'fixed' or 'built', and to nothing else"
            )
            yield Problem(FACTORY_FILE, f"{place}.to", reason)
        for rework in reworks:
            if any(proofs.get(target) != "reviewed" for target in ways[rework].values()):
                reason = "what is reworked after a review needs another one"
                yield Problem(FACTORY_FILE, f"blueprint.stages.{rework}.to", reason)


def _test_reviews(
    stages: Mapping[str, Any], ways: Mapping[str, Mapping[str, str]], proofs: Mapping[str, str]
) -> Iterator[Problem]:
    """A stage whose worker judges the tests of another one. Its findings decide the way on."""
    authors = {stages[name]["worker"] for name, proof in proofs.items() if proof == "specified"}
    for name in (name for name, proof in proofs.items() if proof == "agreed"):
        place, worker = f"blueprint.stages.{name}", stages[name]["worker"]
        targets = list(ways[name].values())
        # `end` has no proof.
        if sorted(proofs.get(target, "end") for target in targets) not in (
            ["end", "specified"],
            ["built", "specified"],
        ):
            reason = (
                "a stage with the proof 'agreed' must lead to one stage with the proof "
                "'specified' and to end or one with the proof 'built', and to nothing else"
            )
            yield Problem(FACTORY_FILE, f"{place}.to", reason)
        for correction in (target for target in targets if proofs.get(target) == "specified"):
            if any(proofs.get(target) != "agreed" for target in ways[correction].values()):
                reason = "tests that are corrected after a review need another one"
                yield Problem(FACTORY_FILE, f"blueprint.stages.{correction}.to", reason)
        if worker in authors:
            reason = f"must be another worker than the one whose tests it judges, {worker!r}"
            yield Problem(FACTORY_FILE, f"{place}.worker", reason)


def _reachable(
    ways: Mapping[str, Mapping[str, str]], without: frozenset[str] | set[str] = frozenset()
) -> set[str]:
    reached, open_ends = set[str](), ["start"]
    while open_ends:
        name = open_ends.pop()
        if name not in reached and name not in without:
            reached.add(name)
            open_ends += ways.get(name, {}).values()
    return reached


def _prompts(parts: Parts) -> Iterator[Problem]:
    """The files that no known place claims: they must be the prompt of a stage."""
    used = _prompt_files(parts)
    for stage, file in used.items():
        if file not in parts.others:
            place = f"blueprint.stages.{stage}.prompt.file"
            yield Problem(FACTORY_FILE, place, f"{file!r} is not a prompt file in this directory")
    for file, text in sorted(parts.others.items()):
        if file in used.values():
            if isinstance(text, DocumentError):
                yield Problem(file, "", str(text))
            elif not text.strip():
                yield Problem(file, "", "is empty")
        elif file != README_FILE:
            yield Problem(file, "", "nothing in the factory uses this file")


def _prompt_files(parts: Parts) -> dict[str, str]:
    """The file each stage takes its prompt from, for the stages that name one."""
    return {
        name: PurePosixPath(stage["prompt"]["file"]).as_posix()
        for name, stage in parts.factory["blueprint"]["stages"].items()
        if isinstance(stage["prompt"], dict)
    }


def prompt_of(parts: Parts, stage: dict[str, Any]) -> str:
    """What this stage of an accepted directory tells its worker."""
    prompt = stage["prompt"]
    if isinstance(prompt, str):
        return prompt.strip()
    text = parts.others[PurePosixPath(prompt["file"]).as_posix()]
    if isinstance(text, DocumentError):  # `wrong_between` refuses such a directory
        raise text
    return text.strip()


def _automations(parts: Parts) -> Iterator[Problem]:
    # GitHub does not tell upper from lower case in these names.
    known = {f"{r['owner']}/{r['name']}".lower() for r in parts.factory["repositories"]}
    for automation in parts.automations.values():
        file, head = automation.file, automation.head
        if "worker" in head:
            yield from _must_be_foreman(parts, file, "worker", head["worker"])
        for number, trigger in enumerate(head["triggers"]):
            place = f"triggers.{number}.filter"
            only = trigger.get("filter", {})
            for index, name in enumerate(only.get("repos", [])):
                if name.lower() not in known:
                    reason = f"{name!r} is not a repository of factory.yaml"
                    yield Problem(file, f"{place}.repos.{index}", reason)
            if trigger["event"].endswith("_labeled") and "labels" not in only:
                reason = "is missing: without it any label would start work"
                yield Problem(file, f"{place}.labels", reason)
            if trigger["event"] == "pull_request_opened" and "labels" in only:
                reason = "is not looked at: this starts work on the factory's own drafts only"
                yield Problem(file, f"{place}.labels", reason)


def _skills(parts: Parts) -> Iterator[Problem]:
    for skill in parts.skills.values():
        if skill.head["name"] != skill.name:
            reason = f"must be the name of its directory, {skill.name!r}"
            yield Problem(skill.file, "name", reason)


def _task_lengths(parts: Parts) -> Iterator[Problem]:
    """What the controller puts into a task from these files, at its longest."""
    prompt_files = _prompt_files(parts)
    prompts: dict[str, list[str]] = {name: [""] for name in parts.workers}
    for name, stage in parts.factory["blueprint"]["stages"].items():
        prompt = parts.others.get(prompt_files[name]) if name in prompt_files else stage["prompt"]
        if isinstance(prompt, str):
            prompts.setdefault(stage["worker"], []).append(prompt)
    start = max((_size(automation.body) for automation in parts.automations.values()), default=0)
    for name, worker in parts.workers.items():
        skills = skills_of(name, parts.skills)
        files = _size(unpacking(packed(skills)))
        length = (
            _size(worker.body)
            + sum(map(_size, as_text(skills)))
            + files
            + max(map(_size, prompts[name]))
            + start
        )
        if length >= _LONGEST_TASK - _OWN_TEXT:
            packed_files = f", {files} of them the packed files of its skills" if files else ""
            reason = (
                "its prompt, its skills and the longest prompts of its stages and of the "
                f"automations take {length} bytes{packed_files}. AMP takes {_LONGEST_TASK} as a "
                f"task, and {_OWN_TEXT} of them are for the controller's own text"
            )
            yield Problem(worker.file, "", reason)


def _size(text: str) -> int:
    return len(text.encode())


def _foremen(parts: Parts) -> list[str]:
    return [name for name, w in parts.workers.items() if w.head.get("workerRole") == "foreman"]


def _must_be_foreman(parts: Parts, file: str, place: str, worker: str) -> Iterator[Problem]:
    foremen = _foremen(parts)
    if len(foremen) == 1 and worker != foremen[0]:
        yield Problem(file, place, f"must be the foreman, {foremen[0]!r}")
