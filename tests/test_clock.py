"""Tests for SimulationClock.  Run all tests with:  python -m unittest discover -s tests -v"""
import unittest
from datetime import datetime

from laundry import LaundryError, SimulationClock, format_time, parse_time

START = datetime(2026, 12, 9, 18, 0)  # Wednesday


class TestSimulationClock(unittest.TestCase):

    def setUp(self):
        self.clock = SimulationClock(START)

    def test_starts_at_start_time(self):
        self.assertEqual(self.clock.now, START)
        self.assertEqual(self.clock.elapsed_minutes, 0)

    def test_advance_moves_time_forward(self):
        self.clock.advance(5)
        self.clock.advance(10)
        self.clock.advance(30)
        self.assertEqual(self.clock.now, datetime(2026, 12, 9, 18, 45))
        self.assertEqual(self.clock.elapsed_minutes, 45)

    def test_advance_rejects_invalid_values(self):
        for bad in (0, -5, 2.5, "10", True):
            with self.assertRaises(LaundryError):
                self.clock.advance(bad)
        self.assertEqual(self.clock.now, START)  # nothing changed

    def test_reset(self):
        self.clock.advance(30)
        self.clock.reset()
        self.assertEqual(self.clock.now, START)

    def test_week_start_is_monday_midnight(self):
        self.assertEqual(self.clock.week_start(), datetime(2026, 12, 7, 0, 0))
        sunday_night = datetime(2026, 12, 13, 23, 59)
        self.assertEqual(self.clock.week_start(sunday_night), datetime(2026, 12, 7, 0, 0))

    def test_minutes_until(self):
        self.assertEqual(self.clock.minutes_until(datetime(2026, 12, 9, 18, 25)), 25)

    def test_save_and_load_round_trip(self):
        self.clock.advance(40)
        restored = SimulationClock.from_dict(self.clock.to_dict())
        self.assertEqual(restored.now, self.clock.now)
        self.assertEqual(restored.start_time, START)

    def test_time_text_format(self):
        self.assertEqual(format_time(START), "2026-12-09 18:00")
        self.assertEqual(parse_time("2026-12-09 18:00"), START)


if __name__ == "__main__":
    unittest.main()
