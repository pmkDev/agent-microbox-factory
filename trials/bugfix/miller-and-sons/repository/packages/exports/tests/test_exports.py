import unittest

from exports.customers import Customer, customers_as_csv
from exports.orders import Order, orders_as_csv


class Exports(unittest.TestCase):
    def test_a_customer_is_a_line(self) -> None:
        text = customers_as_csv([Customer(7, "Weber", "Bonn")])
        self.assertEqual(text.splitlines(), ["number,name,city", "7,Weber,Bonn"])

    def test_an_order_is_a_line(self) -> None:
        text = orders_as_csv([Order(12, "Lamp", "Ring twice")])
        self.assertEqual(text.splitlines(), ["number,article,note", "12,Lamp,Ring twice"])


if __name__ == "__main__":
    unittest.main()
