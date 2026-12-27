"""What runs cost, from what AMP says they used (docs/controller.md, "Cost").

AMP says `null` for a cost that it does not know, never 0. A sum with such a part is not known.
"""

import math
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any

# To this many digits: a cost is a sum of floats.
_DIGITS = 6
# The status of a start of which AMP knows no run (`factory/record.py`).
NOT_STARTED = "not_started"


@dataclass(frozen=True)
class Cost:
    # US dollars, or None when that is not known.
    usd: float | None
    # AMP may have missed something, so that this is the least it was.
    incomplete: bool

    def as_json(self) -> dict[str, Any]:
        return asdict(self)

    def __str__(self) -> str:
        if self.usd is None:
            return "an unknown amount"
        return f"at least {dollars(self.usd)}" if self.incomplete else dollars(self.usd)


def cost_of(runs: Iterable[dict[str, Any]]) -> Cost | None:
    """What these runs of an evidence record cost together. None before one of them has ended."""
    over = [run for run in runs if run["endedAt"] is not None]
    ended = [_cost_of_run(run["usage"]) for run in over if run["status"] != NOT_STARTED]
    if not ended:
        return None
    known = [cost.usd for cost in ended if cost.usd is not None]
    return Cost(
        usd=round(math.fsum(known), _DIGITS) if len(known) == len(ended) else None,
        # AMP may have started a run without an answer, and have forgotten it in a restart.
        incomplete=len(ended) < len(over) or any(cost.incomplete for cost in ended),
    )


def dollars(usd: float) -> str:
    """With all its digits, but two at least."""
    text = f"{usd:.{_DIGITS}f}".rstrip("0")
    whole, _, rest = text.partition(".")
    return f"${whole}.{rest:0<2}"


def _cost_of_run(usage: dict[str, Any] | None) -> Cost:
    """An AMP that does not report it, or that has forgotten the run, says nothing."""
    said = usage or {}
    usd: Any = said.get("cost_usd")
    if type(usd) not in (int, float) or not math.isfinite(usd) or usd < 0:
        usd = None
    return Cost(usd, incomplete=said.get("incomplete") is not None)
