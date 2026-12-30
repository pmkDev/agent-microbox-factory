"""The acceptance criteria of a ticket, read by the controller from the text that was released
(docs/adr/0007-proof-of-a-feature.md).

Whoever set the label saw what GitHub makes of the text. So a parser of Markdown reads it, and not
a pattern: a criterion that is shown and not read would be lost, and one that is read and not shown
would be released unseen.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from markdown_it import MarkdownIt
from markdown_it.token import Token

_TITLE = "acceptance criteria"
_BOX = re.compile(r"\[[ xX]\]\s+(?=\S)")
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
    # `holding`: its tests do not fail without it. `byHand`.
    state: str
    # The names, and whether each fails without the feature.
    tests: tuple[tuple[str, bool], ...] = ()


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
    GitHub may hide a part of the text."""
    found, open_items, is_under = list[_Item](), list[_Item](), False
    text = text.replace("\r\n", "\n").replace("\r", "\n")  # as Markdown ends a line
    parser = MarkdownIt("commonmark", {"maxNesting": _DEEPEST}).disable("text_join")
    seen = dict[str, Any]()
    tokens = parser.parse(text, seen)
    # A link with the name x makes another thing of a box that is ticked.
    if _may_hide(text, tokens) or "X" in seen.get("references", {}):
        return []
    for number, token in enumerate(tokens):
        match token.type:
            case "heading_open" if not open_items:
                is_under = _is_title(tokens[number + 1])
            case "html_block" if _HTML_HEADING.search(_HTML_COMMENT.sub("", token.content)):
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
                item.parts.append(shown)
                if not item.has_box:
                    _add_to_criterion(open_items, shown)
            case _:
                pass
    return [
        Criterion(number, " ".join(" ".join(item.parts).split()), by_hand=_is_by_hand(item))
        for number, item in enumerate(found, 1)
    ]


def _may_hide(text: str, tokens: Sequence[Token]) -> bool:
    """Whether GitHub may leave out a part of the text that the parser gives."""
    lines = text.split("\n")
    begins = len(lines)
    for token in tokens:
        if token.level >= _DEEPEST - 2:
            return True
        if token.type == "html_block" and "<" in _PLAIN_HTML.sub("", token.content):
            return True
        children = token.children or []
        if any(map(_is_strange, children)):
            return True
        # After a backtick without its pair GitHub's parser can read `<a>` as a tag, not as code.
        code = [child.content for child in children if child.type == "code_inline"]
        if any(map(_TAG_BEGINS.search, code)) and any(
            child.type == "text" and "`" in child.content for child in children
        ):
            return True
        # At the beginning of a line a tag may begin a block, in which nothing is Markdown.
        if token.type == "inline" and _LINE_BEGINS_WITH_TAG.search(token.content):
            return True
        box = _BOX.match(token.content)
        # Behind a box GitHub takes [name]: address as the definition of a link, and shows nothing.
        if box and token.content[box.end()] == "[" and "]:" in token.content:
            return True
        if token.type == "inline" and _is_title(token) and token.map:
            begins = min(begins, token.map[0])
        if token.type in ("fence", "code_block") and token.map:
            begin, end = token.map
            lines[begin:end] = [""] * (end - begin)
    # GitHub shows a footnote, [^name]: text, only when something refers to it. Of a table it leaves
    # out the cells that have no heading, and this parser reads none.
    return any("]:" in line.partition("[^")[2] for line in lines) or any(
        "-" in line and set(":|") & set(line) and not line.strip(" \t>:|-")
        for line in lines[begins:]
    )


def _is_strange(child: Token) -> bool:
    """Whether a part of a paragraph has HTML that GitHub may take for more than it is here."""
    if child.type == "html_inline":
        return not _PLAIN_HTML.fullmatch(child.content)
    # A tag that never ends. What was written to be shown, as in \\< or &lt;, has another type.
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
