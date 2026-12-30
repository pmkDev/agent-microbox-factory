"""Checks one document against the Open Factory Spec's published schemas or the factory's own."""

import json
from collections.abc import Iterator
from functools import cache
from importlib.resources import files
from typing import Any, cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError, relevance
from referencing import Registry, Resource

_LONGEST_REASON = 300


def violations(instance: Any, schema: str) -> Iterator[tuple[tuple[str | int, ...], str]]:
    """The place in the document and the reason, for everything the schema does not allow.

    `schema` is a file of the pinned Open Factory Spec, such as `worker.schema.json`, or a
    definition of the factory's own, such as `x-amp.schema.json#/$defs/worker`.
    """
    validator = Draft202012Validator({"$ref": schema}, registry=_registry())
    errors: Iterator[ValidationError] = validator.iter_errors(instance)  # pyright: ignore[reportUnknownMemberType]
    for error in errors:
        yield from _explain(error)


def _explain(error: ValidationError) -> Iterator[tuple[tuple[str | int, ...], str]]:
    # An anyOf or oneOf fails as a whole; the closest of its branches says why.
    while error.context:
        error = min(error.context, key=relevance)
    place = tuple(error.absolute_path)
    if error.validator == "additionalProperties":
        schema = cast("dict[str, Any]", error.schema)
        extensible = "^x-" in schema.get("patternProperties", {})
        for key in cast("dict[str, Any]", error.instance):
            if key not in schema["properties"] and not (extensible and key.startswith("x-")):
                yield (*place, key), "unknown key"
    # A key that is `false` in a schema comes without its place, one that is {"not": {}} with it.
    elif error.schema is False or error.schema == {"not": {}}:
        yield place, "not allowed here"
    elif error.validator == "required":
        yield place, error.message.replace("is a required property", "is missing")
    else:
        yield place, error.message[:_LONGEST_REASON]


@cache
def _registry() -> Registry[Any]:
    schemas = files("factory") / "schemas"
    published = schemas / "open-factory-spec"
    documents = [
        *(file for file in published.iterdir() if file.name.endswith(".json")),
        schemas / "x-amp.schema.json",
        schemas / "allowed-skill-sources.schema.json",
        schemas / "build.schema.json",
        schemas / "findings.schema.json",
        schemas / "fix.schema.json",
        schemas / "trial.schema.json",
        schemas / "trial-bug.schema.json",
        schemas / "trial-result.schema.json",
        schemas / "record.schema.json",
        schemas / "reproduction.schema.json",
        schemas / "skill-sources.schema.json",
        schemas / "specification.schema.json",
        schemas / "step.schema.json",
        schemas / "version-file.schema.json",
    ]
    resources: list[tuple[str, Resource[Any]]] = [
        (file.name, Resource.from_contents(json.loads(file.read_text("utf-8"))))
        for file in documents
    ]
    empty: Registry[Any] = Registry()
    return empty.with_resources(resources)
