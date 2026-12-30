import unittest
from datetime import date

from billing.invoices import late_fee, reminder


class AnyTwoDates(unittest.TestCase):
    def test_a_leap_year_has_a_day_more(self) -> None:
        # 8 days: from 30 December of a leap year to 7 January.
        self.assertEqual(late_fee(20000, date(2028, 12, 30), date(2029, 1, 7)), 400)

    def test_more_than_a_year_late(self) -> None:
        self.assertEqual(late_fee(20000, date(2025, 3, 2), date(2026, 3, 8)), 10600)
        self.assertEqual(late_fee(20000, date(2024, 12, 28), date(2026, 1, 3)), 10600)

    def test_paid_in_the_year_before_it_was_due(self) -> None:
        self.assertEqual(late_fee(20000, date(2027, 1, 4), date(2026, 12, 28)), 0)

    def test_the_reminder_after_new_year(self) -> None:
        self.assertEqual(reminder(date(2026, 12, 20), date(2027, 1, 20)), "last reminder")
