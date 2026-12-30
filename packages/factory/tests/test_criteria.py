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
        "<!--\n- [ ] Hidden\n-->",
        "```\n- [ ] Hidden\n```",
        "~~~~text\n```\n- [ ] Hidden\n~~~~",
        "<!--\n## Acceptance criteria\n- [ ] Hidden\n-->",
        '<div title="\n- [ ] Hidden\n"></div>',
        "<?\n- [ ] Hidden\n?>",
        "Text\n\n    - [ ] Hidden",
        '[link]: /url "\n2. [ ] Hidden\n"',
    ],
)
def test_what_is_hidden_or_only_quoted_is_no_criterion(hidden: str) -> None:
    issue = f"## Acceptance criteria\n\n- [ ] One\n\n{hidden}\n\n- [ ] Two\n"
    assert texts(issue) == ["One", "Two"]


@pytest.mark.parametrize("code", ["`<!--`", r"\<!--", "<!-->", "`` ` ``", "~~~"])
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
    ],
)
def test_nothing_counts_when_html_may_hide_a_part(html: str) -> None:
    hidden = html.format(hidden="## Acceptance criteria\n\n- [ ] Hidden")
    assert texts(f"## Acceptance criteria\n\n- [ ] One\n\n{hidden}\n\n- [ ] Two\n") == []


def test_html_that_is_closed_hides_nothing() -> None:
    issue = (
        "<details><summary>All 'n more</summary>\n\n## Acceptance criteria\n\n- [ ] One <br>\n"
        "\n<!-- a <b -->\n<img src=\"a>b\" alt='<!--'>\n\n- [ ] Two\n\n</details>\n"
    )
    assert texts(issue) == ["One", "Two"]


def test_a_nested_item_that_is_empty_changes_nothing() -> None:
    assert texts("## Acceptance criteria\n- [ ] One\n  -\n- [ ] Two\n") == ["One", "Two"]


def test_a_comment_that_never_ends_hides_the_rest() -> None:
    assert texts("## Acceptance criteria\n- [ ] One\n\n<!--\n- [ ] Hidden\n") == ["One"]


@pytest.mark.parametrize("issue", ["", "- [ ] One\n", "## Acceptance criteria\n\nIt works.\n"])
def test_without_the_heading_or_a_checkbox_there_is_none(issue: str) -> None:
    assert criteria_in(issue) == []
