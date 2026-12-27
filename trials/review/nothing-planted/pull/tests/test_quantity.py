import pytest

from shop.quantity import check_quantity


@pytest.mark.parametrize("quantity", [1, 50, 100])
def test_a_quantity_within_the_limits_is_accepted(quantity: int) -> None:
    check_quantity(quantity)


@pytest.mark.parametrize("quantity", [-1, 0, 101])
def test_a_quantity_outside_is_refused(quantity: int) -> None:
    with pytest.raises(ValueError, match="1 to 100"):
        check_quantity(quantity)
