"""Tests for the Reservation class (state changes, no-show rule, fairness counting)."""
import unittest
from datetime import datetime, timedelta

from laundry import CancelReason, LaundryError, Reservation, ReservationStatus

START = datetime(2026, 12, 9, 18, 30)
GRACE = 10


def make_reservation(**changes):
    """Helper that builds a standard 60-minute Cotton booking on W1."""
    values = dict(reservation_id="R0100", student_id="S001", appliance_id="W1",
                  appliance_type="washer", program="Cotton", start_time=START,
                  duration_minutes=60, created_at=datetime(2026, 12, 9, 18, 0))
    values.update(changes)
    return Reservation(**values)


def minutes(n):
    return timedelta(minutes=n)


class TestReservationLifeCycle(unittest.TestCase):

    def test_new_reservation_is_scheduled_and_open(self):
        r = make_reservation()
        self.assertEqual(r.status, ReservationStatus.SCHEDULED)
        self.assertTrue(r.is_open())
        self.assertEqual(r.end_time, START + minutes(60))

    def test_start_then_complete(self):
        r = make_reservation()
        r.start(START + minutes(4), GRACE)   # started 4 minutes late
        self.assertEqual(r.status, ReservationStatus.ACTIVE)
        self.assertEqual(r.end_time, START + minutes(64))  # end shifts with the late start
        self.assertFalse(r.is_cycle_finished(START + minutes(63)))
        self.assertTrue(r.is_cycle_finished(START + minutes(64)))
        r.complete(START + minutes(64))
        self.assertEqual(r.status, ReservationStatus.COMPLETED)
        self.assertFalse(r.is_open())

    def test_cannot_start_outside_window(self):
        r = make_reservation()
        with self.assertRaises(LaundryError):
            r.start(START - minutes(1), GRACE)   # too early
        with self.assertRaises(LaundryError):
            r.start(START + minutes(10), GRACE)  # deadline reached

    def test_cannot_complete_before_end(self):
        r = make_reservation()
        r.start(START, GRACE)
        with self.assertRaises(LaundryError):
            r.complete(START + minutes(30))

    def test_cannot_cancel_after_starting(self):
        r = make_reservation()
        r.start(START, GRACE)
        with self.assertRaises(LaundryError):
            r.cancel(START + minutes(5), CancelReason.STUDENT)


class TestNoShowRule(unittest.TestCase):

    def test_no_show_exactly_after_grace_period(self):
        r = make_reservation()
        self.assertFalse(r.is_no_show(START + minutes(9), GRACE))
        self.assertTrue(r.is_no_show(START + minutes(10), GRACE))

    def test_started_reservation_is_never_a_no_show(self):
        r = make_reservation()
        r.start(START + minutes(2), GRACE)
        self.assertFalse(r.is_no_show(START + minutes(30), GRACE))


class TestOverlap(unittest.TestCase):

    def test_overlap_rules(self):
        r = make_reservation()  # 18:30 - 19:30
        self.assertTrue(r.overlaps(START + minutes(30), START + minutes(90)))   # 19:00-20:00
        self.assertTrue(r.overlaps(START - minutes(30), START + minutes(1)))    # 18:00-18:31
        self.assertFalse(r.overlaps(START + minutes(60), START + minutes(120))) # touches end
        self.assertFalse(r.overlaps(START - minutes(60), START))                # touches start


class TestWeeklyLimitCounting(unittest.TestCase):

    def test_open_and_completed_count(self):
        r = make_reservation()
        self.assertTrue(r.counts_toward_weekly_limit())
        r.start(START, GRACE)
        r.complete(START + minutes(60))
        self.assertTrue(r.counts_toward_weekly_limit())

    def test_no_show_counts(self):
        r = make_reservation()
        r.cancel(START + minutes(10), CancelReason.NO_SHOW)
        self.assertTrue(r.counts_toward_weekly_limit())

    def test_early_student_cancellation_does_not_count(self):
        r = make_reservation()
        r.cancel(START - minutes(20), CancelReason.STUDENT)
        self.assertFalse(r.counts_toward_weekly_limit())

    def test_late_student_cancellation_counts(self):
        """Cancelling after the start time cannot be used to dodge the no-show rule."""
        r = make_reservation()
        r.cancel(START + minutes(5), CancelReason.STUDENT)
        self.assertTrue(r.counts_toward_weekly_limit())

    def test_admin_cancellation_does_not_count(self):
        r = make_reservation()
        r.cancel(START + minutes(5), CancelReason.ADMIN)
        self.assertFalse(r.counts_toward_weekly_limit())


class TestValidationAndSaving(unittest.TestCase):

    def test_invalid_values(self):
        with self.assertRaises(LaundryError):
            make_reservation(duration_minutes=0)
        with self.assertRaises(LaundryError):
            make_reservation(status="Lost")
        with self.assertRaises(LaundryError):
            make_reservation(status=ReservationStatus.CANCELLED)  # no reason given

    def test_csv_round_trip(self):
        r = make_reservation()
        r.start(START + minutes(3), GRACE)
        row = {key: str(value) for key, value in r.to_dict().items()}  # CSV gives strings
        copy = Reservation.from_dict(row)
        self.assertEqual(copy.to_dict(), r.to_dict())
        self.assertEqual(set(row), set(Reservation.CSV_COLUMNS))


if __name__ == "__main__":
    unittest.main()
