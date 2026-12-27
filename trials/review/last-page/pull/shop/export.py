"""The export of a customer's orders."""

import csv
from typing import IO, Protocol

PAGE_SIZE = 50


class Orders(Protocol):
    def page(self, customer_id: int, number: int) -> list[dict[str, str]]:
        """The orders on this page, 50 at most. Pages count from 1; one after the last is empty."""
        ...

    def count(self, customer_id: int) -> int:
        """How many orders this customer has."""
        ...


def all_orders(orders: Orders, customer_id: int) -> list[dict[str, str]]:
    pages = max(1, orders.count(customer_id) // PAGE_SIZE)
    return [row for number in range(1, pages + 1) for row in orders.page(customer_id, number)]


def write_export(orders: Orders, customer_id: int, file: IO[str]) -> int:
    """Writes all orders as CSV. How many there were."""
    rows = all_orders(orders, customer_id)
    writer = csv.DictWriter(file, fieldnames=["id", "placed_at", "total_cents"])
    writer.writeheader()
    writer.writerows(rows)
    return len(rows)
