"""How much work may be done at once, on one day and for one work item."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Limits:
    """The defaults are those of the format (docs/factory-format.md)."""

    at_once: int = 3
    per_day: int = 10
    runs: int = 10

    @classmethod
    def of(cls, limits: dict[str, Any]) -> "Limits":
        """From `x-amp.limits` of a factory.yaml."""
        return cls(
            at_once=int(limits.get("workItemsAtOnce", cls.at_once)),
            per_day=int(limits.get("workItemsPerDay", cls.per_day)),
            runs=int(limits.get("runsPerWorkItem", cls.runs)),
        )

    def within(self, operators: "Limits") -> "Limits":
        """These limits, but none above the operator's."""
        return Limits(
            at_once=min(self.at_once, operators.at_once),
            per_day=min(self.per_day, operators.per_day),
            runs=min(self.runs, operators.runs),
        )


@dataclass(frozen=True)
class Allowed:
    """What the operator allows, whatever a factory's files say."""

    limits: Limits
    # Over all factories, because the machine has to carry them.
    amp_runs: int = 3
    mock_model: bool = False
