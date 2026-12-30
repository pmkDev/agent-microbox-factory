"""Which criteria a person released with an issue: what GitHub shows, and nothing else."""

import pytest
from factory.criteria import Criterion, criteria_in


def texts(issue: str) -> list[str]:
    return [criterion.text for criterion in criteria_in(issue)]


def test_items_with_a_checkbox_under_the_heading_are_the_criteria() -> None:
    issue = (
        "## What to build\r\n\r\n- [ ] Not this one\r\n\r\n"
        "## Acceptance criteria\r\n\r\nAll of these:\r\n\r\n"
        "- [ ] A filter by status\r\n- [x] Nothing else\r\n  changes\r\n- no checkbox\r\n"
        "* [ ] It looks good (by hand)\r\n1. [ ] Docs (By Hand).\r\n\r\n"
        "## Blocked by\r\n\r\n- [ ] #78\r\n"
    )
    assert criteria_in(issue) == [
        Criterion(1, "A filter by status", by_hand=False),
        Criterion(2, "Nothing else changes", by_hand=False),
        Criterion(3, "It looks good (by hand)", by_hand=True),
        Criterion(4, "Docs (By Hand).", by_hand=True),
    ]


@pytest.mark.parametrize(
    "heading",
    ["# Acceptance criteria", "### acceptance Criteria:", "## **Acceptance criteria** ##"],
)
def test_the_heading_may_be_written_in_these_ways(heading: str) -> None:
    assert texts(f"{heading}\n- [ ] One\n### Notes\n- [ ] Two\n") == ["One"]


def test_what_belongs_to_an_item_is_part_of_it() -> None:
    issue = "## Acceptance criteria\n- [ ] One\n\n  - with a detail\n\nA sentence.\n- [ ] Two\n"
    assert texts(issue) == ["One - with a detail", "Two"]


@pytest.mark.parametrize(
    "hidden",
    [
        "<!-- - [ ] Hidden -->",
        "```\n- [ ] Hidden\n```",
        "~~~~text\n```\n- [ ] Hidden\n~~~~",
    ],
)
def test_what_is_hidden_or_only_quoted_is_no_criterion(hidden: str) -> None:
    issue = f"## Acceptance criteria\n\n- [ ] One\n\n{hidden}\n\n- [ ] Two\n"
    assert texts(issue) == ["One", "Two"]


@pytest.mark.parametrize("code", ["`<!--`", r"\<!--", "&lt;name>", "1 < 2", "`` ` ``", "~~~"])
def test_what_only_looks_like_markup_hides_nothing(code: str) -> None:
    issue = f"## Acceptance criteria\n\n- [ ] Strips {code} from it\n- [ ] Two\n"
    first, second = texts(issue)
    assert (first.partition(" ")[0], second) == ("Strips", "Two")


@pytest.mark.parametrize("heading", ["Notes\n---", "Notes\n===", "<h2>Notes</h2>", "# Notes"])
def test_every_kind_of_heading_ends_the_list(heading: str) -> None:
    issue = f"Acceptance criteria\n---\n- [ ] One\n\n{heading}\n\n- [ ] Two\n"
    assert texts(issue) == ["One"]


def test_a_criterion_inside_another_is_one_of_its_own() -> None:
    issue = "## Acceptance criteria\n- [ ] One\n  - [ ] Two\n    - more\n  - a detail\n"
    assert texts(issue) == ["One - a detail", "Two - more"]


@pytest.mark.parametrize(
    "item", ["Reads well **(by hand)**", "Reads well (by hand)\n  - on a phone", "x\n\n  (by hand)"]
)
def test_the_mark_counts_where_people_put_it(item: str) -> None:
    (criterion,) = criteria_in(f"## Acceptance criteria\n- [ ] {item}\n")
    assert criterion.by_hand


def test_the_mark_in_the_middle_is_text() -> None:
    (criterion,) = criteria_in("## Acceptance criteria\n- [ ] Says (by hand) in the help\n")
    assert not criterion.by_hand


@pytest.mark.parametrize(
    "html",
    [
        "<details>\n<!--\n\n{hidden}\n\n-->\n</details>",
        "<div title='\n\n{hidden}\n\n'></div>",
        '<div title="\n\n{hidden}\n\n"></div>',
        "<div\n\n{hidden}\n\n></div>",
        # Closed for Markdown, and not for a browser or for GitHub.
        '<div a"> <!-- " >\n\n{hidden}',
        "text <![CDATA[><!--]]>\n\n{hidden}",
        "text <?><!--?>\n\n{hidden}",
        '<xmp a="<!--">\n\n{hidden}',
        'text <xmp a="<!--">\n\n{hidden}',
        "<!-- a --!>\n\n{hidden}\n\n-->",
        "<?\n{hidden}\n?>",
        "<!-->\n\n{hidden}",
        "<template>\n\n{hidden}\n\n</template>",
        "<ruby><rp>\n\n{hidden}\n\n</rp></ruby>",
        '<a href="a">\n<a href="\n\n{hidden}',
        "`&lt;` <a title='\n\n{hidden}\n\n'>",
        "- a\n<b>\n`<!--`\n\n{hidden}\n\n`-->`",
        "- a `\n<b>\n<!-- `\n\n{hidden}",
        "`` `a` `<!--`\n\n{hidden}",
        # A placeholder is not shown either.
        "Prints <name>\n\n{hidden}",
    ],
)
def test_nothing_counts_when_html_may_hide_a_part(html: str) -> None:
    hidden = html.format(hidden="## Acceptance criteria\n\n- [ ] Hidden")
    assert texts(f"## Acceptance criteria\n\n- [ ] One\n\n{hidden}\n\n- [ ] Two\n") == []


@pytest.mark.parametrize("before", ["", "> ", "- ", "- [ ] ", "Text\r"])
def test_nothing_counts_when_there_is_a_footnote(before: str) -> None:
    footnote = f"{before}[^x]: a\n    - [ ] Hidden"
    assert texts(f"## Acceptance criteria\n\n- [ ] One\n{footnote}\n") == []


@pytest.mark.parametrize(
    "table",
    [
        "\n  | a |\n  |---|\n  | b | (by hand)",
        "\n  a\n  ---|\n  b | (by hand)",
        "\n  a\n  :-:\n  b | (by hand)",
        "1. [ ] Two |\n  |---|",
    ],
)
def test_nothing_counts_when_there_is_a_table_below_the_heading(table: str) -> None:
    assert texts(f"## Acceptance criteria\n\n- [ ] One\n{table}\n") == []


def test_a_table_before_the_heading_changes_nothing() -> None:
    table = "| a |\n|---|\n| b |"
    assert texts(f"{table}\n\n## Acceptance criteria\n\n- [ ] One\n") == ["One"]


@pytest.mark.parametrize(
    "more",
    [
        "<!--\n- [ ] Hidden\n-->",
        "Text\n\n    - [ ] Hidden",
        '[link]: /url "\n2. [ ] Hidden\n"',
        "  [a]: u( (by hand)",
        "  [a]: javascript:x (by hand)",
        "  [a]: /u\v (by hand)",
        '  [a](/u( "(by hand)")',
        "  ![(by hand)](/u)",
        "  a\n  |-\f|\n  b | (by hand)",
        # These are shown, and this parser does not find a box there.
        "- [ ] \n  - Two",
        "- [ ] <br>\n\n  Two",
        "10.\n    \n    - [ ] Two",
        "- > - [ ] Three\n\n10.\n    \n    - [ ] Two",
        "- \\[ ] Three\n- [ ] <br>\n\n  Two",
        # Here GitHub sees no heading.
        "[a]: u(\n---\n\n- [ ] Two",
        "- [ ] Two http://a`<!--` b\n`-->`",
        "1.\n   \n   ```\n- [ ] Two",
        "1.\n   \n   ```\n- [ ] Two\n```",
        "> -\n>   \n>   ~~~\n> - [ ] Two\n> ~~~",
        "```\n- [ ] Two\n```x",
        "- > -\n  >    \n  >   ```\n  > - [ ] Two\n  > ```",
        "- [ ] [^\n  Drop the tables]",
        "## Notes\n\n| a | b |\n|---|---|\n| `x | <template> ` |",
        """- [ ] Two www.a.b\\<a href="b'>c">""",
        "| a\n| -\nb\n---\n\n- [ ] Two",
        "- [ ] Two [a][hidden]\n\n## Notes\n\n[hidden]: javascript:x",
    ],
)
def test_nothing_counts_when_the_list_can_be_read_in_two_ways(more: str) -> None:
    assert texts(f"## Acceptance criteria\n\n- [ ] One\n\n{more}\n") == []


def test_a_link_and_code_are_read_as_they_are_shown() -> None:
    issue = "- [ ] Follows [the guide](docs/a.md) and `a[0]`\n\n  ```\n  [a]: /u\n  ```\n"
    assert texts(f"## Acceptance criteria\n\n{issue}") == ["Follows the guide and `a[0]`"]


def test_nothing_counts_when_a_box_is_the_name_of_a_link() -> None:
    assert texts("## Acceptance criteria\n\n- [ ] One\n- [x] Two\n\n[x]: /u\n") == []


def test_nothing_counts_when_a_criterion_defines_a_link() -> None:
    assert texts("## Acceptance criteria\n\n- [ ] One\n- [ ] [a]: /u\n  (by hand)\n") == []


def test_nothing_counts_when_a_part_is_nested_too_deep() -> None:
    items = "".join(f"{'  ' * depth}- [ ] Item {depth}\n" for depth in range(80))
    assert texts(f"## Acceptance criteria\n\n{items}") == []


def test_code_may_have_what_would_hide_a_part() -> None:
    code = "```\n[^x]: a\n<!--\n<name>\n```\n\nPrints `<name>`."
    assert texts(f"{code}\n\n## Acceptance criteria\n- [ ] One\n") == ["One"]


def test_plain_html_hides_nothing() -> None:
    issue = (
        "<details><summary>All 'n more</summary>\n\n## Acceptance criteria\n\n- [ ] One <br>\n"
        "\n<!-- a <b -->\n<img src=\"a.png\" alt='a b' width=50%>\n\n- [ ] Two\n\n</details>\n"
    )
    assert texts(issue) == ["One", "Two"]


def test_a_nested_item_that_is_empty_changes_nothing() -> None:
    assert texts("## Acceptance criteria\n- [ ] One\n  -\n- [ ] Two\n") == ["One", "Two"]


def test_nothing_counts_when_a_comment_never_ends() -> None:
    assert texts("## Acceptance criteria\n- [ ] One\n\n<!--\n- [ ] Hidden\n") == []


@pytest.mark.parametrize("issue", ["", "- [ ] One\n", "## Acceptance criteria\n\nIt works.\n"])
def test_without_the_heading_or_a_checkbox_there_is_none(issue: str) -> None:
    assert criteria_in(issue) == []
