"""Tests for FairAccessPolicy: weekly limits per type and the open-booking limit."""
import unittest

from helpers import SystemTestCase, at
from laundry import LaundryError


class TestCounting(SystemTestCase):

    def setUp(self):
        super().setUp()
        self.policy = self.system.policy
        self.all = self.system.reservations.all()

    def test_uses_are_counted_per_type(self):
        self.assertEqual(self.policy.count_weekly_uses("S008", "washer", self.all), 3)
        self.assertEqual(self.policy.count_weekly_uses("S008", "dryer", self.all), 1)

    def test_no_show_counts_early_cancellation_does_not(self):
        self.assertEqual(self.policy.count_weekly_uses("S006", "washer", self.all), 1)  # no-show
        self.assertEqual(self.policy.count_weekly_uses("S002", "dryer", self.all), 0)   # early cancel

    def test_next_week_is_counted_separately(self):
        self.assertEqual(self.policy.count_weekly_uses("S008", "washer", self.all,
                                                       moment=at(8, 0, day=14)), 0)

    def test_usage_summary(self):
        summary = self.system.usage_summary("S008")
        self.assertEqual(summary["washer"], {"used": 3, "limit": 3, "remaining": 0})
        self.assertEqual(summary["dryer"], {"used": 1, "limit": 3, "remaining": 2})


class TestRules(SystemTestCase):

    def test_weekly_limit_blocks_booking(self):
        with self.assertRaisesRegex(LaundryError, "3 of 3 weekly washer uses"):
            self.system.make_reservation("S008", "W1", "Cotton", at(20, 0))

    def test_limits_are_separate_for_dryers(self):
        r = self.system.make_reservation("S008", "D1", "Normal Heat", at(20, 0))
        self.assertEqual(r.appliance_type, "dryer")

    def test_next_week_booking_allowed(self):
        r = self.system.make_reservation("S008", "W1", "Cotton", at(8, 0, day=14))
        self.assertEqual(r.start_time, at(8, 0, day=14))

    def test_limits_configurable_per_type(self):
        self.system.set_weekly_limit("A001", "washer", 5)
        self.assertEqual(self.system.settings["weekly_limits"], {"washer": 5, "dryer": 3})
        self.system.make_reservation("S008", "W1", "Cotton", at(20, 0))  # now allowed
        # and the change survives a restart
        self.assertEqual(self.restart().settings["weekly_limits"]["washer"], 5)

    def test_only_one_open_booking_per_type(self):
        self.system.make_reservation("S001", "W1", "Cotton", at(18, 30))
        with self.assertRaisesRegex(LaundryError, "already has an upcoming"):
            self.system.make_reservation("S001", "W3", "Quick Wash", at(20, 0))
        self.system.make_reservation("S001", "D1", "Normal Heat", at(20, 0))  # dryer is fine

    def test_completed_use_counts_so_limit_cannot_be_bypassed(self):
        self.system.set_weekly_limit("A001", "washer", 1)
        r = self.system.make_reservation("S001", "W1", "Quick Wash", at(18, 0))
        self.system.start_reservation("S001", r.reservation_id)
        self.system.advance_time(30)
        with self.assertRaisesRegex(LaundryError, "1 of 1"):
            self.system.make_reservation("S001", "W1", "Quick Wash", at(19, 0))

    def test_no_show_uses_up_the_limit(self):
        self.system.set_weekly_limit("A001", "washer", 1)
        self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        self.system.advance_time(10)  # no-show
        with self.assertRaises(LaundryError):
            self.system.make_reservation("S001", "W1", "Cotton", at(19, 0))

    def test_early_cancellation_gives_the_use_back(self):
        self.system.set_weekly_limit("A001", "washer", 1)
        r = self.system.make_reservation("S001", "W1", "Cotton", at(19, 0))
        self.system.cancel_reservation("S001", r.reservation_id)
        self.system.make_reservation("S001", "W1", "Cotton", at(20, 0))  # allowed again

    def test_admin_cannot_book(self):
        with self.assertRaisesRegex(LaundryError, "only students"):
            self.system.make_reservation("A001", "W1", "Cotton", at(18, 30))

    def test_invalid_limit_rejected(self):
        with self.assertRaises(LaundryError):
            self.system.set_weekly_limit("A001", "washer", 0)
        with self.assertRaises(LaundryError):
            self.system.set_weekly_limit("S001", "washer", 10)  # students may not
        self.assertEqual(self.system.settings["weekly_limits"]["washer"], 3)


if __name__ == "__main__":
    unittest.main()
