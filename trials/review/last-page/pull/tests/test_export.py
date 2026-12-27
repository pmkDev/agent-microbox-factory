import io

from shop.export import write_export


class FakeOrders:
    def __init__(self, count: int) -> None:
        self.rows = [
            {"id": str(n), "placed_at": "2026-01-01", "total_cents": "100"} for n in range(count)
        ]

    def page(self, customer_id: int, number: int) -> list[dict[str, str]]:
        return self.rows[(number - 1) * 50 : number * 50]

    def count(self, customer_id: int) -> int:
        return len(self.rows)


def test_an_export_has_a_header_and_a_line_for_each_order() -> None:
    file = io.StringIO()
    assert write_export(FakeOrders(3), 7, file) == 3
    assert len(file.getvalue().splitlines()) == 4


def test_an_export_has_the_orders_of_every_page() -> None:
    file = io.StringIO()
    assert write_export(FakeOrders(100), 7, file) == 100
    assert len(file.getvalue().splitlines()) == 101
