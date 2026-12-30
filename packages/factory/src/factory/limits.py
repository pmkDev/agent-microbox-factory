"""How much work may be done at once, on one day and for one work item."""

from dataclasses import dataclass
from typing import Any, Literal

from factory.cost import Cost, dollars


@dataclass(frozen=True)
class Limits:
    """The defaults are those of the format (docs/factory-format.md)."""

    at_once: int = 3
    per_day: int = 10
    runs: int = 10
    # US dollars for one work item, or None for no such limit.
    dollars: float | None = None
    # How often findings go back to a worker. Only a factory says that, not the operator.
    rework_rounds: int = 2
    # The same for the findings of a test review.
    correction_rounds: int = 2

    @classmethod
    def of(cls, limits: dict[str, Any]) -> "Limits":
        """From `x-amp.limits` of a factory.yaml."""
        return cls(
            at_once=int(limits.get("workItemsAtOnce", cls.at_once)),
            per_day=int(limits.get("workItemsPerDay", cls.per_day)),
            runs=int(limits.get("runsPerWorkItem", cls.runs)),
            dollars=limits.get("dollarsPerWorkItem", cls.dollars),
            rework_rounds=int(limits.get("reworkRounds", cls.rework_rounds)),
            correction_rounds=int(limits.get("correctionRounds", cls.correction_rounds)),
        )

    def within(self, operators: "Limits") -> "Limits":
        """These limits, but none above the operator's."""
        return Limits(
            at_once=min(self.at_once, operators.at_once),
            per_day=min(self.per_day, operators.per_day),
            runs=min(self.runs, operators.runs),
            dollars=min(
                (one for one in (self.dollars, operators.dollars) if one is not None), default=None
            ),
            rework_rounds=self.rework_rounds,
            correction_rounds=self.correction_rounds,
        )

    def why_no_more(self, cost: Cost | None) -> str | None:
        """Why a work item whose runs cost this may start no other one, or None when it may."""
        if self.dollars is None or cost is None:
            return None
        allowed = f"the factory allows {dollars(self.dollars)} for one work item"
        if cost.usd is None:
            return f"AMP does not know what its runs cost so far, and {allowed}."
        if cost.usd >= self.dollars:
            return f"Its runs cost {cost} so far, and {allowed}."
        return None


# Whether each factory had to match its version file (docs/versions.md). None: nobody said.
type Mode = Literal["safe", "free"] | None


@dataclass(frozen=True)
class Allowed:
    """What the operator allows, whatever a factory's files say."""

    limits: Limits
    # Over all factories, because the machine has to carry them.
    amp_runs: int = 3
    mock_model: bool = False
    # How long a draft may wait for its review.
    review_hours: float = 24
    mode: Mode = None
