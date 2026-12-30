"""The acceptance criteria of a ticket, read by the controller from the text that was released
(docs/adr/0007-proof-of-a-feature.md).

Only what GitHub shows of the text counts: whoever set the label has seen nothing else.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

_HEADING = re.compile(r" {0,3}#{1,6}(?:[ \t]+(?P<title>.*?))?(?:[ \t]+#+)?[ \t]*")
_TITLE = "acceptance criteria"
_ITEM = re.compile(r"\s*(?:[-*+]|\d+[.)])\s+(?P<box>\[[ xX]\]\s+)?(?P<text>\S.*)")
_FENCE = re.compile(r"\s*(?P<fence>`{3,}(?!.*`)|~{3,}).*")
_BY_HAND = "(by hand)"


@dataclass(frozen=True)
class Criterion:
    # Counted from 1, in the order of the text.
    number: int
    text: str
    # No test can prove it: a person checks it.
    by_hand: bool


@dataclass(frozen=True)
class CriterionState:
    """Where a criterion stands, by what the checks reported about its tests."""

    criterion: Criterion
    # `open`: nothing is proven yet. `failing`: at least one test fails without the feature.
    # `holding`: its tests do not fail without it. `byHand`.
    state: str
    # The names, and whether each fails without the feature.
    tests: tuple[tuple[str, bool], ...] = ()


def before_any_run(criteria: list[Criterion]) -> list[CriterionState]:
    return [CriterionState(one, "byHand" if one.by_hand else "open") for one in criteria]


def criteria_in(text: str) -> list[Criterion]:
    """The items with a checkbox under the heading "Acceptance criteria", up to the next heading.
    Whether a box is ticked says nothing: anybody who writes the text can do that."""
    found = list[str]()
    is_under, is_open, after_blank = False, False, False
    for line in _shown_lines(text):
        if heading := _HEADING.fullmatch(line):
            title = (heading["title"] or "").strip("*_ \t").rstrip(":").strip("*_ \t")
            is_under, is_open = title.casefold() == _TITLE, False
        elif not is_under or not line.strip():
            after_blank = True
            continue
        elif (item := _ITEM.fullmatch(line)) and item["box"]:
            found.append(item["text"].strip())
            is_open = True
        elif is_open and (line[0].isspace() or not (item or after_blank)):
            found[-1] += f" {line.strip()}"
        else:
            is_open = False
        after_blank = False
    return [
        Criterion(number, one, by_hand=one.rstrip(" .").casefold().endswith(_BY_HAND))
        for number, one in enumerate(found, 1)
    ]


def numbered(criteria: list[Criterion]) -> str:
    return "\n".join(f"{one.number}. {one.text}" for one in criteria)


def _shown_lines(text: str) -> Iterator[str]:
    """Without comments and without blocks of code. Those leave an empty line."""
    fence, in_comment = "", False
    for line in text.replace("\r\n", "\n").split("\n"):
        if fence:
            end = line.strip()
            if len(end) >= len(fence) and not end.strip(fence[0]):
                fence = ""
            yield ""
            continue
        if in_comment:
            _, ends, line = line.partition("-->")
            if not ends:
                yield ""
                continue
            in_comment = False
        elif begins := _FENCE.fullmatch(line):
            fence = begins["fence"]
            yield ""
            continue
        line = re.sub(r"<!--.*?-->", "", line)
        line, begins_comment, _ = line.partition("<!--")
        in_comment = bool(begins_comment)
        yield line.rstrip()
