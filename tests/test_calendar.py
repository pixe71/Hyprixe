"""Calendar date formatting, month navigation, geometry and command entry."""

from datetime import date
import subprocess
import sys
import unittest
from unittest.mock import patch

from support import ROOT

sys.path.insert(0, str(ROOT / 'common/local/share/hyprixe/calendar'))
from calendar_dates import full_date, panel_size, shift_month


class CalendarTests(unittest.TestCase):
    def test_move_across_months_and_years(self):
        self.assertEqual(shift_month(2024, 12, 1), date(2025, 1, 1))
        self.assertEqual(shift_month(2025, 1, -1), date(2024, 12, 1))
        self.assertEqual(shift_month(2024, 2, 12), date(2025, 2, 1))
        self.assertEqual(shift_month(2024, 2, -12), date(2023, 2, 1))
        self.assertEqual(shift_month(1, 1, -1), date(1, 1, 1))
        self.assertEqual(shift_month(9999, 12, 12), date(9999, 12, 1))

    def test_full_date_uses_locale_order_and_a_complete_year(self):
        for pattern, expected in (('%m/%d/%y', 'Thursday, 02/29/2024'),
                                  ('%d.%m.%Y', 'Thursday, 29.02.2024')):
            with self.subTest(pattern=pattern), patch('calendar_dates.locale.nl_langinfo', return_value=pattern):
                self.assertEqual(full_date(date(2024, 2, 29)), expected)

    def test_fit_uses_logical_resolution(self):
        self.assertEqual(panel_size(1920, 1080), (348, 404))
        self.assertEqual(panel_size(426, 240), (348, 150))
        self.assertEqual(panel_size(280, 180), (260, 90))

    def test_command_help(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'common/local/bin/hyprixe-calendar'), '--help'],
                                check=True, capture_output=True, text=True, timeout=10)
        self.assertIn('hyprixe-calendar', result.stdout)
