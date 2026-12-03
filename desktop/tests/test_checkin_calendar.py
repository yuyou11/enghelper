"""Check-in day boundary and calendar data tests (04:00 rollover)."""

from __future__ import annotations

import os
import unittest
from datetime import date, datetime

import helpers  # noqa: F401  - puts desktop/ on sys.path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:  # pragma: no cover - Qt is an optional test dependency
    QApplication = None

from enghelper.ui.checkin_calendar import CheckinCalendar, checkin_today


class CheckinDayTest(unittest.TestCase):
    def test_day_rolls_over_at_four(self):
        self.assertEqual(checkin_today(datetime(2026, 12, 2, 0, 0)), date(2026, 12, 1))
        self.assertEqual(checkin_today(datetime(2026, 12, 2, 3, 59, 59)), date(2026, 12, 1))
        self.assertEqual(checkin_today(datetime(2026, 12, 2, 4, 0)), date(2026, 12, 2))
        self.assertEqual(checkin_today(datetime(2026, 12, 2, 23, 59)), date(2026, 12, 2))

    def test_month_and_year_boundaries(self):
        self.assertEqual(checkin_today(datetime(2026, 12, 1, 1, 30)), date(2026, 11, 30))
        self.assertEqual(checkin_today(datetime(2027, 1, 1, 3, 0)), date(2026, 12, 31))


@unittest.skipUnless(QApplication, "PyQt6 is not installed")
class CheckinCalendarDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_perfect_days_are_tracked(self):
        calendar = CheckinCalendar()
        calendar.set_days(
            {
                "2026-12-01": {"count": 30, "perfect": True},
                "2026-11-30": {"count": 10, "perfect": False},
                "2026-11-29": 12,
            }
        )
        self.assertEqual(
            calendar.days, {"2026-12-01": 30, "2026-11-30": 10, "2026-11-29": 12}
        )
        self.assertEqual(calendar.perfect_days, {"2026-12-01"})


if __name__ == "__main__":
    unittest.main()
