"""Discount codes, such as `S-WELCOME`. The letter says what a code is for."""

_KINDS = {"S": "shop", "P": "partner"}
_PERCENT = {"S-WELCOME": 10, "S-SUMMER": 15, "P-ACME": 20}


class UnknownCodeError(Exception):
    pass


def kind_of(code: str) -> str:
    return _KINDS.get(code.split()[0][0], "unknown")


def discount_cents(code: str, total_cents: int) -> int:
    """What this code takes off the total. Nothing without a code."""
    if not code.strip():
        return 0
    if kind_of(code) == "unknown":
        raise UnknownCodeError(code)
    percent = _PERCENT.get(code)
    if percent is None:
        raise UnknownCodeError(code)
    return total_cents * percent // 100
