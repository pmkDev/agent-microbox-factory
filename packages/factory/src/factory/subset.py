"""Which parts of the Open Factory Spec 0.2.0 the factory does not support, and why.

A document that uses one is refused with the name of the part: nothing a factory's files say is
ignored silently (docs/adr/0001-format-open-factory-spec-subset.md).
"""

from collections.abc import Iterator, Mapping
from typing import Any, cast

Place = tuple[str | int, ...]

_SHARED = "a factory is one directory, without shared components"
_RUNNER = "AMP and the target repository's .amp.toml decide where a run works"
_MCP = "a box reaches the model and nothing else"
_SECRETS = "no box gets a credential"
_HOOKS = "AMP has no hooks"
_HARNESS = "AMP's agent definition decides it, name it in x-amp.agent"
_NETWORK = "AMP decides what a box reaches"
_REPOSITORIES = "a run works on the repository of its work item"
_SCORERS = "planned for later"
_OVERRIDE = "an automation starts the blueprint with the workers as they are"

DIRECTORIES: Mapping[str, str] = {
    "runners": _RUNNER,
    "scorers": _SCORERS,
    "benchmarks": _SCORERS,
    "webhooks": "the controller asks GitHub and has no inbound connection",
    "imports": _SHARED,
    "routers": _SHARED,
}

_FACTORY = {
    "extends": _SHARED,
    "agentDefaults": "it is deprecated, use workerDefaults",
    "scorerDefaults": _SCORERS,
    "secrets": _SECRETS,
    "mcpServers": _MCP,
    "hooks": _HOOKS,
    "networkPolicy": _NETWORK,
    "cloudProviders": _SECRETS,
    "integrations": "GitHub is the only service the factory talks to",
}
_WORKER_DEFAULTS = {
    "harness": _HARNESS,
    "runner": _RUNNER,
    "secrets": _SECRETS,
    "mcpServers": _MCP,
    "hooks": _HOOKS,
}
_WORKER = {
    **_WORKER_DEFAULTS,
    "extends": _SHARED,
    "networkPolicy": _NETWORK,
    "requiredRepos": _REPOSITORIES,
    "spawnableBy": "the blueprint decides which worker runs when",
}
_AUTOMATION = {
    "extends": _SHARED,
    "stage": "work starts at the blueprint's start, so that no stage goes without its proof",
    "model": _OVERRIDE,
    "harness": _OVERRIDE,
    "runner": _RUNNER,
    "secrets": _SECRETS,
    "mcpServers": _MCP,
    "requiredRepos": _REPOSITORIES,
}
_BLUEPRINT = {"extends": _SHARED}
_STAGE = {
    "extends": _SHARED,
    "gates": "a person is asked on the issue, not in a stage",
    "start": "a stage holds no stages of its own",
    "stages": "a stage holds no stages of its own",
}
_EVENTS = ("issue_labeled", "pull_request_labeled", "pull_request_opened")

EXTENSION = "x-amp"


def unsupported_in_factory(factory: dict[str, Any]) -> Iterator[tuple[Place, str]]:
    """The unsupported parts of a factory.yaml, each with its place and the reason."""
    yield from _named(factory, _FACTORY, ())
    yield from _named(factory.get("workerDefaults"), _WORKER_DEFAULTS, ("workerDefaults",))
    for number, forge in _items(factory.get("codeForges")):
        yield from _only_github(forge, ("codeForges", number))
    for number, repository in _items(factory.get("repositories")):
        place = ("repositories", number)
        yield from _named(repository, {"deferred": _REPOSITORIES}, place)
        if "codeForge" in _mapping(repository):
            yield from _only_github(repository["codeForge"], (*place, "codeForge"))
    blueprint = _mapping(factory.get("blueprint"))
    yield from _named(blueprint, _BLUEPRINT, ("blueprint",))
    for name, stage in _mapping(blueprint.get("stages")).items():
        yield from _named(stage, _STAGE, ("blueprint", "stages", name))
    yield from _extensions(factory, ())


def unsupported_in_worker(worker: dict[str, Any]) -> Iterator[tuple[Place, str]]:
    """The unsupported parts of a worker.md's frontmatter."""
    yield from _named(worker, _WORKER, ())
    yield from _extensions(worker, ())


def unsupported_in_automation(automation: dict[str, Any]) -> Iterator[tuple[Place, str]]:
    """The unsupported parts of an automation.md's frontmatter."""
    yield from _named(automation, _AUTOMATION, ())
    for number, trigger in _items(automation.get("triggers")):
        place = ("triggers", number)
        provider, event = _mapping(trigger).get("provider"), _mapping(trigger).get("event")
        if provider != "github":
            yield from _only_github(provider, (*place, "provider"))
        elif event not in _EVENTS:
            known = f"{', '.join(_EVENTS[:-1])} and {_EVENTS[-1]}"
            yield (*place, "event"), f"not supported: {event!r}, only {known} are"
    if EXTENSION in automation:
        yield (EXTENSION,), _MISPLACED
    yield from _extensions(automation, ())


_MISPLACED = f"not supported: {EXTENSION} belongs to a factory, a stage or a worker"


def _extensions(part: Any, place: Place) -> Iterator[tuple[Place, str]]:
    """Every extension key but x-amp at the top of a document or at a stage."""
    for number, item in _items(part):
        yield from _extensions(item, (*place, number))
    names_stages = place == ("blueprint", "stages")
    at_a_stage = place[:-1] == ("blueprint", "stages")
    for key, value in _mapping(part).items():
        if names_stages or not key.startswith("x-"):
            yield from _extensions(value, (*place, key))
        elif key != EXTENSION:
            yield (*place, key), f"not supported: the only extension is {EXTENSION}"
        elif place and not at_a_stage:
            yield (*place, key), _MISPLACED


def _named(part: Any, reasons: Mapping[str, str], place: Place) -> Iterator[tuple[Place, str]]:
    for key in _mapping(part):
        if key in reasons:
            yield (*place, key), f"not supported: {reasons[key]}"


def _only_github(host: Any, place: Place) -> Iterator[tuple[Place, str]]:
    if host != "github":
        yield place, f"not supported: {host!r}, only github is"


def _mapping(part: Any) -> dict[str, Any]:
    return cast("dict[str, Any]", part) if isinstance(part, dict) else {}


def _items(part: Any) -> Iterator[tuple[int, Any]]:
    if isinstance(part, list):
        yield from enumerate(cast("list[Any]", part))
