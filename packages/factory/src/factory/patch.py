"""What a patch changes, read from the text that `git diff --binary` makes in a box.

An agent made the files, so a patch that is not read with certainty is refused as a whole.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

_HEADER = "diff --git "
# What begins the content of a file's section. What comes before it is about the file as a whole.
_CONTENT = ("@@ ", "GIT binary patch")
_HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
# How a header writes the mode of a submodule: another repository, of which a patch says nothing.
_SUBMODULE = re.compile(r"(?:(?:new|deleted) file mode|old mode|new mode|index \S+) 160000")
# The names that `git apply` goes by when they are there, whatever the first line says.
_FILES = {"--- ": "a/", "+++ ": "b/"}
_RENAMES = ("rename from ", "rename to ", "copy from ", "copy to ")
_NONE = "/dev/null"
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


def read_patch(patch: str) -> list[Change]:
    # In a patch, no line of a file's content stands at the beginning of a line.
    sections = re.split(rf"^(?={_HEADER})", patch, flags=re.MULTILINE)
    if sections[0]:
        raise UnreadablePatchError(f"it does not begin with {_HEADER!r}")
    return [_change(section) for section in sections[1:]]


def _change(section: str) -> Change:
    # Not splitlines(): it also splits where git does not.
    lines = section.split("\n")
    start = next((n for n, line in enumerate(lines) if line.startswith(_CONTENT)), len(lines))
    header, content = lines[:start], lines[start:]
    if any(map(_SUBMODULE.fullmatch, header)):
        raise UnreadablePatchError(f"there is a submodule in {header[0][:300]!r}")
    paths = _paths(header)
    if not _named_by_lines(header) <= paths or not _is_of_one_file(content):
        raise UnreadablePatchError(f"there are other files in {header[0][:300]!r}")
    added = [line[1:] for line in content if line.startswith("+")]
    old = [line[1:] for line in content if line.startswith((" ", "-"))]
    return Change(paths, "\n".join(added), "\n".join(old), section)


def _is_of_one_file(content: list[str]) -> bool:
    """Behind the last line of a hunk, git takes `--- ` for the beginning of another file. Only the
    numbers of lines in a hunk's first line tell where that is."""
    if content and content[0].startswith("GIT binary patch"):
        # A line of such content begins with a letter for its length.
        return all(re.match(r"[A-Za-z]|$", line) for line in content)
    old = new = 0
    for line in content:
        if old > 0 or new > 0:
            # Without a mark it is an empty line that lost its blank.
            old -= line[:1] in ("", " ", "-")
            new -= line[:1] in ("", " ", "+")
        elif hunk := _HUNK.match(line):
            old, new = (1 if number is None else int(number) for number in hunk.groups())
        elif line and not line.startswith("\\"):
            return False
    return (old, new) == (0, 0)


def _named_by_lines(header: list[str]) -> set[str]:
    return {
        _unquoted(name).removeprefix(prefix)
        for line in header
        for kind, prefix in _FILES.items()
        # Git ends a name that has a blank with a tab.
        if line.startswith(kind) and (name := line.removeprefix(kind).removesuffix("\t")) != _NONE
    }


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
    raw = name.encode(errors="surrogateescape")
    if not re.fullmatch(_QUOTED, name):
        return raw.decode(errors="replace")

    def character(escape: re.Match[bytes]) -> bytes:
        code = escape[1]
        if len(code) == 3:
            return bytes([int(code, 8) & 0xFF])
        return bytes([_ESCAPES[code]]) if code in _ESCAPES else code

    return _ESCAPED.sub(character, raw[1:-1]).decode(errors="replace")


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
