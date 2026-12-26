"""Tests for the opening-hours rule (07:00-24:00, cycle + start window must fit)."""
import unittest
from datetime import timedelta

from helpers import SystemTestCase, at
from laundry import LaundryError
from laundry.opening_hours import fits_opening_hours, latest_start


class TestRule(unittest.TestCase):

    def test_fits_opening_hours(self):
        self.assertTrue(fits_opening_hours(at(7, 0), 70))
        self.assertFalse(fits_opening_hours(at(6, 55), 30))
        self.assertTrue(fits_opening_hours(at(22, 50), 70))    # ends exactly 24:00
        self.assertFalse(fits_opening_hours(at(22, 51), 70))
        self.assertEqual(latest_start(at(0, 0).date(), 70), at(22, 50))


class TestBookingsRespectOpeningHours(SystemTestCase):

    def test_latest_allowed_start_depends_on_program(self):
        self.system.make_reservation("S001", "W1", "Cotton", at(22, 50))       # 60 + 10 -> 24:00
        self.system.make_reservation("S002", "W2", "Quick Wash", at(23, 20))   # 30 + 10 -> 24:00

    def test_too_late_or_too_early_is_refused_with_clear_message(self):
        with self.assertRaisesRegex(LaundryError, "allowed start times are 07:00 to 22:50"):
            self.system.make_reservation("S001", "W1", "Cotton", at(22, 55))
        with self.assertRaisesRegex(LaundryError, "open 07:00-24:00"):
            self.system.make_reservation("S001", "W1", "Cotton", at(6, 45, day=10))

    def test_free_slots_stop_before_closing(self):
        slots = self.system.reservations.find_free_slots("washer", "Cotton", at(22, 0), at(23, 59))
        starts = {s["start_time"] for s in slots}
        self.assertIn(at(22, 45), starts)
        self.assertNotIn(at(23, 0), starts)
        for slot in slots:
            end = slot["start_time"] + timedelta(minutes=slot["duration_minutes"] + 10)
            self.assertLessEqual(end, at(0, 0, day=10))

    def test_queue_waits_until_the_room_opens(self):
        self.system.advance_time(5 * 60)                       # Wed 23:00
        self.system.join_queue("S002", "washer", "Cotton")     # cannot finish before midnight
        self.assertTrue(self.system.queue.is_waiting("S002", "washer"))
        self.system.advance_time(8 * 60)                       # Thu 07:00
        assigned = self.queue_reservation_of("S002")
        self.assertEqual(assigned.start_time, at(7, 0, day=10))

    def test_recommendations_never_end_after_closing(self):
        self.use_shared_predictor()
        recs = self.system.recommend_slots("S002", "washer", "Cotton", hours_ahead=30)["recommendations"]
        for rec in recs:
            self.assertTrue(fits_opening_hours(rec["start_time"], rec["duration_minutes"] + 10))


if __name__ == "__main__":
    unittest.main()
