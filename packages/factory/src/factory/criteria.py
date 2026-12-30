"""The acceptance criteria of a ticket, read by the controller from the text that was released
(docs/adr/0007-proof-of-a-feature.md).

Whoever set the label saw what GitHub makes of the text. So a parser of Markdown reads it, and not
a pattern: a criterion that is shown and not read would be lost, and one that is read and not shown
would be released unseen.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from markdown_it import MarkdownIt
from markdown_it.token import Token

_TITLE = "acceptance criteria"
_BOX = re.compile(r"\[[ xX]\][ \t\n]+(?=\S)")
_BY_HAND = "(by hand)"
# GitHub shows a heading that is written in HTML, too.
_HTML_HEADING = re.compile(r"<h[1-6][\s>]", re.IGNORECASE)
_HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
# HTML that hides nothing after it, whoever reads it. A browser does not read the rest as Markdown
# does, so whatever is not here counts as something that may hide a part of the text.
_PLAIN_TAGS = (
    "a|b|blockquote|br|code|dd|del|details|div|dl|dt|em|h[1-6]|hr|i|img|ins|kbd|li|ol|p|pre|s|samp"
    "|span|strong|sub|summary|sup|table|tbody|td|tfoot|th|thead|tr|ul|var"
)
_PLAIN_ATTRIBUTES = "align|alt|colspan|height|href|id|open|rowspan|src|title|valign|width"
_PLAIN_HTML = re.compile(
    r"<!--(?!-?>)(?:(?!--!?>|<!--).)*+-->"
    rf"|</(?:{_PLAIN_TAGS})\s*+>"
    rf"|<(?:{_PLAIN_TAGS})"
    rf"(?:\s++(?:{_PLAIN_ATTRIBUTES})(?:=(?:\"[^\"<>]*+\"|'[^'<>]*+'|[\w.%\#-]++))?)*+\s*+/?>",
    re.DOTALL | re.IGNORECASE,
)
_TAG_BEGINS = re.compile(r"<[a-z/!?]", re.IGNORECASE)
_LINE_BEGINS_WITH_TAG = re.compile(r"\n[ \t]*+<[a-z/!?]", re.IGNORECASE)
_ADDRESS_AT_CODE = re.compile(r"(?:://|www\.)[^\s\0]*+\0", re.IGNORECASE)
# The backslash belongs to the address for GitHub, so what follows is a tag.
_ADDRESS_AT_ESCAPE = re.compile(r"(?:://|www\.)[^\s<]*+(?<=\\)<", re.IGNORECASE)
# For GitHub what comes after the blank line can still be in the item.
_EMPTY_ITEM = re.compile(
    r"^[ \t>]*+(?:(?:[-*+]|\d{1,9}[.)])[ \t]++[ \t>]*+)*(?:[-*+]|\d{1,9}[.)])[ \t]*\n[ \t>]*$",
    re.MULTILINE,
)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
# At the beginning of a line, whatever it is in.
_WRITTEN_BOX = re.compile(r"[ \t>]*+(?:(?:[-*+]|\d{1,9}[.)])[ \t]++)++\[[ xX]\](?![^ \t])")
_PLAIN_LINK = re.compile(r"\]\([^\s()<>\"'\\]+\)")
# What is nested deeper than this is left out by the parser.
_DEEPEST = 100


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
    # `holding`: its tests do not fail without it. `byHand`. With the feature, once every check
    # passes: `proven`, when it was failing, and `heldBefore`, when it was holding.
    state: str
    # The names, and whether each fails without the feature.
    tests: tuple[tuple[str, bool], ...] = ()


def with_feature(states: Iterable[CriterionState]) -> tuple[CriterionState, ...]:
    """Where these criteria stand once the feature is built and every check passes."""
    after = {"failing": "proven", "holding": "heldBefore"}
    return tuple(replace(one, state=after.get(one.state, one.state)) for one in states)


def before_any_run(criteria: list[Criterion]) -> list[CriterionState]:
    return [CriterionState(one, "byHand" if one.by_hand else "open") for one in criteria]


@dataclass
class _Item:
    """An item of a list. Its paragraphs, in the order of the text."""

    has_box: bool = False
    parts: list[str] = field(default_factory=list[str])


def criteria_in(text: str) -> list[Criterion]:
    """The items with a checkbox under the heading "Acceptance criteria", up to the next heading.
    Whether a box is ticked says nothing: anybody who writes the text can do that. None, when
    GitHub may hide a part of the text, or read the list in another way than it is read here."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")  # as Markdown ends a line
    parser = MarkdownIt("commonmark", {"maxNesting": _DEEPEST}).disable("text_join")
    seen = dict[str, Any]()
    tokens = parser.parse(text, seen)
    # A link with the name x makes another thing of a box that is ticked.
    if _may_hide(text, tokens) or "X" in seen.get("references", {}):
        return []
    found, open_items, is_under = list[_Item](), list[_Item](), False
    lines, section, boxes, begins = _without_code(text, tokens), dict[int, str](), set[int](), 0

    def ends(line: int) -> None:
        if is_under:
            section.update((n, lines[n]) for n in range(begins, min(line, len(lines))))

    for number, token in enumerate(tokens):
        begin, end = token.map or (0, 0)
        match token.type:
            case "heading_open" if not open_items:
                ends(end)  # with this heading, which may be none for GitHub
                is_under, begins = _is_title(tokens[number + 1]), begin
            case "html_block" if _HTML_HEADING.search(_HTML_COMMENT.sub("", token.content)):
                ends(end)
                is_under = False
            case "list_item_open":
                open_items.append(_Item())
            case "list_item_close":
                open_items.pop()
            case "inline" if is_under and open_items:
                shown, item = _shown(token), open_items[-1]
                if not item.parts and (box := _BOX.match(shown)):
                    item.has_box, shown = True, shown[box.end() :]
                    found.append(item)
                    boxes.add(begin)
                item.parts.append(shown)
                if not item.has_box:
                    _add_to_criterion(open_items, shown)
            case _:
                pass
    ends(len(lines))
    if not _is_plain(section, boxes):
        return []
    return [
        Criterion(number, " ".join(" ".join(item.parts).split()), by_hand=_is_by_hand(item))
        for number, item in enumerate(found, 1)
    ]


def _without_code(text: str, tokens: Sequence[Token]) -> list[str]:
    """The lines of the text, with nothing in those of a block of code between fences."""
    lines = text.split("\n")
    for token in tokens:
        if token.type == "fence" and token.map:
            begin, end = token.map
            lines[begin:end] = [""] * (end - begin)
    return lines


def _is_plain(section: Mapping[int, str], boxes: set[int]) -> bool:
    """Whether the list has only what every parser of Markdown reads in the same way. `boxes` are
    the lines in which this one has read a box."""
    text = "\n".join(section.values())
    return (
        {number for number, line in section.items() if _WRITTEN_BOX.match(line)} == boxes
        # The definition of a link or a footnote is not shown, nor is what an image is called.
        and "]:" not in text
        and "][" not in text
        and "![" not in text
        # A link can have a title.
        and text.count("](") == len(_PLAIN_LINK.findall(text))
        # GitHub leaves out the cells of a table that have no heading. This parser reads no table.
        and not any(
            "-" in line and set(":|") & set(line) and not line.strip(" \t>:|-")
            for line in section.values()
        )
    )


def _may_hide(text: str, tokens: Sequence[Token]) -> bool:
    """Whether something anywhere in the text may make GitHub leave out what comes after it."""
    if any(it.search(text) for it in (_CONTROL, _ADDRESS_AT_ESCAPE, _EMPTY_ITEM)):
        return True
    for token in tokens:
        if token.level >= _DEEPEST - 2:
            return True
        if token.type == "html_block" and "<" in _PLAIN_HTML.sub("", token.content):
            return True
        # At the beginning of a line a tag may begin a block, in which nothing is Markdown.
        if token.type == "inline" and _LINE_BEGINS_WITH_TAG.search(token.content):
            return True
        children = token.children or []
        if any(map(_is_strange, children)):
            return True
        # After a backtick without its pair, or one that GitHub takes into the address before it,
        # its parser can read `<a>` as a tag, not as code.
        code = [child.content for child in children if child.type == "code_inline"]
        around = "".join(
            "\0" if child.type == "code_inline" else child.content for child in children
        )
        # In a table, a cell ends in the middle of the code.
        if any(map(_TAG_BEGINS.search, code)) and (
            "`" in around or _ADDRESS_AT_CODE.search(around) or any("|" in one for one in code)
        ):
            return True
    # GitHub shows a footnote, [^name]: text, only when something refers to it, and cuts a name that
    # does not end in its line.
    lines = _without_code(text, tokens)
    if any("]" not in end or "]:" in end for line in lines for end in line.split("[^")[1:]):
        return True
    # Whether a block of code without an end was meant to go on to here is not certain.
    return any(token.type == "fence" and not _is_closed(token, text) for token in tokens)


def _is_closed(fence: Token, text: str) -> bool:
    begin, end = fence.map or (0, 0)
    last = text.split("\n")[end - 1]
    marks = last.strip(" \t>")
    return end - begin > 1 and marks.startswith(fence.markup) and not marks.strip(fence.markup)


def _is_strange(child: Token) -> bool:
    """Whether a part of a paragraph has HTML that GitHub may take for more than it is here."""
    if child.type == "html_inline":
        return not _PLAIN_HTML.fullmatch(child.content)
    # A tag that never ends. What was written to be shown, as in \< or &lt;, has another type.
    return child.type == "text" and _TAG_BEGINS.search(child.content) is not None


def _is_title(inline: Token) -> bool:
    return _shown(inline).strip().rstrip(":").casefold() == _TITLE


def _add_to_criterion(open_items: Sequence[_Item], shown: str) -> None:
    """An item without a box belongs to the criterion that it is in."""
    around = [item for item in open_items if item.has_box]
    if around:
        around[-1].parts.append(f"- {shown}")


def _is_by_hand(item: _Item) -> bool:
    """The mark counts at the end of the item, or before what stands below its first paragraph."""
    ends = (item.parts[0], item.parts[-1])
    return any(end.rstrip(" .").casefold().endswith(_BY_HAND) for end in ends)


def numbered(criteria: list[Criterion]) -> str:
    return "\n".join(f"{one.number}. {one.text}" for one in criteria)


def changes_in_words(changed: Sequence[tuple[str, int]], criteria: Sequence[Criterion]) -> str:
    """Each file with tests that were there and are changed, with its criterion."""
    texts = {one.number: one.text for one in criteria}
    return "\n".join(f"{file}\n   for {number}. {texts[number]}" for file, number in changed)


def _shown(inline: Token) -> str:
    """The text of a paragraph or a heading, without its markup and without what HTML hides."""
    parts = list[str]()
    for child in inline.children or []:
        if child.type == "code_inline":
            parts.append(f"`{child.content}`")
        elif child.type in ("softbreak", "hardbreak"):
            parts.append(" ")
        elif child.type != "html_inline":
            parts.append(child.content)
    return "".join(parts)
