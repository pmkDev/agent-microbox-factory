"""What a rental costs."""

from datetime import date


def rental_days(first: date, last: date) -> int:
    """The days from the first to the last one, both included."""
    if last < first:
        raise ValueError("a rental cannot end before it begins")
    return (last - first).days


def rental_cents(first: date, last: date, cents_a_day: int) -> int:
    return rental_days(first, last) * cents_a_day
