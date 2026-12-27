from datetime import date

import pytest

from shop.rental import rental_days


def test_a_rental_cannot_end_before_it_begins() -> None:
    with pytest.raises(ValueError, match="before it begins"):
        rental_days(date(2026, 3, 4), date(2026, 3, 2))
