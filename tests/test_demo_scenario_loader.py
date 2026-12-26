"""Step 7 backend tests: one-click demo scenario, the live-demo script, the
shared event log, overnight queue estimates and skipping unchanged file writes."""
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import SEED_DIR, SystemTestCase, at
from laundry import DataStorage, LaundryError


class TestDemoScenario(SystemTestCase):

    def setUp(self):
        super().setUp()
        self.steps = self.system.load_demo_scenario()

    def statuses(self, system=None):
        system = system or self.system
        return {a.appliance_id: a.status for a in system.appliances()}

    def test_starting_state(self):
        self.assertEqual(self.system.now, at(18, 0))
        self.assertEqual(self.statuses(), {
            "W1": "Reserved", "W2": "In Use", "W3": "In Use", "W4": "Under Maintenance",
            "D1": "In Use", "D2": "Available", "D3": "Available"})
        self.assertEqual([e.student_id for e in self.system.queue.entries("washer")], ["S003"])
        washer_uses = {s.user_id: self.system.usage_summary(s.user_id)["washer"]["used"]
                       for s in self.system.students()}
        self.assertEqual(washer_uses, {"S001": 0, "S002": 0, "S003": 1, "S004": 1,
                                       "S005": 2, "S006": 2, "S007": 1, "S008": 3})
        self.assertTrue(self.system.predictor.is_ready)          # history ready for the AI
        self.assertEqual(len(self.steps), 6)

    def test_contains_an_upcoming_no_show(self):
        emre = [r for r in self.system.reservations.open_reservations() if r.student_id == "S006"][0]
        self.assertEqual((emre.appliance_id, emre.start_time), ("W1", at(18, 0)))
        self.system.advance_time(10)
        self.assertEqual((emre.cancel_reason, emre.cancelled_at), ("No-show", at(18, 10)))

    def test_is_deterministic(self):
        first = ([r.to_dict() for r in self.system.reservations.all()], self.system.queue.to_dict())
        self.system.load_demo_scenario()
        second = ([r.to_dict() for r in self.system.reservations.all()], self.system.queue.to_dict())
        self.assertEqual(first, second)

    def test_replaces_whatever_happened_before(self):
        self.system.advance_time(30)
        self.system.make_reservation("S001", "D2", "High Heat", at(19, 0))
        self.system.load_demo_scenario()
        self.assertEqual(self.system.now, at(18, 0))
        self.assertEqual(max(r.reservation_id for r in self.system.reservations.all()), "R0014")
        self.assertEqual([e["title"] for e in self.system.simulation_log],
                         ["Demo scenario loaded: Wednesday evening rush"])

    def test_survives_a_restart(self):
        restarted = self.restart()
        self.assertEqual(self.statuses(restarted), self.statuses())
        self.assertEqual(restarted.queue.to_dict(), self.system.queue.to_dict())
        self.assertEqual(restarted.recovery_log, [])
        self.assertEqual(len(restarted.simulation_log), 1)

    def test_the_complete_live_demo_script(self):
        """Every step of DEMO_SCRIPT, with the expected result of each step."""
        s = self.system
        booked = s.make_reservation("S001", "W3", "Cotton", at(18, 45))              # 2. success
        with self.assertRaisesRegex(LaundryError, "3 of 3"):                          # 3. limit
            s.make_reservation("S008", "W1", "Cotton", at(20, 0))
        s.join_queue("S002", "washer", "Quick Wash")                                 # 4. queue
        self.assertEqual(s.queue.position("S002", "washer"), 2)

        s.advance_time(10)                                                           # 5. +10
        elif_res = self.queue_reservation_of("S003")
        self.assertEqual((elif_res.appliance_id, elif_res.start_time), ("W1", at(18, 10)))

        s.start_reservation("S003", elif_res.reservation_id)                         # 6. start
        events = s.advance_time(30)                                                  # 7. +30
        self.assertEqual(s.now, at(18, 40))
        self.assertEqual(elif_res.status, "Completed")
        mehmet = self.queue_reservation_of("S002")
        self.assertEqual((mehmet.appliance_id, mehmet.start_time), ("W1", at(18, 40)))
        self.assertEqual(booked.status, "Scheduled")                                 # no surprise no-show
        self.assertEqual({n.created_at for n in events}, {at(18, 22), at(18, 30), at(18, 40)})

        recs = s.recommend_slots("S007", "washer", "Cotton")["recommendations"]      # 8. AI
        self.assertEqual(recs[0]["crowding_level"], "Quiet")
        no_shows = s.reports.no_show_statistics().set_index("appliance_type")       # 9. admin
        self.assertEqual(no_shows.loc["washer", "no_shows"], 2)

    def test_consistency_after_the_demo(self):
        self.system.make_reservation("S001", "W3", "Cotton", at(18, 45))
        self.system.join_queue("S002", "washer", "Quick Wash")
        self.system.advance_time(40)
        open_list = self.system.reservations.open_reservations()
        for i, a in enumerate(open_list):
            for b in open_list[i + 1:]:
                if a.appliance_id == b.appliance_id:
                    self.assertFalse(a.overlaps(b.start_time, b.end_time))
        for appliance_type in ("washer", "dryer"):
            ids = [e.student_id for e in self.system.queue.entries(appliance_type)]
            self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(self.restart().recovery_log, [])


class TestSimulationLog(SystemTestCase):

    def test_jumps_are_logged_and_saved(self):
        self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        self.system.advance_time(10)
        entry = self.system.simulation_log[0]
        self.assertEqual((entry["title"], entry["from"], entry["to"]), ("Clock advanced 10 min", at(18, 0), at(18, 10)))
        self.assertEqual({e["to"] for e in entry["events"]}, {"Ayşe Demir", "Hakan Polat"})
        self.assertEqual(self.restart().simulation_log, self.system.simulation_log)

    def test_reset_clears_the_log(self):
        self.system.advance_time(5)
        self.system.reset_simulation()
        self.assertEqual(self.system.simulation_log, [])

    def test_log_keeps_the_latest_30_entries(self):
        for _ in range(35):
            self.system.advance_time(1)
        self.assertEqual(len(self.system.simulation_log), 30)
        self.assertEqual(self.system.simulation_log[0]["to"], at(18, 35))


class TestOvernightQueueEstimates(SystemTestCase):

    def test_late_evening_waits_until_the_room_opens(self):
        self.system.advance_time(5 * 60)                              # Wed 23:00
        self.system.join_queue("S002", "washer", "Cotton")
        self.assertEqual(self.system.queue.estimated_waits("washer")["S002"], 8 * 60)  # until 07:00

    def test_early_morning_estimate_and_assignment(self):
        self.system.advance_time(12 * 60 + 30)                        # Thu 06:30
        self.system.join_queue("S002", "washer", "Cotton")
        self.assertEqual(self.system.queue.estimated_waits("washer")["S002"], 30)
        self.system.advance_time(30)
        self.assertEqual(self.queue_reservation_of("S002").start_time, at(7, 0, day=10))

    def test_second_in_line_overnight(self):
        self.system.advance_time(5 * 60)
        for student in ("S002", "S003", "S005", "S001"):              # 4 students, 3 working washers
            self.system.join_queue(student, "washer", "Cotton")
        waits = self.system.queue.estimated_waits("washer")
        self.assertEqual([waits[s] for s in ("S002", "S003", "S005")], [480, 480, 480])
        self.assertEqual(waits["S001"], 480 + 60)                     # after the first cycle


class TestUnchangedFilesAreNotRewritten(unittest.TestCase):

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.storage = DataStorage(self.temp_dir / "data", seed_dir=SEED_DIR)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_identical_save_is_skipped(self):
        users = self.storage.load_users()
        self.storage.save_users(users)
        path = self.storage.file_path("users.json")
        first = path.stat().st_mtime_ns
        self.storage.save_users(users)
        self.assertEqual(path.stat().st_mtime_ns, first)

    def test_file_changed_by_someone_else_is_written_again(self):
        users = self.storage.load_users()
        self.storage.save_users(users)
        other = DataStorage(self.temp_dir / "data", seed_dir=SEED_DIR)
        other.write_json("users.json", [])                            # outside change
        self.storage.save_users(users)                                # same text as before ...
        self.assertEqual(len(self.storage.load_users()), 9)           # ... but rewritten


if __name__ == "__main__":
    unittest.main()
