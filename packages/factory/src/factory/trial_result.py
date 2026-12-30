"""What came of a trial, for a person and as a file for whoever approves a version of the factory
(trials/README.md)."""

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from factory.cost import Cost
from factory.plan import Plan
from factory.state import is_there, now, write_json
from factory.trial import Case, Model, TrialError, TrialSet, Verdict, summary
from factory.version import controller_version


@dataclass(frozen=True)
class TrialResult[C: Case]:
    plan: Plan
    trial_set: TrialSet[C]
    # The last one of each case that was tried, in the order of the set.
    verdicts: tuple[Verdict, ...]
    without_skills: bool
    model: Model
    cost: Cost | None

    @property
    def not_tried(self) -> tuple[str, ...]:
        """Left out by an option, or never reached."""
        tried = {verdict.case.name for verdict in self.verdicts}
        chosen = (case.name for case in self.trial_set.cases)
        return tuple(sorted({*chosen, *self.trial_set.left_out} - tried))

    @property
    def has_passed(self) -> bool:
        return not self.not_tried and all(verdict.has_passed for verdict in self.verdicts)

    @property
    def why_not_for_a_version(self) -> list[str]:
        """Why a version of the factory cannot rest on this result. Empty when it can."""
        reasons: list[str] = []
        if self.not_tried:
            reasons.append("not all cases of the set were tried")
        if not all(verdict.has_passed for verdict in self.verdicts):
            reasons.append("a case failed")
        if self.without_skills:
            reasons.append("the skills were left out")
        if self.model == "mock":
            reasons.append("the mock model answered")
        elif self.model != "real":
            reasons.append("AMP does not say of every run which model answered")
        return reasons

    def lines(self) -> list[str]:
        passed = [verdict for verdict in self.verdicts if verdict.has_passed]
        repeated = sum(verdict.is_repeated for verdict in self.verdicts)
        cases = f"cases passed: {len(passed)} of {len(self.verdicts)}"
        reasons = self.why_not_for_a_version
        return [
            *summary(self.verdicts),
            cases + (f", {repeated} repeated" if repeated else ""),
            *([f"cases not tried: {', '.join(self.not_tried)}"] if self.not_tried else []),
            f"cost: {self.cost or 'none, no run was started'}",
            f"the trial {'passed' if self.has_passed else 'DID NOT PASS'}",
            *([f"it does not count for a version: {'; '.join(reasons)}"] if reasons else []),
        ]

    def as_json(self) -> dict[str, Any]:
        """`trial-result.schema.json` says what each part means."""
        return {
            "schemaVersion": 1,
            "factory": self.plan.name,
            "behaviour": self.plan.behaviour,
            "withoutSkills": self.without_skills,
            "model": self.model,
            "controllerVersion": controller_version(),
            "set": {"name": self.trial_set.name, "digest": self.trial_set.digest},
            "cases": [
                {
                    "name": verdict.case.name,
                    "passed": verdict.has_passed,
                    "repeated": verdict.is_repeated,
                }
                for verdict in self.verdicts
            ],
            "notTried": list(self.not_tried),
            "passed": self.has_passed,
            "countsForVersion": not self.why_not_for_a_version,
            "cost": self.cost.as_json() if self.cost else None,
            "endedAt": now(),
        }

    def write(self, file: Path) -> None:
        write_json(file, self.as_json())


def last_of_each(verdicts: Sequence[Verdict]) -> tuple[Verdict, ...]:
    return tuple({verdict.case.name: verdict for verdict in verdicts}.values())


def place_for_result(chosen: Path | None) -> Path:
    """Where the result will be. Looked at before the first run, because each costs money. Raises
    `TrialError`."""
    file = chosen or Path(f"trial-{now().replace(':', '')}.json")
    if is_there(file):
        raise TrialError(f"{file}: is there already, and a result replaces nothing")
    if not (file.parent.is_dir() and os.access(file.parent, os.W_OK)):
        raise TrialError(f"{file}: cannot be written there")
    return file
