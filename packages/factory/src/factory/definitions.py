"""Which tests a patch takes out of a file, by the lines that define them.

It knows how pytest and unittest, Rust and the usual runners for JavaScript (Vitest, Jest, Mocha,
`node --test`) write a test. It reads lines and no program: what a test checks, and whether it still
runs, is for people to see (docs/controller.md).
"""

import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from factory.patch import Change

_PYTHON = re.compile(
    r"^[ \t]*(?:async[ \t]+)?def[ \t]+(test\w*)"
    r"|^[ \t]*class[ \t]+(Test\w*|\w+(?=[ \t]*\([^)\n]*TestCase))",
    re.MULTILINE,
)
_RUST_ATTRIBUTE = re.compile(r"[ \t]*#\[.*\][ \t]*(?://.*)?")
_RUST_TEST = re.compile(r"\btest|test\b")
_RUST_FUNCTION = re.compile(r"[ \t]*(?:pub(?:\([^)]*\))?[ \t]+)?(?:async[ \t]+)?fn[ \t]+(\w+)")
_STRING = r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`"
# With .skip or .todo it is no test any more.
_JAVASCRIPT = re.compile(
    r"^[ \t]*(?:it|test|describe|suite)(?:\.(?!skip\b|todo\b|each\b|for\b)\w+)*"
    rf"\(\s*({_STRING})",
    re.MULTILINE,
)
# One with a table of cases. The table may take several lines, and the name comes after it.
_TABLE = re.compile(
    r"^[ \t]*(?:it|test|describe|suite)(?:\.(?!skip\b|todo\b)\w+)*\.(?:each|for)\b", re.MULTILINE
)
_NAME_AFTER_TABLE = re.compile(
    r"^[ \t]*(?:(?:it|test|describe|suite)\.(?:\w+\.)*(?:each|for)\b(?!\.).*?[)`]"
    rf"|[\[\])}}][^\"'`\n]*\)|\)|`)\(\s*({_STRING})",
    re.MULTILINE,
)


@dataclass(frozen=True)
class _Names:
    """Of the tests that some lines define."""

    certain: Counter[str]
    # These may be tests: what says so would stand above the lines that the patch shows.
    possible: Counter[str] = field(default_factory=Counter[str])


def lost_tests(change: Change) -> list[str]:
    """The tests that are defined in the lines before this change and not in those after it."""
    names_in = _reader_for(next(iter(change.paths)))
    if names_in is None:
        return []
    certain, possible = Counter[str](), Counter[str]()
    for old, new, is_top in _hunks(change.text):
        before, after = names_in(old, is_top), names_in(new, is_top)
        certain.update(before.certain)
        certain.subtract(after.certain)
        possible.update(before.possible)
        possible.subtract(after.possible)
    lost = {name for name, more in certain.items() if more > 0}
    # Where one was only possible, a test that is new under its name makes up for it.
    lost |= {name for name, more in possible.items() if more + min(certain[name], 0) > 0}
    return sorted(lost)


def _reader_for(path: str) -> Callable[[str, bool], _Names] | None:
    if path.endswith((".py", ".pyi")):
        return _python
    if path.endswith(".rs"):
        return _rust
    if re.search(r"\.[cm]?[jt]sx?$", path):
        return _javascript
    return None


def _python(text: str, _is_top: bool) -> _Names:
    return _Names(Counter(match[1] or match[2] for match in _PYTHON.finditer(text)))


def _javascript(text: str, _is_top: bool) -> _Names:
    names = [match[1] for one in (_JAVASCRIPT, _NAME_AFTER_TABLE) for match in one.finditer(text)]
    # The name can stand far below the line that makes it a test, so that line counts as well.
    return _Names(Counter([*names, *("a test with .each or .for" for _ in _TABLE.finditer(text))]))


def _rust(text: str, is_top: bool) -> _Names:
    names = _Names(Counter())
    is_test, is_known = False, is_top
    for line in text.split("\n"):
        if _RUST_ATTRIBUTE.fullmatch(line):
            is_test = is_test or _RUST_TEST.search(line) is not None
        elif function := _RUST_FUNCTION.match(line):
            if is_test:
                names.certain[function[1]] += 1
            elif not is_known:
                names.possible[function[1]] += 1
            is_test, is_known = False, True
        elif line.strip() and not line.lstrip().startswith("//"):
            is_test, is_known = False, True
    if is_test:
        names.certain["a test whose name stands below what the patch shows"] += 1
    return names


def _hunks(patch: str) -> Iterator[tuple[str, str, bool]]:
    """Each part of a file that a patch changes, as it was and as it is, with the lines around, and
    whether it begins with the first line of the file."""
    _, *parts = re.split(r"^@@ (.*)\n", patch, flags=re.MULTILINE)
    for place, hunk in zip(parts[::2], parts[1::2], strict=True):
        lines = hunk.split("\n")
        yield (
            "\n".join(line[1:] for line in lines if line.startswith((" ", "-"))),
            "\n".join(line[1:] for line in lines if line.startswith((" ", "+"))),
            re.match(r"-[01][, ]", place) is not None,
        )
