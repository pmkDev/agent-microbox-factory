"""Reads the files of a factory directory: YAML, and Markdown with YAML frontmatter.

Stricter than YAML itself. A key that is there twice, or that YAML reads as something other than
text, is an error (Open Factory Spec, section 3), and so is an alias, because what a file says has
to stand where a reviewer reads it.
"""

from pathlib import Path
from typing import Any, cast

import yaml


class DocumentError(Exception):
    """The file cannot be read as what it has to be."""


class _StrictLoader(yaml.SafeLoader):
    def compose_node(self, parent: yaml.Node | None, index: Any) -> yaml.Node:
        if self.check_event(yaml.AliasEvent):
            alias = cast("Any", self).get_event()
            raise yaml.MarkedYAMLError(
                problem="YAML aliases are not supported", problem_mark=alias.start_mark
            )
        return super().compose_node(parent, index)

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[str] = set()
        for key, _ in node.value:
            problem = None
            if key.tag != "tag:yaml.org,2002:str":
                problem = f"a key must be text, not {key.value!r}: put it in quotes"
            elif key.value in seen:
                problem = f"the key {key.value!r} is there twice"
            if problem:
                raise yaml.MarkedYAMLError(problem=problem, problem_mark=key.start_mark)
            seen.add(key.value)
        return super().construct_mapping(node, deep)


def read_text(file: Path) -> str:
    try:
        text = file.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise DocumentError("not UTF-8 text") from error
    return text.replace("\r\n", "\n").replace("\r", "\n")


def read_yaml(file: Path) -> dict[str, Any]:
    return _parse(read_text(file), first_line=1)


def read_markdown(file: Path) -> tuple[dict[str, Any], str]:
    """The frontmatter and the text below it."""
    opening, *lines = read_text(file).split("\n")
    if opening.rstrip() != "---":
        raise DocumentError("does not begin with frontmatter: the first line must be ---")
    fences = [number for number, line in enumerate(lines) if line.rstrip() == "---"]
    if not fences:
        raise DocumentError("the frontmatter has no closing ---")
    frontmatter = "\n".join(lines[: fences[0]])
    body = "\n".join(lines[fences[0] + 1 :])
    return _parse(frontmatter, first_line=2, empty={}), body


def _parse(text: str, first_line: int, empty: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        # _StrictLoader is a SafeLoader: it makes plain data only.
        document: Any = yaml.load(text, Loader=_StrictLoader)  # noqa: S506
    except yaml.MarkedYAMLError as error:
        line = f"line {error.problem_mark.line + first_line}: " if error.problem_mark else ""
        raise DocumentError(f"{line}{error.problem}") from error
    except (yaml.YAMLError, ValueError, RecursionError) as error:
        raise DocumentError(f"not valid YAML: {error}") from error
    if document is None and empty is not None:
        return empty
    if not isinstance(document, dict):
        raise DocumentError("must be a YAML mapping")
    return document  # pyright: ignore[reportUnknownVariableType]
