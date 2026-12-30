"""The foreign skills of a factory: where each came from, and whether it is still what was fetched
(docs/skills.md)."""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

from factory.digest import digest_of_files
from factory.problem import Problem
from factory.schema import violations

# In the factory, and written by `factory take-skills`.
SOURCES_FILE = "skill-sources.yaml"
_SCHEMA = "skill-sources.schema.json"
_VERSION = 1
# Why a source is refused, whatever stands there.
NO_ADDRESS = "must be a host and a repository, without a sign-in"
_HEAD = (
    "# Where foreign skills came from. `factory take-skills` writes this file (docs/skills.md).\n"
)


@dataclass(frozen=True)
class Source:
    # The host and the repository there.
    source: str
    commit: str
    # The skill's folder in that repository.
    path: str
    license: str | None
    # Over its files as they were fetched.
    digest: str


@dataclass(frozen=True)
class ForeignSkill:
    # In the factory, such as `skills/tdd`.
    folder: str
    source: Source
    is_changed: bool

    def __str__(self) -> str:
        source = self.source
        changed = ", changed by hand since" if self.is_changed else ""
        return (
            f"{self.folder} from {source.source} at {source.commit}, {source.path}, "
            f"{source.license or 'no licence named'}{changed}"
        )


def wrong_in_sources(document: dict[str, Any]) -> Iterator[tuple[tuple[str | int, ...], str]]:
    for place, reason in violations(document, _SCHEMA):
        # What is there instead can hold a password, and this ends up in a log.
        is_address = place[-1:] == ("source",) and "is missing" not in reason
        yield place, NO_ADDRESS if is_address else reason


def sources_in(document: Mapping[str, Any]) -> dict[str, Source]:
    """By folder, from a document in which nothing is wrong."""
    return {folder: Source(**source) for folder, source in document["skills"].items()}


def as_document(sources: Mapping[str, Source]) -> dict[str, Any]:
    skills = {folder: asdict(source) for folder, source in sorted(sources.items())}
    return {"schemaVersion": _VERSION, "skills": skills}


def sources_as_text(sources: Mapping[str, Source]) -> str:
    return _HEAD + yaml.safe_dump(
        as_document(sources), sort_keys=False, allow_unicode=True, width=1000
    )


def foreign_skills(
    root: Path, files: Iterable[str], sources: Mapping[str, Source], problems: list[Problem]
) -> tuple[ForeignSkill, ...]:
    """Those of the factory in `root`, which has these files."""
    found: list[ForeignSkill] = []
    for folder, source in sources.items():
        own = [file.removeprefix(f"{folder}/") for file in files if file.startswith(f"{folder}/")]
        if own:
            digest = digest_of_files(root / folder, own, problems)
            found.append(ForeignSkill(folder, source, is_changed=digest != source.digest))
        else:
            problems.append(Problem(SOURCES_FILE, f"skills.{folder}", "there is no such skill"))
    return tuple(found)
