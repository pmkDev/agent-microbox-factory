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
    ],
)
def test_what_is_hidden_or_only_quoted_is_no_criterion(hidden: str) -> None:
    issue = f"## Acceptance criteria\n\n- [ ] One\n\n{hidden}\n\n- [ ] Two\n"
    assert texts(issue) == ["One", "Two"]


def test_a_comment_that_never_ends_hides_the_rest() -> None:
    assert texts("## Acceptance criteria\n- [ ] One\n\n<!--\n- [ ] Hidden\n") == ["One"]


@pytest.mark.parametrize("issue", ["", "- [ ] One\n", "## Acceptance criteria\n\nIt works.\n"])
def test_without_the_heading_or_a_checkbox_there_is_none(issue: str) -> None:
    assert criteria_in(issue) == []
