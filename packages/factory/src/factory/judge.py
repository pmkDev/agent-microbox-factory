"""Whether the answer of a run may be used: the model that the factory names must have given it."""

import re
from collections.abc import Sequence


def wrong_model(
    models: Sequence[str] | None, upstream: str | None, named: str, *, mock_model: bool
) -> tuple[str, str] | None:
    """What is wrong about who answered, and the reason. Not knowing it is not wrong."""
    if upstream == "mock" and not mock_model:
        return "The mock model answered.", "AMP was switched to it meanwhile"
    others = [model for model in models or [] if not _is(model, named)]
    if others:
        reason = f"{', '.join(others)} answered instead of {named}"
        return "Another model answered than the factory names.", reason
    return None


def _is(answered: str, named: str) -> bool:
    """An answer may carry the model's name with the date of its release."""
    return re.fullmatch(rf"{re.escape(named)}(-\d{{8}})?", answered) is not None
