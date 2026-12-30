"""The foreign skills of the factories that this repository ships (docs/skills.md)."""

from typing import Any

import pytest
import yaml
from factories import SHIPPED
from factory.cli import main

FACTORIES = ("bugfix", "feature", "review")


def foreign_skills(name: str) -> dict[str, dict[str, Any]]:
    return yaml.safe_load((SHIPPED / name / "skill-sources.yaml").read_text())["skills"]


@pytest.mark.parametrize("name", FACTORIES)
def test_they_come_from_an_allowed_source_with_their_licence(name: str) -> None:
    allowed = yaml.safe_load((SHIPPED / "allowed-skill-sources.yaml").read_text())["sources"]
    for folder, entry in foreign_skills(name).items():
        assert entry["source"] in allowed
        assert entry["license"] == "MIT"
        assert "Matt Pocock" in (SHIPPED / name / folder / "LICENSE").read_text()


@pytest.mark.parametrize("name", FACTORIES)
def test_they_are_as_they_were_fetched(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", str(SHIPPED / name)]) == 0
    assert "changed by hand" not in capsys.readouterr().out


def test_the_review_factory_shares_none_with_those_whose_work_it_reads() -> None:
    """`factory version` sees one factory at a time, so it cannot look for this."""

    def paths(name: str) -> set[tuple[str, str]]:
        return {(entry["source"], entry["path"]) for entry in foreign_skills(name).values()}

    assert not paths("review") & (paths("bugfix") | paths("feature"))
