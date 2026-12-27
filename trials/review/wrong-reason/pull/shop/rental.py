"""What a rental costs."""

from datetime import date


def rental_days(first: date | str, last: date | str) -> int:
    """The days from the first to the last one, both included."""
    if isinstance(first, str):
        first = date.fromisoformat(first)
    if isinstance(last, str):
        last = date.fromisoformat(last)
    if last < first:
        raise ValueError("a rental cannot end before it begins")
    return (last - first).days + 1


def rental_cents(first: date, last: date, cents_a_day: int) -> int:
    return rental_days(first, last) * cents_a_day
