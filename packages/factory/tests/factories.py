"""Factory directories and agents that several test files use."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from controller_program import ControllerProgram
from fake_github import FakeGitHub

Start = Callable[..., ControllerProgram]

EXAMPLES = Path(__file__).parent / "examples"


def leaves(*findings: dict[str, Any]) -> Callable[[Path, str], None]:
    """An agent that writes these findings, and something else that nobody asked for."""

    def agent(folder: Path, _task: str) -> None:
        (folder / ".factory").mkdir()
        content = json.dumps({"schemaVersion": 1, "findings": findings})
        (folder / ".factory/findings.json").write_text(content + "\n")
        (folder / "price.py").write_text("changed by the reviewer\n")

    return agent


def looks_again(github: FakeGitHub, controller: ControllerProgram, times: int = 3) -> None:
    """Waits until the controller has looked for work this often, from now on."""

    def looks() -> int:
        requests = list(github.requests)
        kinds = [r.path.split("?")[0] for r in requests if "&page=1" in r.path]
        return max(kinds.count(f"/api/repos/acme/shop/{kind}") for kind in ("pulls", "issues"))

    end = looks() + times
    controller.wait_until(lambda: looks() > end)


def review_factory(
    folder: Path, name: str = "Another review factory", limits: str = "", event: str = ""
) -> Path:
    """The review example with this name, these limits (YAML) and what starts it."""
    factory = folder / name.replace(" ", "-")
    for file in (EXAMPLES / "review").rglob("*"):
        if file.is_file():
            copy = factory / file.relative_to(EXAMPLES / "review")
            copy.parent.mkdir(parents=True, exist_ok=True)
            text = file.read_text()
            if file.name == "factory.yaml":
                text = text.replace("Example review factory", name)
                text += f"x-amp:\n  limits: {limits}\n" if limits else ""
            if file.name == "automation.md" and event:
                text = text.replace("pull_request_labeled", event)
            copy.write_text(text)
    return factory
