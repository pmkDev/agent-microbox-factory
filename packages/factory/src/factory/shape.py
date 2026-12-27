"""What is wrong with one document of a factory directory on its own.

Three questions for each: does it use a part the factory does not support, does it follow the
published schema, and does x-amp follow the factory's own?
"""

from collections.abc import Iterator
from typing import Any, cast

from factory.schema import violations
from factory.subset import (
    EXTENSION,
    Place,
    unsupported_in_automation,
    unsupported_in_factory,
    unsupported_in_worker,
)

_OWN = "x-amp.schema.json#/$defs"


def wrong_in_factory(factory: dict[str, Any]) -> Iterator[tuple[Place, str]]:
    yield from unsupported_in_factory(factory)
    yield from violations(factory, "factory.schema.json")
    if EXTENSION in factory:
        yield from _extension(factory, "factory")
    if "blueprint" not in factory:
        yield ("blueprint",), "is missing"
    for name, stage in _mapping(_mapping(factory.get("blueprint")).get("stages")).items():
        for place, reason in _extension(_mapping(stage), "stage"):
            yield ("blueprint", "stages", name, *place), reason


def wrong_in_worker(worker: dict[str, Any]) -> Iterator[tuple[Place, str]]:
    yield from unsupported_in_worker(worker)
    yield from violations(worker, "worker.schema.json")
    yield from _extension(worker, "worker")


def wrong_in_automation(automation: dict[str, Any]) -> Iterator[tuple[Place, str]]:
    yield from unsupported_in_automation(automation)
    yield from violations(automation, "automation.schema.json")
    triggers = automation.get("triggers")
    for number, trigger in enumerate(
        cast("list[Any]", triggers) if isinstance(triggers, list) else []
    ):
        if "filter" in _mapping(trigger):
            for place, reason in violations(trigger["filter"], f"{_OWN}/filter"):
                yield ("triggers", number, "filter", *place), reason


def wrong_in_skill(skill: dict[str, Any]) -> Iterator[tuple[Place, str]]:
    yield from violations(skill, f"{_OWN}/skill")


def _extension(document: dict[str, Any], definition: str) -> Iterator[tuple[Place, str]]:
    if EXTENSION not in document:
        yield (EXTENSION,), "is missing"
        return
    for place, reason in violations(document[EXTENSION], f"{_OWN}/{definition}"):
        yield (EXTENSION, *place), reason


def _mapping(part: Any) -> dict[str, Any]:
    return cast("dict[str, Any]", part) if isinstance(part, dict) else {}
