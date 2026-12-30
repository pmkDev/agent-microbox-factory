"""Factory directories and agents that several test files use."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from controller_program import ControllerProgram
from fake_github import FakeGitHub

Start = Callable[..., ControllerProgram]
Agent = Callable[[Path, str], None]

EXAMPLES = Path(__file__).parent / "examples"
SHIPPED = Path(__file__).parents[3] / "factories"


def leaves(*findings: dict[str, Any]) -> Callable[[Path, str], None]:
    """An agent that writes these findings, and something else that nobody asked for."""

    def agent(folder: Path, _task: str) -> None:
        (folder / ".factory").mkdir()
        content = json.dumps({"schemaVersion": 1, "findings": findings})
        (folder / ".factory/findings.json").write_text(content + "\n")
        (folder / "price.py").write_text("changed by the reviewer\n")

    return agent


# A repository that a bugfix factory can work on. Its price is wrong, and no test says so.
SHOP = {
    ".amp.toml": '[checks]\nlint = "true"\ntests = "python3 -m unittest discover -s tests"\n',
    "price.py": "def price() -> int:\n    return 1\n",
    "tests/test_shop.py": (
        "import unittest\n\n\nclass Shop(unittest.TestCase):\n"
        "    def test_open(self) -> None:\n        pass\n"
    ),
}


def unit_test(name: str, body: str) -> str:
    return (
        "import unittest\n\nfrom price import price\n\n\nclass Price(unittest.TestCase):\n"
        f"    def {name}(self) -> None:\n        {body}\n"
    )


FAILING = unit_test("test_price_is_two", "self.assertEqual(price(), 2)")


def attempts(
    files: dict[str, str] | None = None, test: str | None = "test_price_is_two", **changed: Any
) -> Callable[[Path, str], None]:
    """An agent that tries to reproduce a bug and leaves these files, a failing test by default."""

    def agent(folder: Path, _task: str) -> None:
        answer = {
            "schemaVersion": 1,
            "test": test,
            "tried": "Called price() and got 1.",
            "question": "Which price did you expect?",
        }
        texts = {"tests/test_price.py": FAILING} if files is None else files
        texts = {**texts, ".factory/reproduction.json": json.dumps({**answer, **changed}) + "\n"}
        for name, text in texts.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)

    return agent


def proposes(step: dict[str, Any]) -> Agent:
    def agent(folder: Path, _task: str) -> None:
        answer = {"schemaVersion": 1, "reason": "The basket was never empty.", **step}
        (folder / ".factory").mkdir()
        (folder / ".factory/step.json").write_text(json.dumps(answer) + "\n")

    return agent


def nothing(_folder: Path, _task: str) -> None:
    pass


def in_turn(*agents: Agent | dict[str, Any]) -> Agent:
    """Each run is one of these, a proposal where it is no agent."""
    left = [agent if callable(agent) else proposes(agent) for agent in agents]

    def agent(folder: Path, task: str) -> None:
        left.pop(0)(folder, task)

    return agent


FIXED = {"price.py": "def price() -> int:\n    return 2\n"}
# The same with an answer to a finding.
REWORKED = {"price.py": "def price() -> int:\n    return 1 + 1\n"}


def fixes(files: dict[str, str] | None = None, **changed: Any) -> Agent:
    """An agent that finds the test and leaves these files, the fix by default."""

    def agent(folder: Path, _task: str) -> None:
        assert (folder / "tests/test_price.py").read_text() == FAILING
        answer = {"schemaVersion": 1, "explanation": "The price was 1.", **changed}
        texts = {**(FIXED if files is None else files), ".factory/fix.json": json.dumps(answer)}
        for name, text in texts.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)

    return agent


# A ticket for a feature, its tests and the shell that they need.
TICKET = (
    "Discounts.\n\n## Acceptance criteria\n\n- [ ] A discount lowers the price\n"
    "- [ ] Without one the price stays\n- [ ] It reads well (by hand)\n"
)
FEATURE_TESTS = """\
import unittest

from discount import discounted
from price import price


class Discount(unittest.TestCase):
    def test_discount_lowers_the_price(self) -> None:
        self.assertEqual(discounted(10), 9)

    def test_price_stays_without_discount(self) -> None:
        self.assertEqual(price(), 1)
"""
SHELL = "def discounted(price: int) -> int:\n    return price\n"
FEATURE_FILES = {"tests/test_discount.py": FEATURE_TESTS, "discount.py": SHELL}


def says(criterion: int, *tests: tuple[str, bool], question: str | None = None) -> dict[str, Any]:
    named = [{"name": name, "failsNow": fails} for name, fails in tests]
    return {"criterion": criterion, "tests": named, "question": question}


LOWERS = says(1, ("test_discount_lowers_the_price", True))
STAYS = says(2, ("test_price_stays_without_discount", False))


def specifies(
    files: dict[str, str] | None = None,
    *criteria: dict[str, Any],
    changed: tuple[tuple[str, int], ...] = (),
) -> Agent:
    """An agent that leaves these files and says this about the criteria, by default all right."""

    def agent(folder: Path, _task: str) -> None:
        answer = {
            "schemaVersion": 1,
            "criteria": criteria or (LOWERS, STAYS),
            "changedTests": [{"file": file, "criterion": number} for file, number in changed],
            "summary": "discount.py is a shell.",
        }
        texts = {**(FEATURE_FILES if files is None else files)}
        texts[".factory/specification.json"] = json.dumps(answer) + "\n"
        for name, text in texts.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)

    return agent


# The feature, which makes the tests pass.
BUILT = {"discount.py": "def discounted(price: int) -> int:\n    return price * 9 // 10\n"}


def builds(files: dict[str, str] | None = None) -> Agent:
    """An agent that finds the tests and leaves these files, the feature by default."""

    def agent(folder: Path, _task: str) -> None:
        assert (folder / "discount.py").read_text() == SHELL
        answer = {"schemaVersion": 1, "explanation": "A tenth less."}
        texts = {**(BUILT if files is None else files), ".factory/build.json": json.dumps(answer)}
        for name, text in texts.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)

    return agent


def looks_again(github: FakeGitHub, controller: ControllerProgram, times: int = 3) -> None:
    """Waits until the controller has looked for work this often, from now on."""

    def looks() -> int:
        requests = list(github.requests)
        kinds = [r.path.split("?")[0] for r in requests if "&page=1" in r.path]
        return max(kinds.count(f"/api/repos/acme/shop/{kind}") for kind in ("pulls", "issues"))

    end = looks() + times
    controller.wait_until(lambda: looks() > end)


def review_factory(folder: Path, name: str = "Another review factory", limits: str = "") -> Path:
    """The review example with this name and these limits (YAML)."""
    factory = folder / name.replace(" ", "-")
    for file in (EXAMPLES / "review").rglob("*"):
        if file.is_file():
            copy = factory / file.relative_to(EXAMPLES / "review")
            copy.parent.mkdir(parents=True, exist_ok=True)
            text = file.read_text()
            if file.name == "factory.yaml":
                text = text.replace("Example review factory", name)
                text += f"x-amp:\n  limits: {limits}\n" if limits else ""
            copy.write_text(text)
    return factory


def limited_attempts(folder: Path, limits: str) -> Path:
    """The example whose foreman chooses among several ways, with these limits (YAML)."""
    factory = shutil.copytree(EXAMPLES / "attempts", folder / "limited-attempts")
    file = factory / "factory.yaml"
    text = file.read_text()
    assert "x-amp:\n  testPaths" in text
    file.write_text(text.replace("x-amp:\n  test", f"x-amp:\n  limits: {{{limits}}}\n  test"))
    return factory


def rework_factory(folder: Path, limits: str = "") -> Path:
    """The example that fixes bugs, whose draft waits for a review, with these limits (YAML)."""
    factory = shutil.copytree(EXAMPLES / "fix", folder / "rework")
    file = factory / "factory.yaml"
    text = file.read_text()
    assert text.count("      to: end\n") == 1
    text = text.replace("      to: end\n", "      to: review\n")
    text = text.replace("x-amp:\n  test", f"x-amp:\n  limits: {{{limits}}}\n  test")
    file.write_text(f"{text}{REVIEWED}")
    return factory


REVIEWED = """\
    review:
      worker: foreman
      prompt: Wait for the review of the draft.
      to:
        - stage: rework
          when: Something must be fixed.
        - stage: end
          when: Nothing must be fixed.
      x-amp:
        proof: reviewed
    rework:
      worker: implementer
      prompt: Fix what the review found.
      to: review
      x-amp:
        proof: fixed
"""


def for_the_shop(name: str, folder: Path) -> Path:
    """`factories/<name>`, one that this repository ships, for the repository of the fake."""
    factory = shutil.copytree(SHIPPED / name, folder / name)
    file = factory / "factory.yaml"
    text = file.read_text()
    start, end = text.index("repositories:"), text.index("workerDefaults:")
    file.write_text(f"{text[:start]}repositories:\n  - owner: acme\n    name: shop\n{text[end:]}")
    return factory
