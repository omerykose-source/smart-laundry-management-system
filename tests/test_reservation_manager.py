"""Tests for ReservationManager: validation, conflicts, life cycle, no-shows."""
import unittest

from helpers import SystemTestCase, at
from laundry import ApplianceStatus, CancelReason, LaundryError, ReservationStatus


class TestBookingValidation(SystemTestCase):

    def test_successful_booking(self):
        r = self.system.make_reservation("S001", "W1", "Cotton", at(18, 30))
        self.assertEqual(r.reservation_id, "R0012")
        self.assertEqual(r.duration_minutes, 60)
        self.assertEqual(r.status, ReservationStatus.SCHEDULED)
        self.assertEqual(r.source, "manual")
        self.assertIn("confirmed", self.messages_for("S001")[0])

    def test_overlap_rejected_including_late_start_buffer(self):
        # Ayşe: W1 18:30, 60 min + 10 min start window -> blocked until 19:40
        self.system.make_reservation("S001", "W1", "Cotton", at(18, 30))
        for start in (at(18, 0), at(19, 0), at(19, 35)):
            with self.assertRaisesRegex(LaundryError, "Washer 1 is already booked"):
                self.system.make_reservation("S002", "W1", "Quick Wash", start)
        self.system.make_reservation("S002", "W1", "Quick Wash", at(19, 40))  # just fits

    def test_same_time_on_another_machine_is_fine(self):
        self.system.make_reservation("S001", "W1", "Cotton", at(18, 30))
        self.system.make_reservation("S002", "W3", "Cotton", at(18, 30))

    def test_running_cycle_blocks_machine_until_it_ends(self):
        with self.assertRaises(LaundryError):
            self.system.make_reservation("S001", "W3", "Quick Wash", at(18, 0))
        self.system.make_reservation("S001", "W3", "Quick Wash", at(18, 22))

    def test_time_limits(self):
        self.system.advance_time(5)
        with self.assertRaisesRegex(LaundryError, "in the past"):
            self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        with self.assertRaisesRegex(LaundryError, "7 days in advance"):
            self.system.make_reservation("S001", "W1", "Cotton", at(19, 0, day=17))

    def test_invalid_machine_program_and_user(self):
        with self.assertRaisesRegex(LaundryError, "maintenance"):
            self.system.make_reservation("S001", "W4", "Cotton", at(18, 30))
        with self.assertRaisesRegex(LaundryError, "not a program"):
            self.system.make_reservation("S001", "W1", "High Heat", at(18, 30))
        with self.assertRaisesRegex(LaundryError, "Unknown appliance"):
            self.system.make_reservation("S001", "W9", "Cotton", at(18, 30))
        with self.assertRaisesRegex(LaundryError, "Unknown user"):
            self.system.make_reservation("S999", "W1", "Cotton", at(18, 30))

    def test_failed_booking_changes_nothing(self):
        before = len(self.system.reservations.all())
        with self.assertRaises(LaundryError):
            self.system.make_reservation("S008", "W1", "Cotton", at(18, 30))
        self.assertEqual(len(self.system.reservations.all()), before)

    def test_duration_comes_from_the_appliance_subclass(self):
        self.assertEqual(self.system.make_reservation(
            "S001", "W1", "Cotton", at(18, 30), heavy_load=True).duration_minutes, 70)
        self.assertEqual(self.system.make_reservation(
            "S001", "D3", "Normal Heat", at(18, 30), heavy_load=True).duration_minutes, 70)
        self.assertEqual(self.system.make_reservation(
            "S002", "D1", "Normal Heat", at(18, 30), heavy_load=True).duration_minutes, 65)


class TestLifeCycle(SystemTestCase):

    def test_appliance_status_follows_reservation(self):
        r = self.system.make_reservation("S001", "W1", "Cotton", at(18, 30))
        w1 = self.system.get_appliance("W1")
        self.assertEqual(w1.status, ApplianceStatus.AVAILABLE)   # 30 min before start
        self.system.advance_time(15)                              # 18:15 = 15 min before
        self.assertEqual(w1.status, ApplianceStatus.RESERVED)
        self.assertEqual(w1.current_reservation_id, r.reservation_id)
        self.system.advance_time(15)
        self.system.start_reservation("S001", r.reservation_id)
        self.assertEqual(w1.status, ApplianceStatus.IN_USE)
        self.system.advance_time(59)                              # 19:29
        self.assertEqual(w1.status, ApplianceStatus.IN_USE)
        self.system.advance_time(1)                               # 19:30
        self.assertEqual(w1.status, ApplianceStatus.AVAILABLE)
        self.assertEqual(r.status, ReservationStatus.COMPLETED)
        self.assertEqual(r.actual_end, at(19, 30))
        self.assertIn("ready", self.messages_for("S001")[0])

    def test_start_window_and_ownership(self):
        r = self.system.make_reservation("S001", "W1", "Cotton", at(18, 30))
        with self.assertRaisesRegex(LaundryError, "between 18:30 and 18:40"):
            self.system.start_reservation("S001", r.reservation_id)
        self.system.advance_time(30)
        with self.assertRaisesRegex(LaundryError, "your own"):
            self.system.start_reservation("S002", r.reservation_id)

    def test_late_start_shifts_the_end_time(self):
        r = self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        self.system.advance_time(7)
        self.system.start_reservation("S001", r.reservation_id)
        self.system.advance_time(60)
        self.assertEqual(r.status, ReservationStatus.COMPLETED)
        self.assertEqual(r.actual_end, at(19, 7))

    def test_no_show_exactly_when_grace_period_expires(self):
        r = self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        self.system.advance_time(9)                               # 18:09
        self.assertEqual(r.status, ReservationStatus.SCHEDULED)
        self.assertEqual(self.system.get_appliance("W1").status, ApplianceStatus.RESERVED)
        self.system.advance_time(1)                               # 18:10
        self.assertEqual(r.status, ReservationStatus.CANCELLED)
        self.assertEqual(r.cancel_reason, CancelReason.NO_SHOW)
        self.assertEqual(r.cancelled_at, at(18, 10))
        self.assertTrue(self.system.get_appliance("W1").is_available())
        self.assertIn("no-show", self.messages_for("S001")[0])
        self.assertIn("No-show", self.messages_for("A001")[0])

    def test_student_cancellation_early_and_late(self):
        early = self.system.make_reservation("S001", "W1", "Cotton", at(18, 30))
        self.system.cancel_reservation("S001", early.reservation_id)
        self.assertFalse(early.counts_toward_weekly_limit())
        self.assertIn("does not count", self.messages_for("S001")[0])

        late = self.system.make_reservation("S002", "W2", "Quick Wash", at(18, 0))
        self.system.advance_time(5)
        self.system.cancel_reservation("S002", late.reservation_id)
        self.assertTrue(late.counts_toward_weekly_limit())
        self.assertIn("still counts", self.messages_for("S002")[0])

    def test_cancel_permissions(self):
        r = self.system.make_reservation("S001", "W1", "Cotton", at(18, 30))
        with self.assertRaisesRegex(LaundryError, "your own"):
            self.system.cancel_reservation("S002", r.reservation_id)
        self.system.cancel_reservation("A001", r.reservation_id)
        self.assertEqual(r.cancel_reason, CancelReason.ADMIN)
        self.assertIn("administration", self.messages_for("S001")[0])

    def test_running_reservation_cannot_be_cancelled(self):
        r = self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        self.system.start_reservation("S001", r.reservation_id)
        with self.assertRaises(LaundryError):
            self.system.cancel_reservation("S001", r.reservation_id)


class TestFreeSlots(SystemTestCase):

    def test_free_slots_respect_bookings(self):
        slots = self.system.reservations.find_free_slots("washer", "Cotton", at(18, 0), at(19, 0))
        pairs = {(s["start_time"], s["appliance_id"]) for s in slots}
        self.assertIn((at(18, 0), "W1"), pairs)
        self.assertNotIn((at(18, 15), "W3"), pairs)   # W3 runs until 18:22
        self.assertIn((at(18, 30), "W3"), pairs)
        self.assertFalse(any(a == "W2" for _, a in pairs))  # Can's 19:00 booking blocks W2
        self.assertFalse(any(a == "W4" for _, a in pairs))  # maintenance

        self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        slots = self.system.reservations.find_free_slots("washer", "Cotton", at(18, 0), at(19, 0))
        self.assertNotIn((at(18, 0), "W1"), {(s["start_time"], s["appliance_id"]) for s in slots})


if __name__ == "__main__":
    unittest.main()
