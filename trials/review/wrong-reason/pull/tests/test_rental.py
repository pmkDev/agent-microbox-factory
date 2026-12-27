from datetime import date

import pytest

from shop.rental import rental_days


def test_a_rental_cannot_end_before_it_begins() -> None:
    with pytest.raises(ValueError, match="before it begins"):
        rental_days(date(2026, 3, 4), date(2026, 3, 2))


def test_the_last_day_counts() -> None:
    assert rental_days("2026-03-02", "2026-03-04") == 3
