"""Cancelling an order."""

from dataclasses import dataclass
from typing import Protocol


@dataclass
class Order:
    id: int
    paid_cents: int
    status: str = "open"


class Bank(Protocol):
    def pay_back(self, order_id: int, cents: int) -> None: ...


def cancel(order: Order, bank: Bank) -> None:
    order.status = "cancelled"
