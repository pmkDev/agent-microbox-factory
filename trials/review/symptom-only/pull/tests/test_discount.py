import pytest

from shop.discount import UnknownCodeError, discount_cents


def test_a_code_takes_off_its_percentage() -> None:
    assert discount_cents("S-WELCOME", 2000) == 200


def test_an_unknown_code_is_refused() -> None:
    with pytest.raises(UnknownCodeError):
        discount_cents("S-NOTHING", 2000)


def test_a_code_of_only_spaces_counts_as_none() -> None:
    assert discount_cents(" ", 2000) == 0
