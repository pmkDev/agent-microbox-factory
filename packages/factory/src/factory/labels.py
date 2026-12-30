"""The labels that a factory uses in its target repositories."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from factory.directory import read_factory
from factory.github import GitHub

_COLOR = "1D76DB"
# The states of an issue (docs/spec/review-and-bugfix-factory.md, "GitHub").
RELEASED = "ready-for-factory"
IN_PROGRESS = "in-progress"
NEEDS_INFO = "needs-info"
READY_FOR_HUMAN = "ready-for-human"
# What an issue is about, by which a factory for issues knows its own.
BUG = "bug"
FEATURE = "enhancement"
STATES = frozenset({RELEASED, IN_PROGRESS, NEEDS_INFO, READY_FOR_HUMAN})
_DESCRIPTIONS = {
    IN_PROGRESS: "A factory works on it",
    NEEDS_INFO: "A question has to be answered before work can go on",
    READY_FOR_HUMAN: "A person has to take over",
}


def create_missing_labels(directory: Path, github: GitHub, say: Callable[[str], None]) -> None:
    """Raises `RefusedError` for a directory that `factory check` refuses."""
    parts = read_factory(directory)
    everywhere = [f"{r['owner']}/{r['name']}" for r in parts.factory["repositories"]]
    triggers = [
        trigger
        for automation in parts.automations.values()
        if automation.head.get("enabled", True)
        for trigger in automation.head["triggers"]
    ]
    for repository in everywhere:
        wanted = dict[str, str]()
        for trigger in triggers:
            only = trigger.get("filter", {})
            if repository.lower() in (name.lower() for name in only.get("repos", everywhere)):
                wanted |= dict(_of_trigger(trigger["event"], only))
        existing = github.labels(repository)
        for name, description in sorted(wanted.items()):
            if name.lower() in existing:
                say(f"{repository}: {name} is there")
            else:
                github.create_label(repository, name, _COLOR, description)
                say(f"{repository}: {name} created")


def _of_trigger(event: str, only: dict[str, Any]) -> Iterator[tuple[str, str]]:
    if event == "issue_labeled":
        yield from _DESCRIPTIONS.items()
    for name in only.get("labels", {}).get("all", []):
        yield name, "Releases work to a factory, when set with write access"
