"""Reads the files of a factory directory: YAML, and Markdown with YAML frontmatter.

Stricter than YAML itself. A key that is there twice, or that YAML reads as something other than
text, is an error (Open Factory Spec, section 3). So is an alias, because what a file says has to
stand where a reviewer reads it, and a tag, because it changes what a value means. So is a number
that is not finite, because a limit of that size would never be reached.
"""

import math
from pathlib import Path
from typing import Any, cast

import yaml

_LARGEST_FILE = 1024 * 1024
_DEEPEST_NESTING = 50
_LONGEST_NUMBER = 20


class DocumentError(Exception):
    """The file cannot be read as what it has to be."""


class _StrictLoader(yaml.SafeLoader):
    _depth = 0

    def compose_node(self, parent: yaml.Node | None, index: Any) -> yaml.Node:
        if self.check_event(yaml.AliasEvent):
            alias = cast("Any", self).get_event()
            raise yaml.MarkedYAMLError(
                problem="YAML aliases are not supported", problem_mark=alias.start_mark
            )
        event = cast("Any", self).peek_event()
        if getattr(event, "tag", None) is not None:
            raise yaml.MarkedYAMLError(
                problem="YAML tags are not supported", problem_mark=event.start_mark
            )
        if self._depth == _DEEPEST_NESTING:
            raise yaml.MarkedYAMLError(problem="nested too deeply")
        self._depth += 1
        try:
            return super().compose_node(parent, index)
        finally:
            self._depth -= 1

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[str] = set()
        for key, _ in node.value:
            problem = None
            if not isinstance(key, yaml.ScalarNode):
                problem = "a key must be text"
            elif key.tag != "tag:yaml.org,2002:str":
                problem = f"a key must be text, not {key.value!r}: put it in quotes"
            elif self.construct_scalar(key) in seen:
                problem = f"the key {key.value!r} is there twice"
            if problem:
                raise yaml.MarkedYAMLError(problem=problem, problem_mark=key.start_mark)
            seen.add(self.construct_scalar(key))
        return super().construct_mapping(node, deep)

    def construct_scalar(self, node: yaml.ScalarNode | yaml.MappingNode) -> str:
        """Refuses what Python could read but not write again: half characters, endless numbers."""
        text = super().construct_scalar(node)
        problem = None
        try:
            # YAML's \u takes one half of a character at a time, as JSON's does.
            text = text.encode("utf-16", "surrogatepass").decode("utf-16")
        except UnicodeDecodeError:
            problem = "holds half of a character"
        if node.tag == "tag:yaml.org,2002:int" and len(text) > _LONGEST_NUMBER:
            problem = "the number is too long"
        if problem:
            raise yaml.MarkedYAMLError(problem=problem, problem_mark=node.start_mark)
        return text

    def construct_yaml_float(self, node: yaml.ScalarNode) -> float:
        number = super().construct_yaml_float(node)
        if not math.isfinite(number):
            raise yaml.MarkedYAMLError(
                problem="the number is not a finite one", problem_mark=node.start_mark
            )
        return number


_StrictLoader.add_constructor("tag:yaml.org,2002:float", _StrictLoader.construct_yaml_float)


def read_bytes(file: Path) -> bytes:
    try:
        if file.stat().st_size > _LARGEST_FILE:
            raise DocumentError(f"is larger than {_LARGEST_FILE} bytes")
        return file.read_bytes()
    except OSError as error:
        raise DocumentError(f"cannot be read: {error.strerror}") from error


def read_text(file: Path) -> str:
    try:
        text = read_bytes(file).decode("utf-8")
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
    except (yaml.YAMLError, ValueError, ArithmeticError) as error:
        raise DocumentError(f"not valid YAML: {error}") from error
    if document is None and empty is not None:
        return empty
    if not isinstance(document, dict):
        raise DocumentError("must be a YAML mapping")
    return document  # pyright: ignore[reportUnknownVariableType]
