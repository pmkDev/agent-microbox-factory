from shop.cancel import Order, cancel


class FakeBank:
    def __init__(self) -> None:
        self.paid: list[tuple[int, int]] = []

    def pay_back(self, order_id: int, cents: int) -> None:
        self.paid.append((order_id, cents))


def test_a_cancelled_order_is_paid_back() -> None:
    bank, order = FakeBank(), Order(id=3, paid_cents=1250)
    cancel(order, bank)
    assert order.status == "cancelled"
    assert bank.paid == [(3, 1250)]
