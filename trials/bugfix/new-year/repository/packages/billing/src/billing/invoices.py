"""What an invoice that is paid late costs, and when we remind of it. Amounts are whole cents."""

from datetime import date

_REMINDERS = ((30, "last reminder"), (14, "second reminder"), (3, "reminder"))


def days_late(due: date, day: date) -> int:
    """How many days `day` is after the due date, and 0 when it is not."""
    return max(0, day.timetuple().tm_yday - due.timetuple().tm_yday)


def late_fee(total: int, due: date, paid: date) -> int:
    """1 % of the total for each week that has begun after the due date."""
    weeks = -(-days_late(due, paid) // 7)
    return total * weeks // 100


def reminder(due: date, today: date) -> str | None:
    """Which reminder an open invoice gets today."""
    late = days_late(due, today)
    return next((name for days, name in _REMINDERS if late >= days), None)
