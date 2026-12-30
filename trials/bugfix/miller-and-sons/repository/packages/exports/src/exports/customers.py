"""The list of customers for a spreadsheet."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Customer:
    number: int
    name: str
    city: str


def customers_as_csv(customers: Iterable[Customer]) -> str:
    lines = ["number,name,city"]
    lines += [f"{customer.number},{customer.name},{customer.city}" for customer in customers]
    return "\n".join(lines) + "\n"
