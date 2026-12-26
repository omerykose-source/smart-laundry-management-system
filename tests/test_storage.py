"""Tests for DataStorage and for the consistency of the seed data.

Every test uses a TEMPORARY data folder, so the real data/ folder is never touched.
"""
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from laundry import (ApplianceStatus, CancelReason, DataStorage, DryerMachine, LaundryError,
                     ReservationStatus, Student, WashingMachine)

SEED_DIR = Path(__file__).resolve().parent.parent / "data" / "seed"


class StorageTestCase(unittest.TestCase):

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.storage = DataStorage(self.temp_dir / "data", seed_dir=SEED_DIR)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def restart(self):
        """Simulate closing and reopening the application."""
        return DataStorage(self.temp_dir / "data", seed_dir=SEED_DIR)


class TestLoading(StorageTestCase):

    def test_first_run_copies_seed_files(self):
        for seed_file in SEED_DIR.iterdir():
            self.assertTrue((self.storage.data_dir / seed_file.name).exists(), seed_file.name)

    def test_load_users_builds_subclasses(self):
        users = self.storage.load_users()
        self.assertEqual(len(users), 9)
        self.assertIsInstance(users["S001"], Student)
        self.assertEqual(users["A001"].get_role(), "Admin")
        self.assertEqual(users["S003"].name, "Elif Şahin")  # Turkish characters survive

    def test_load_appliances_builds_subclasses(self):
        appliances = self.storage.load_appliances()
        self.assertEqual(sum(isinstance(a, WashingMachine) for a in appliances.values()), 4)
        self.assertEqual(sum(isinstance(a, DryerMachine) for a in appliances.values()), 3)
        self.assertTrue(appliances["W4"].is_under_maintenance())

    def test_load_reservations_from_both_files(self):
        reservations = self.storage.load_reservations()
        self.assertEqual(len(reservations), 11)
        cancelled = [r for r in reservations if r.status == ReservationStatus.CANCELLED]
        self.assertEqual(len(cancelled), 2)

    def test_settings_and_clock(self):
        settings = self.storage.load_settings()
        self.assertEqual(settings["weekly_limits"], {"washer": 3, "dryer": 3})
        clock = self.storage.load_clock(settings)
        self.assertEqual(clock.now, datetime(2026, 12, 9, 18, 0))


class TestSavingAndRestart(StorageTestCase):

    def test_appliance_change_survives_restart(self):
        appliances = self.storage.load_appliances()
        appliances["W1"].set_maintenance(True)
        self.storage.save_appliances(appliances)

        reloaded = self.restart().load_appliances()
        self.assertEqual(reloaded["W1"].status, ApplianceStatus.MAINTENANCE)
        self.assertEqual(reloaded["W3"].spin_speed_rpm, 1400)  # subclass field kept

    def test_cancelled_reservation_moves_to_history_file(self):
        reservations = self.storage.load_reservations()
        r0009 = next(r for r in reservations if r.reservation_id == "R0009")
        r0009.cancel(datetime(2026, 12, 9, 18, 5), CancelReason.STUDENT)
        self.storage.save_reservations(reservations)

        cancelled_ids = [row["reservation_id"] for row in self.storage.read_csv("cancelled_reservations.csv")]
        active_ids = [row["reservation_id"] for row in self.storage.read_csv("reservations.csv")]
        self.assertIn("R0009", cancelled_ids)
        self.assertNotIn("R0009", active_ids)
        self.assertEqual(len(self.restart().load_reservations()), 11)  # nothing lost

    def test_clock_survives_restart(self):
        settings = self.storage.load_settings()
        clock = self.storage.load_clock(settings)
        clock.advance(25)
        self.storage.save_clock(clock)
        self.assertEqual(self.restart().load_clock(settings).now, datetime(2026, 12, 9, 18, 25))

    def test_no_temporary_files_left_behind(self):
        self.storage.save_users(self.storage.load_users())
        self.storage.save_reservations(self.storage.load_reservations())
        self.assertEqual(list(self.storage.data_dir.glob("*.tmp")), [])

    def test_reset_restores_seed_and_removes_clock_state(self):
        appliances = self.storage.load_appliances()
        appliances["W1"].set_maintenance(True)
        self.storage.save_appliances(appliances)
        settings = self.storage.load_settings()
        clock = self.storage.load_clock(settings)
        clock.advance(60)
        self.storage.save_clock(clock)

        self.storage.reset_to_seed()
        self.assertTrue(self.storage.load_appliances()["W1"].is_available())
        self.assertEqual(self.storage.load_clock(settings).now, datetime(2026, 12, 9, 18, 0))


class TestSettingsValidation(StorageTestCase):

    def test_missing_values_use_defaults(self):
        self.storage.write_json("settings.json", {"weekly_limits": {"washer": 5}})
        settings = self.storage.load_settings()
        self.assertEqual(settings["weekly_limits"], {"washer": 5, "dryer": 3})
        self.assertEqual(settings["no_show_grace_minutes"], 10)

    def test_invalid_settings_rejected(self):
        settings = self.storage.load_settings()
        settings["weekly_limits"]["dryer"] = 0
        with self.assertRaises(LaundryError):
            self.storage.save_settings(settings)


class TestSeedDataConsistency(StorageTestCase):
    """The demo data must obey the system's own rules."""

    def setUp(self):
        super().setUp()
        self.users = self.storage.load_users()
        self.appliances = self.storage.load_appliances()
        self.reservations = self.storage.load_reservations()

    def test_references_exist(self):
        for r in self.reservations:
            self.assertIsInstance(self.users[r.student_id], Student)
            appliance = self.appliances[r.appliance_id]
            self.assertEqual(appliance.appliance_type, r.appliance_type)
            appliance.get_base_duration(r.program)  # raises if the program is invalid

    def test_durations_match_appliance_rules(self):
        for r in self.reservations:
            appliance = self.appliances[r.appliance_id]
            self.assertIn(r.duration_minutes,
                          (appliance.calculate_cycle_duration(r.program, heavy_load=False),
                           appliance.calculate_cycle_duration(r.program, heavy_load=True)),
                          r.reservation_id)

    def test_no_overlapping_open_bookings(self):
        open_bookings = [r for r in self.reservations if r.is_open()]
        for i, a in enumerate(open_bookings):
            for b in open_bookings[i + 1:]:
                if a.appliance_id == b.appliance_id:
                    self.assertFalse(a.overlaps(b.start_time, b.end_time))

    def test_appliance_status_matches_reservations(self):
        active = {r.appliance_id: r.reservation_id for r in self.reservations
                  if r.status == ReservationStatus.ACTIVE}
        for appliance in self.appliances.values():
            if appliance.appliance_id in active:
                self.assertTrue(appliance.is_in_use())
                self.assertEqual(appliance.current_reservation_id, active[appliance.appliance_id])
            else:
                self.assertFalse(appliance.is_in_use())

    def test_selin_has_reached_washer_limit(self):
        """Demo fact: S008 already used 3 washes this week."""
        uses = [r for r in self.reservations if r.student_id == "S008"
                and r.appliance_type == "washer" and r.counts_toward_weekly_limit()]
        self.assertEqual(len(uses), 3)


if __name__ == "__main__":
    unittest.main()
