"""Tests for QueueManager: FCFS order, eligibility, assignment, wait estimates."""
import unittest

from helpers import SystemTestCase, at
from laundry import LaundryError, QueueOutcome, ReservationStatus


class TestQueue(SystemTestCase):

    def setUp(self):
        super().setUp()
        self.occupy_free_washers()   # no washer free until 18:22

    def test_join_when_all_machines_are_busy(self):
        self.system.join_queue("S002", "washer", "Cotton")
        self.assertEqual(self.system.queue.position("S002", "washer"), 1)
        self.assertIsNone(self.queue_reservation_of("S002"))
        self.assertIn("position #1", self.messages_for("S002")[0])
        self.assertIn("about 22 min", self.messages_for("S002")[0])

    def test_fcfs_positions_and_wait_estimates(self):
        for student in ("S002", "S003", "S006"):
            self.system.join_queue(student, "washer", "Cotton")
        rows = self.system.queue_status("washer")
        self.assertEqual([r["student_id"] for r in rows], ["S002", "S003", "S006"])
        # W3 free 18:22 -> S002; W2 free 18:30 -> S003; W1 free 19:00 -> S006
        self.assertEqual([r["estimated_wait_minutes"] for r in rows], [22, 30, 60])

    def test_duplicate_join_rejected(self):
        self.system.join_queue("S002", "washer", "Cotton")
        with self.assertRaisesRegex(LaundryError, "already in the washer queue"):
            self.system.join_queue("S002", "washer", "Eco")

    def test_ineligible_students_cannot_join(self):
        with self.assertRaisesRegex(LaundryError, "3 of 3"):
            self.system.join_queue("S008", "washer", "Cotton")       # weekly limit
        with self.assertRaisesRegex(LaundryError, "upcoming"):
            self.system.join_queue("S004", "washer", "Cotton")       # already has R0009
        with self.assertRaisesRegex(LaundryError, "only students"):
            self.system.join_queue("A001", "washer", "Cotton")       # admin

    def test_invalid_program_or_type(self):
        with self.assertRaisesRegex(LaundryError, "not a program"):
            self.system.join_queue("S002", "dryer", "Cotton")
        with self.assertRaisesRegex(LaundryError, "Unknown appliance type"):
            self.system.join_queue("S002", "iron", "Cotton")

    def test_separate_queues_and_instant_assignment(self):
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.join_queue("S002", "dryer", "Normal Heat")      # dryers are free
        dryer_res = self.queue_reservation_of("S002")
        self.assertEqual(dryer_res.appliance_id, "D1")
        self.assertEqual(dryer_res.start_time, at(18, 0))
        self.assertEqual(self.system.queue.entries("dryer"), [])
        self.assertEqual(self.system.queue.position("S002", "washer"), 1)  # still waiting

    def test_assignment_when_a_cycle_finishes(self):
        self.system.cancel_reservation("S001", self.ayse_res.reservation_id)  # keep W1 busy...
        elif_ = self.system.make_reservation("S003", "W1", "Eco", at(18, 0))  # ...by Elif,
        self.system.start_reservation("S003", elif_.reservation_id)           # who starts it
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.advance_time(22)                                           # W3 done at 18:22
        r = self.queue_reservation_of("S002")
        self.assertEqual((r.appliance_id, r.start_time, r.source), ("W3", at(18, 22), "queue"))
        self.assertEqual(self.system.get_appliance("W3").status, "Reserved")
        history = self.system.queue.history_rows()[-1]
        self.assertEqual((history["outcome"], history["wait_minutes"]), (QueueOutcome.ASSIGNED, "22"))

    def test_first_in_line_gets_the_machine(self):
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.join_queue("S003", "washer", "Cotton")
        self.system.advance_time(10)                  # Ayşe's no-show frees W1 at 18:10
        self.assertEqual(self.queue_reservation_of("S002").appliance_id, "W1")
        self.assertIsNone(self.queue_reservation_of("S003"))
        self.assertEqual(self.system.queue.position("S003", "washer"), 1)

    def test_queue_no_show_passes_machine_to_next_student(self):
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.join_queue("S003", "washer", "Cotton")
        self.system.advance_time(20)                  # 18:10 S002 gets W1, 18:20 S002 no-show
        s002 = self.queue_reservation_of("S002")
        self.assertEqual(s002.status, ReservationStatus.CANCELLED)
        self.assertTrue(s002.counts_toward_weekly_limit())
        s003 = self.queue_reservation_of("S003")
        self.assertEqual((s003.appliance_id, s003.start_time), ("W1", at(18, 20)))

    def test_student_who_becomes_ineligible_is_skipped(self):
        self.system.join_queue("S006", "washer", "Cotton")   # Emre: 1 use (a no-show)
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.set_weekly_limit("A001", "washer", 1)    # now Emre is over the limit
        self.assertFalse(self.system.queue.is_waiting("S006", "washer"))
        self.assertIn("removed from the washer queue", self.messages_for("S006")[0])
        self.assertEqual(self.system.queue.position("S002", "washer"), 1)
        self.system.advance_time(10)
        self.assertEqual(self.queue_reservation_of("S002").appliance_id, "W1")

    def test_leave_queue(self):
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.leave_queue("S002", "washer")
        self.assertFalse(self.system.queue.is_waiting("S002", "washer"))
        self.assertEqual(self.system.queue.history_rows()[-1]["outcome"], QueueOutcome.LEFT)
        with self.assertRaisesRegex(LaundryError, "not in the washer queue"):
            self.system.leave_queue("S002", "washer")

    def test_booking_a_machine_removes_student_from_that_queue(self):
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.make_reservation("S002", "W1", "Cotton", at(20, 0))
        self.assertFalse(self.system.queue.is_waiting("S002", "washer"))
        self.assertIn("booked W1 instead", self.messages_for("S002")[0])


class TestMaintenanceAndQueue(SystemTestCase):

    def test_machine_back_from_maintenance_serves_the_queue(self):
        self.occupy_free_washers()
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.set_maintenance("A001", "W4", False)
        self.assertEqual(self.queue_reservation_of("S002").appliance_id, "W4")

    def test_queue_closed_when_all_machines_are_in_maintenance(self):
        for dryer in ("D1", "D2", "D3"):
            self.system.set_maintenance("A001", dryer, True)
        with self.assertRaisesRegex(LaundryError, "queue is closed"):
            self.system.join_queue("S002", "dryer", "Normal Heat")


if __name__ == "__main__":
    unittest.main()
