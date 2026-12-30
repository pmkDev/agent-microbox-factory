"""The version file: what an approved version of a factory consists of (docs/versions.md).

A person commits it, and merging it is the approval. So it holds nothing that is not true of the
directory, and no version is made of what must not be approved.
"""

import json
import math
import os
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, NoReturn, cast

from factory.cost import Cost
from factory.directory import read_factory
from factory.documents import DocumentError, read_text, read_yaml
from factory.foreign import NO_ADDRESS, SOURCES_FILE, ForeignSkill, Source
from factory.plan import Plan, plan_of
from factory.problem import Problem, RefusedError
from factory.schema import violations
from factory.state import write_json
from factory.trial import stages_with_a_trial

# Next to the factories, so that a rule on GitHub can ask for a certain reviewer when it changes.
ALLOWED_FILE = "allowed-skill-sources.yaml"
_SUFFIX = ".version.json"
_ALLOWED_SCHEMA = "allowed-skill-sources.schema.json"
_SCHEMA = "version-file.schema.json"
_WRITE_IT = "Write it with `factory version` (docs/versions.md)"
_RESULT_SCHEMA = "trial-result.schema.json"
_LONGEST_NUMBER = 20


@dataclass(frozen=True)
class VersionFile:
    file: Path
    document: dict[str, Any]
    foreign_skills: tuple[ForeignSkill, ...]
    # The list that their sources are on.
    allowed: Path

    def lines(self) -> list[str]:
        skills = [f"foreign skill: {skill}" for skill in self.foreign_skills]
        return [
            f"name: {self.document['factory']}",
            f"fingerprint: {self.document['fingerprint']}",
            *skills,
            *([f"sources allowed by: {self.allowed}"] if skills else []),
            *(f"trial: {_in_words(trial)}" for trial in self.document["trials"]),
            _not_tried(self.document),
        ]


def write_version_file(
    root: Path, results: Sequence[Path], allowed_sources: Path | None
) -> VersionFile:
    """Writes the one of the factory in `root`, or raises `RefusedError` with every reason against
    it and leaves what is there."""
    parts = read_factory(root)
    plan = plan_of(parts)
    place = _place_of(root)
    allowed = allowed_sources or place.parent / ALLOWED_FILE
    trials, problems = _trials(plan, results)
    if allowed_sources and not allowed_sources.is_file():
        problems.append(Problem(str(allowed_sources), "", "is no file"))
    problems += _changed(parts.foreign)
    problems += _not_allowed(parts.foreign, allowed)
    problems += _shared_with_a_reviewer(plan)
    if problems:
        raise RefusedError(problems)
    document = {**_contents(plan, parts.foreign), "trials": trials}
    file = _file_of(place)
    write_json(file, document)
    return VersionFile(file, document, parts.foreign, allowed)


def _contents(plan: Plan, foreign: Sequence[ForeignSkill]) -> dict[str, Any]:
    """What the version file of this factory says, but for its trials."""
    tried = stages_with_a_trial(plan)
    return {
        "schemaVersion": 1,
        "factory": plan.name,
        "fingerprint": plan.fingerprint,
        "behaviour": plan.behaviour,
        "foreignSkills": [
            {
                "folder": skill.folder,
                "source": skill.source.source,
                "commit": skill.source.commit,
                "path": skill.source.path,
                "license": skill.source.license,
            }
            for skill in foreign
        ],
        "notTried": {
            # In one that waits for a review no agent works.
            "stages": [
                stage.name
                for stage in plan.stages
                if stage.name not in tried and stage.proof != "reviewed"
            ],
            "foreman": plan.foreman.worker,
        },
    }


def _not_tried(document: dict[str, Any]) -> str:
    stages = [f"the stage {name}" for name in document["notTried"]["stages"]]
    return f"not tried: {', '.join([*stages, "the foreman's choices"])}"


def _place_of(root: Path) -> Path:
    """Of a link to the directory: next to the link. `.` and `..` have no name of their own."""
    has_name = root.name not in ("", "..")
    return root.parent.resolve() / root.name if has_name else root.resolve()


def _file_of(place: Path) -> Path:
    return place.with_name(f"{place.name}{_SUFFIX}")


# --- Safe mode ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class ApprovedPlan:
    plan: Plan
    # The version file, and what no trial covers.
    file: Path
    not_tried: str


def approved_plan(root: Path) -> ApprovedPlan:
    """The plan of the factory in `root`, when its version file approves exactly this state of it.
    Raises `RefusedError` with all that differs and what to do."""
    parts = read_factory(root)
    plan = plan_of(parts)
    file = _file_of(_place_of(root))

    def refuse(*reasons: str) -> NoReturn:
        raise RefusedError([Problem(file.name, "", reason) for reason in reasons])

    if not os.path.lexists(file):
        refuse(
            f"is missing next to the factory, so nobody approved it. {_WRITE_IT}, or start with "
            "--free-mode, which checks nothing"
        )
    try:
        document = _read_json(file)
    except DocumentError as error:
        refuse(str(error))
    if wrong := [*violations(document, _SCHEMA)]:
        # An address there can hold a password.
        hidden = "is not as `factory version` writes it"
        raise RefusedError(
            [
                Problem(file.name, _place(at), hidden if at[:1] == ("foreignSkills",) else reason)
                for at, reason in wrong
            ]
        )
    if reasons := [
        *_differences(document, _contents(plan, parts.foreign), bool(stages_with_a_trial(plan))),
        *_untried(document, plan),
    ]:
        refuse(*reasons)
    return ApprovedPlan(plan, file, _not_tried(document))


def _differences(
    document: dict[str, Any], expected: dict[str, Any], has_trials: bool
) -> Iterator[str]:
    """`has_trials`: whether there is a kind of trial for this factory."""
    if document["fingerprint"] != expected["fingerprint"]:
        reason = (
            f"approves the fingerprint {document['fingerprint']}, and the directory has "
            f"{expected['fingerprint']}"
        )
        back = "or go back to the approved files"
        if not has_trials:
            yield f"{reason}. {_WRITE_IT}, {back}"
        elif document["behaviour"] != expected["behaviour"]:
            yield (
                f"{reason}. What the agents get is different, such as a prompt, a skill, a model "
                f"or the stages: that needs a new trial. {_WRITE_IT}, {back}"
            )
        else:
            yield (
                f"{reason}. The agents get the same, so that needs no new trial. {_WRITE_IT} and "
                f"the result of the last one, {back}"
            )
        return
    # The files are the same, so somebody edited the version file.
    if wrong := [name for name, value in expected.items() if document[name] != value]:
        yield f"says something else than the directory about: {', '.join(wrong)}. {_WRITE_IT}"


def _untried(document: dict[str, Any], plan: Plan) -> Iterator[str]:
    if document["behaviour"] != plan.behaviour:
        return  # said already, and no trial can be of this behaviour
    if stages_with_a_trial(plan) and not document["trials"]:
        yield f"names no passed trial. {_WRITE_IT}"
    sets = [trial["set"]["digest"] for trial in document["trials"]]
    if len(set(sets)) < len(sets):
        yield f"has two trials with the same set. {_WRITE_IT}"
    for trial in document["trials"]:
        for reason in why_it_does_not_count(trial, plan):
            yield f"the trial with the set {trial['set']['name']!r} {reason}"


# --- Trials -------------------------------------------------------------------------------------


def _trials(plan: Plan, files: Sequence[Path]) -> tuple[list[dict[str, Any]], list[Problem]]:
    results: list[dict[str, Any]] = []
    problems: list[Problem] = []
    if not stages_with_a_trial(plan):
        problems += [
            Problem(str(file), "", "there is no kind of trial for a factory like this")
            for file in files
        ]
        return results, problems
    if not files:
        reason = "there is no version without a passed trial. Give the result of one with --trial"
        problems.append(Problem("", "", reason))
    for file in files:
        try:
            result = _read_json(file)
        except DocumentError as error:
            problems.append(Problem(str(file), "", str(error)))
            continue
        if wrong := [*violations(result, _RESULT_SCHEMA)]:
            problems += [Problem(str(file), _place(at), reason) for at, reason in wrong]
            continue
        problems += [
            Problem(str(file), "", reason) for reason in why_it_does_not_count(result, plan)
        ]
        if any(result["set"]["digest"] == other["set"]["digest"] for other in results):
            reason = "is of the same trial set as another one. Give one result for each set"
            problems.append(Problem(str(file), "", reason))
        results.append(result)
    return results, problems


def why_it_does_not_count(result: dict[str, Any], plan: Plan) -> Iterator[str]:
    """What keeps a version of this factory from resting on this result of a trial. The parts are
    looked at and not only what the result says about itself, because anybody can edit it."""
    if result["behaviour"] != plan.behaviour:
        yield (
            "was run with another behaviour: what the agents get is different now, such as a "
            "prompt, a skill, a model or the stages. Try the factory again as it is"
        )
    if failed := [case["name"] for case in result["cases"] if not case["passed"]]:
        yield f"did not pass: {', '.join(failed)}"
    if missing := result["notTried"]:
        yield f"is not complete: {', '.join(missing)} not tried"
    names = [case["name"] for case in result["cases"]]
    if not names:
        yield "has no cases"
    if len(set(names)) < len(names):
        yield "has a case twice"
    if result["cost"] is None:
        yield "names no cost, as if no run had been started"
    if not _is_time(result["endedAt"]):
        yield "does not say when it ended"
    if result["withoutSkills"]:
        yield "was run without the skills"
    if result["model"] != "real":
        yield "was not run with a real model, as far as AMP says"
    if not (result["passed"] and result["countsForVersion"]):
        yield "says itself that it does not count for a version"


def _is_time(text: str) -> bool:
    try:
        datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _read_json(file: Path) -> dict[str, Any]:
    """Nothing that another program could read in another way."""

    def refuse(number: str) -> NoReturn:
        raise ValueError(f"{number} is no number of JSON")

    def finite(number: str) -> float:
        if not math.isfinite(value := float(number)):
            raise ValueError(f"{number[:_LONGEST_NUMBER]} is too large")
        return value

    def short(number: str) -> int:
        if len(number) > _LONGEST_NUMBER:
            raise ValueError(f"{number[:_LONGEST_NUMBER]}… is too long")
        return int(number)

    def once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        if len(found := dict(pairs)) < len(pairs):
            raise ValueError("a key is there twice")
        return found

    try:
        document: Any = json.loads(
            read_text(file),
            parse_constant=refuse,
            parse_float=finite,
            parse_int=short,
            object_pairs_hook=once,
        )
    except (ValueError, RecursionError) as error:
        raise DocumentError(f"not valid JSON: {error}") from error
    if not isinstance(document, dict):
        raise DocumentError("must be a JSON object")
    return cast("dict[str, Any]", document)


def _in_words(trial: dict[str, Any]) -> str:
    repeated = sum(case["repeated"] for case in trial["cases"])
    cost = Cost(**trial["cost"]) if trial["cost"] else "no cost"
    return ", ".join(
        [
            trial["set"]["name"],
            f"{len(trial['cases'])} cases passed",
            *([f"{repeated} repeated"] if repeated else []),
            str(cost),
            trial["endedAt"],
        ]
    )


# --- Foreign skills -----------------------------------------------------------------------------


def _changed(skills: Sequence[ForeignSkill]) -> Iterator[Problem]:
    for skill in skills:
        if skill.is_changed:
            reason = (
                f"was changed by hand and is no longer what {skill.source.source} has. Take it "
                f"again with `factory take-skills`, or make it your own: delete its entry in "
                f"{SOURCES_FILE}"
            )
            yield Problem(skill.folder, "", reason)


def _not_allowed(skills: Sequence[ForeignSkill], file: Path) -> Iterator[Problem]:
    try:
        # Without a list, no source is allowed.
        allowed = _allowed_sources(file) if os.path.lexists(file) else []
    except RefusedError as refused:
        yield from refused.problems
        return
    for skill in skills:
        if skill.source.source not in allowed:
            reason = (
                f"comes from {skill.source.source}, which is not on the list of allowed sources, "
                f"{file}"
            )
            yield Problem(skill.folder, "", reason)


def _allowed_sources(file: Path) -> list[str]:
    try:
        document = read_yaml(file)
    except DocumentError as error:
        raise RefusedError([Problem(str(file), "", str(error))]) from error
    wrong = [
        # What is there instead can hold a password.
        Problem(str(file), _place(at), NO_ADDRESS if at[:1] == ("sources",) else reason)
        for at, reason in violations(document, _ALLOWED_SCHEMA)
    ]
    if wrong:
        raise RefusedError(wrong)
    return document["sources"]


def _shared_with_a_reviewer(plan: Plan) -> Iterator[Problem]:
    """One bad text must not mislead both a reviewer and the worker whose work it reads."""
    reviewers = {stage.worker for stage in plan.stages if stage.proof == "agreed"}
    authors = {stage.worker for stage in plan.stages if stage.proof == "specified"}
    for skill, workers in plan.foreign_skills:
        for reviewer in sorted(reviewers.intersection(workers)):
            others = {
                author
                for other, those in plan.foreign_skills
                if _is_same(skill, other)
                for author in authors.intersection(those)
            }
            for author in sorted(others):
                reason = (
                    f"the reviewer {reviewer!r} has it, and so has {author!r}, whose work it "
                    "reads. One bad text could mislead both, so only one of them can have it"
                )
                yield Problem(skill.folder, "", reason)


def _is_same(one: ForeignSkill, other: ForeignSkill) -> bool:
    """Also at another commit, or the same files from another place."""
    return _origin(one.source) == _origin(other.source) or one.source.digest == other.source.digest


def _origin(source: Source) -> tuple[str, PurePosixPath]:
    """The same for each way to write it. A doubt counts as the same."""
    return source.source.lower().removesuffix(".git"), PurePosixPath(source.path)


def _place(at: tuple[str | int, ...]) -> str:
    return ".".join(map(str, at))
