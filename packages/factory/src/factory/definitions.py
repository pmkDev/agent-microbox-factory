"""Which tests a patch takes out of a file, by the lines that define them.

It knows how pytest and unittest, Rust and the usual runners for JavaScript (Vitest, Jest, Mocha,
`node --test`) write a test. It reads lines and no program: what a test checks, and whether it still
runs, is for people to see (docs/controller.md).
"""

import re
from collections import Counter
from collections.abc import Callable, Iterator

from factory.patch import Change

_PYTHON = re.compile(
    r"^[ \t]*(?:async[ \t]+)?def[ \t]+(test\w*)"
    r"|^[ \t]*class[ \t]+(Test\w*|\w+(?=[ \t]*\([^)\n]*TestCase))",
    re.MULTILINE,
)
_RUST_ATTRIBUTE = re.compile(r"[ \t]*#\[.*\]\s*")
_RUST_TEST = re.compile(r"\btest|\brstest\b|\bproptest\b")
_RUST_FUNCTION = re.compile(r"[ \t]*(?:pub(?:\([^)]*\))?[ \t]+)?(?:async[ \t]+)?fn[ \t]+(\w+)")
# With .skip or .todo it is no test any more, and one of .each counts by what its line says.
_JAVASCRIPT = re.compile(
    r"^[ \t]*(?:it|test|describe|suite)(?:\.(?!skip\b|todo\b|each\b|for\b)\w+)*\(\s*"
    r"(\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)"
    r"|^[ \t]*((?:it|test|describe|suite)\.(?:each|for)\b.*)",
    re.MULTILINE,
)


def lost_tests(change: Change) -> list[str]:
    """The tests that are defined in the lines before this change and not in those after it."""
    names = _names_in(next(iter(change.paths)))
    if names is None:
        return []
    before, after = Counter[str](), Counter[str]()
    for old, new in _hunks(change.text):
        before.update(names(old))
        after.update(names(new))
    return sorted((before - after).keys())


def _names_in(path: str) -> Callable[[str], Iterator[str]] | None:
    if path.endswith((".py", ".pyi")):
        return _python
    if path.endswith(".rs"):
        return _rust
    if re.search(r"\.[cm]?[jt]sx?$", path):
        return _javascript
    return None


def _python(text: str) -> Iterator[str]:
    return (match[1] or match[2] for match in _PYTHON.finditer(text))


def _javascript(text: str) -> Iterator[str]:
    return (match[1] or match[2] for match in _JAVASCRIPT.finditer(text))


def _rust(text: str) -> Iterator[str]:
    # What stands above the first line is not in the patch, and may be the attribute of a test.
    is_test = True
    for line in text.split("\n"):
        if _RUST_ATTRIBUTE.fullmatch(line):
            is_test = is_test or _RUST_TEST.search(line) is not None
        elif function := _RUST_FUNCTION.match(line):
            if is_test:
                yield function[1]
            is_test = False
        elif line.strip() and not line.lstrip().startswith("//"):
            is_test = False


def _hunks(patch: str) -> Iterator[tuple[str, str]]:
    """Each part of a file that a patch changes, as it was and as it is, with the lines around."""
    for hunk in re.split(r"^@@ .*\n", patch, flags=re.MULTILINE)[1:]:
        lines = hunk.split("\n")
        yield (
            "\n".join(line[1:] for line in lines if line.startswith((" ", "-"))),
            "\n".join(line[1:] for line in lines if line.startswith((" ", "+"))),
        )
