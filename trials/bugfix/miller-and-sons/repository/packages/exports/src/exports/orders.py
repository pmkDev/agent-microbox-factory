"""The list of orders for a spreadsheet."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Order:
    number: int
    article: str
    note: str


def orders_as_csv(orders: Iterable[Order]) -> str:
    rows = [["number", "article", "note"]]
    rows += [[str(order.number), order.article, order.note] for order in orders]
    return "".join(",".join(row) + "\n" for row in rows)
