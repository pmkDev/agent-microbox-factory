import unittest
from datetime import date

from billing.invoices import late_fee, reminder


class LateFee(unittest.TestCase):
    def test_an_invoice_that_is_paid_in_time_costs_nothing_more(self) -> None:
        self.assertEqual(late_fee(20000, date(2026, 5, 4), date(2026, 5, 4)), 0)

    def test_a_week_that_has_begun_counts_as_a_whole_one(self) -> None:
        self.assertEqual(late_fee(20000, date(2026, 5, 4), date(2026, 5, 5)), 200)
        self.assertEqual(late_fee(20000, date(2026, 5, 4), date(2026, 5, 12)), 400)


class Reminder(unittest.TestCase):
    def test_the_second_reminder_comes_after_two_weeks(self) -> None:
        self.assertEqual(reminder(date(2026, 5, 4), date(2026, 5, 17)), "reminder")
        self.assertEqual(reminder(date(2026, 5, 4), date(2026, 5, 18)), "second reminder")


if __name__ == "__main__":
    unittest.main()
