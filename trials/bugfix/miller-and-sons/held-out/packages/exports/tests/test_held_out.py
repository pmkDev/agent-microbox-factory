import csv
import io
import unittest

from exports.customers import Customer, customers_as_csv
from exports.orders import Order, orders_as_csv

TEXTS = ("Miller, Sons and Co", 'The "Lamp" shop', "First line\nSecond line", '","', " Bonn ", "")


def read(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline="")))


class WhatAReaderGetsBack(unittest.TestCase):
    def test_every_text_of_a_customer(self) -> None:
        for text in TEXTS:
            with self.subTest(text):
                rows = read(customers_as_csv([Customer(7, text, text)]))
                self.assertEqual(rows, [["number", "name", "city"], ["7", text, text]])

    def test_every_text_of_an_order(self) -> None:
        for text in TEXTS:
            with self.subTest(text):
                rows = read(orders_as_csv([Order(12, text, text)]))
                self.assertEqual(rows, [["number", "article", "note"], ["12", text, text]])
