"""Tests for LaundrySystem: time skipping, restart/recovery, admin actions."""
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import SEED_DIR, SystemTestCase, at
from laundry import CancelReason, DataStorage, LaundryError, LaundrySystem, ReservationStatus


class TestTimeSkipping(SystemTestCase):

    def test_30_minute_jump_processes_every_event_in_order(self):
        self.occupy_free_washers()
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.join_queue("S003", "washer", "Cotton")

        new_messages = self.system.advance_time(30)          # 18:00 -> 18:30

        self.assertEqual(self.system.now, at(18, 30))
        # 18:10 Ayşe no-show -> W1 to Mehmet
        self.assertEqual(self.ayse_res.cancelled_at, at(18, 10))
        mehmet = self.queue_reservation_of("S002")
        self.assertEqual((mehmet.start_time, mehmet.cancelled_at), (at(18, 10), at(18, 20)))
        # 18:20 Mehmet no-show -> W1 to Elif; 18:30 Elif no-show
        elif_ = self.queue_reservation_of("S003")
        self.assertEqual((elif_.start_time, elif_.cancelled_at), (at(18, 20), at(18, 30)))
        # 18:22 Deniz's cycle finishes, 18:30 Zeynep's cycle finishes
        self.assertEqual(self.system.reservations.get("R0008").actual_end, at(18, 22))
        self.assertEqual(self.zeynep_res.actual_end, at(18, 30))
        for machine in ("W1", "W2", "W3"):
            self.assertTrue(self.system.get_appliance(machine).is_available(), machine)
        # messages are returned in chronological order
        times = [n.created_at for n in new_messages]
        self.assertEqual(times, sorted(times))
        self.assertEqual(times[0], at(18, 10))

    def test_one_big_jump_equals_many_small_steps(self):
        other_dir = Path(tempfile.mkdtemp())
        try:
            other = LaundrySystem(other_dir / "data", seed_dir=SEED_DIR)
            for system in (self.system, other):
                system.make_reservation("S001", "W1", "Cotton", at(18, 0))
                system.join_queue("S002", "washer", "Cotton")
            self.system.advance_time(90)
            for _ in range(90):
                other.advance_time(1)
            self.assertEqual([r.to_dict() for r in self.system.reservations.all()],
                             [r.to_dict() for r in other.reservations.all()])
        finally:
            shutil.rmtree(other_dir, ignore_errors=True)

    def test_invalid_advance_values(self):
        for bad in (0, -5, 1.5, "10", 24 * 60 + 1):
            with self.assertRaises(LaundryError):
                self.system.advance_time(bad)
        self.assertEqual(self.system.now, at(18, 0))


class TestRestartAndRecovery(SystemTestCase):

    def snapshot(self, system):
        return {
            "now": system.now,
            "reservations": [r.to_dict() for r in system.reservations.all()],
            "queue": system.queue.to_dict(),
            "history": system.queue.history_rows(),
            "appliances": [a.to_dict() for a in system.appliances()],
            "notifications": system.notifications.to_list(),
            "settings": system.settings,
        }

    def test_seed_data_needs_no_repairs(self):
        self.assertEqual(self.system.recovery_log, [])

    def test_complete_state_survives_restart(self):
        self.occupy_free_washers()
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.join_queue("S003", "washer", "Cotton")
        self.system.advance_time(12)
        restarted = self.restart()
        self.assertEqual(self.snapshot(restarted), self.snapshot(self.system))
        self.assertEqual(restarted.recovery_log, [])

    def test_simulation_continues_after_restart(self):
        r = self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        self.system.start_reservation("S001", r.reservation_id)
        self.system.advance_time(20)
        restarted = self.restart()
        self.assertTrue(restarted.get_appliance("W1").is_in_use())
        restarted.advance_time(40)
        self.assertEqual(restarted.reservations.get(r.reservation_id).status,
                         ReservationStatus.COMPLETED)
        self.assertTrue(restarted.get_appliance("W1").is_available())

    def test_wrong_appliance_status_is_repaired(self):
        storage = DataStorage(self.data_dir, seed_dir=SEED_DIR)
        data = storage.read_json("appliances.json")
        data[2]["status"], data[2]["current_reservation_id"] = "Available", None   # W3
        data[0]["status"] = "In Use"                                               # W1
        storage.write_json("appliances.json", data)

        restarted = self.restart()
        self.assertTrue(restarted.get_appliance("W3").is_in_use())
        self.assertEqual(restarted.get_appliance("W3").current_reservation_id, "R0008")
        self.assertTrue(restarted.get_appliance("W1").is_available())
        self.assertEqual(len(restarted.recovery_log), 2)
        self.assertEqual(storage.read_json("appliances.json")[2]["status"], "In Use")  # saved

    def test_invalid_queue_entries_are_removed(self):
        self.occupy_free_washers()
        storage = DataStorage(self.data_dir, seed_dir=SEED_DIR)
        entry = {"student_id": "S002", "appliance_type": "washer", "program": "Cotton",
                 "heavy_load": False, "joined_at": "2026-12-09 18:00"}
        ghost = dict(entry, student_id="S999")
        storage.write_json("queue.json", {"washer": [ghost, entry, entry], "dryer": []})

        restarted = self.restart()
        self.assertEqual([e.student_id for e in restarted.queue.entries("washer")], ["S002"])
        self.assertEqual(len(restarted.recovery_log), 2)

    def test_broken_reference_gives_clear_error(self):
        storage = DataStorage(self.data_dir, seed_dir=SEED_DIR)
        rows = storage.read_csv("reservations.csv")
        rows[0]["student_id"] = "S999"
        storage.write_csv("reservations.csv", rows, list(rows[0]))
        with self.assertRaisesRegex(LaundryError, "Reset simulation"):
            self.restart()

    def test_reset_restores_seed(self):
        self.occupy_free_washers()
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.advance_time(30)
        self.system.reset_simulation()
        self.assertEqual(self.system.now, at(18, 0))
        self.assertEqual(len(self.system.reservations.all()), 11)
        self.assertEqual(self.system.queue.entries("washer"), [])
        self.assertTrue(self.system.get_appliance("W1").is_available())
        self.assertEqual(self.system.notifications.to_list(), [])


class TestAdminActions(SystemTestCase):

    def test_maintenance_cancels_upcoming_bookings(self):
        r = self.system.make_reservation("S001", "W1", "Cotton", at(19, 0))
        self.system.set_maintenance("A001", "W1", True)
        self.assertTrue(self.system.get_appliance("W1").is_under_maintenance())
        self.assertEqual(r.cancel_reason, CancelReason.ADMIN)
        self.assertFalse(r.counts_toward_weekly_limit())
        self.assertIn("maintenance", self.messages_for("S001")[0])
        self.system.set_maintenance("A001", "W1", False)
        self.assertTrue(self.system.get_appliance("W1").is_available())

    def test_maintenance_rules(self):
        with self.assertRaisesRegex(LaundryError, "administrators"):
            self.system.set_maintenance("S001", "W1", True)
        with self.assertRaisesRegex(LaundryError, "running a cycle"):
            self.system.set_maintenance("A001", "W3", True)
        with self.assertRaisesRegex(LaundryError, "already under maintenance"):
            self.system.set_maintenance("A001", "W4", True)
        with self.assertRaisesRegex(LaundryError, "not under maintenance"):
            self.system.set_maintenance("A001", "W1", False)


if __name__ == "__main__":
    unittest.main()
