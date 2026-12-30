"""What a patch changes, read from the text that `git diff --binary` makes in a box.

An agent made the files, so a patch that is not read with certainty is refused as a whole. What is
read here has to be written by the controller's own git (`handover.rewritten`): an agent that gets
hold of its box can write one by hand that git applies in another way than it reads.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

_HEADER = "diff --git "
# What begins the content of a file's section. What comes before it is about the file as a whole.
_CONTENT = ("@@ ", "GIT binary patch")
# The lines about a file whose lines change, or that is a new and plain one.
_ABOUT_LINES = re.compile(r"new file mode 100(?:644|755)|index .*|--- .*|\+\+\+ .*|@@ .*")
_RENAMES = ("rename from ", "rename to ", "copy from ", "copy to ")
_QUOTED = r'"(?:[^"\\]|\\.)*"'
_ESCAPED = re.compile(rb"\\([0-7]{3}|.)")
_ESCAPES = {b"a": 7, b"b": 8, b"t": 9, b"n": 10, b"v": 11, b"f": 12, b"r": 13}


class UnreadablePatchError(Exception):
    """It is not certain which files this patch touches."""


@dataclass(frozen=True)
class Change:
    """What a patch does to one file."""

    # From the repository's root. Two when the file is renamed or copied.
    paths: frozenset[str]
    # The lines it adds.
    added: str
    # The lines it takes away, and those around a change.
    old: str
    # The part of the patch.
    text: str
    # Whether all that it does is to add lines, to a file that is there or in a new one.
    only_adds: bool
    # Whether it is about the lines of a file that keeps its name and its kind, or of a new one.
    is_about_lines: bool


def read_patch(patch: str) -> list[Change]:
    # In a patch, no line of a file's content stands at the beginning of a line.
    sections = re.split(rf"^(?={_HEADER})", patch, flags=re.MULTILINE)
    if sections[0]:
        raise UnreadablePatchError(f"it does not begin with {_HEADER!r}")
    return [_change(section) for section in sections[1:]]


def _change(section: str) -> Change:
    header, added, old = list[str](), list[str](), list[str]()
    in_content, removes = False, False
    # Not splitlines(): it also splits where git does not.
    for line in section.split("\n"):
        if not in_content:
            in_content = line.startswith(_CONTENT)
            header.append(line)
        elif line.startswith("+"):
            added.append(line[1:])
        elif line.startswith((" ", "-")):
            old.append(line[1:])
            removes = removes or line.startswith("-")
    # Anything that this does not know, such as another mode, does more than add lines.
    lines = all(map(_ABOUT_LINES.fullmatch, filter(None, header[1:])))
    kinds = lines and not removes, lines
    return Change(_paths(header), "\n".join(added), "\n".join(old), section, *kinds)


def _paths(header: list[str]) -> frozenset[str]:
    named = frozenset(
        _unquoted(line.removeprefix(kind))
        for line in header
        for kind in _RENAMES
        if line.startswith(kind)
    )
    if named:
        return named
    # Without a rename both names are the same, so that a blank in them is no riddle.
    names = header[0].removeprefix(_HEADER)
    if quoted := re.fullmatch(rf"({_QUOTED}) ({_QUOTED})", names):
        old, new = (_unquoted(name) for name in quoted.groups())
    else:
        half = len(names) // 2
        old, new = names[:half], names[half + 1 :]
    if not old.startswith("a/") or not new.startswith("b/") or old[2:] != new[2:] or not old[2:]:
        raise UnreadablePatchError(f"cannot tell the file in {header[0][:300]!r}")
    return frozenset({old[2:]})


def _unquoted(name: str) -> str:
    """Git writes a name with special characters as a string in C."""
    if not re.fullmatch(_QUOTED, name):
        return name

    def character(escape: re.Match[bytes]) -> bytes:
        code = escape[1]
        if len(code) == 3:
            return bytes([int(code, 8) & 0xFF])
        return bytes([_ESCAPES[code]]) if code in _ESCAPES else code

    return _ESCAPED.sub(character, name[1:-1].encode()).decode(errors="replace")


def matching(paths: Iterable[str], patterns: Iterable[str]) -> list[str]:
    """Those of these paths that one of the patterns stands for (docs/factory-format.md)."""
    expressions = [_expression(pattern) for pattern in patterns]
    return sorted(path for path in paths if any(e.fullmatch(path) for e in expressions))


def _expression(pattern: str) -> re.Pattern[str]:
    *directories, last = pattern.split("/")
    parts = ["(?:[^/]+/)*" if name == "**" else f"{_name(name)}/" for name in directories]
    # At the end, ** is everything in the directory.
    parts.append(".+" if last == "**" else _name(last))
    return re.compile("".join(parts), re.DOTALL)


def _name(pattern: str) -> str:
    return "[^/]*".join(map(re.escape, pattern.split("*")))
