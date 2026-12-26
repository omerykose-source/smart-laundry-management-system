"""Tests for intelligent time-slot recommendations."""
import unittest
from datetime import timedelta

from helpers import SystemTestCase, at
from laundry import LaundryError, LaundrySystem
from laundry.recommender import LEVEL_RANK

from helpers import SEED_DIR


class TestRecommendations(SystemTestCase):

    def setUp(self):
        super().setUp()
        self.use_shared_predictor()

    def recommend(self, student="S002", appliance_type="washer", program="Cotton", **options):
        return self.system.recommend_slots(student, appliance_type, program, **options)

    def test_structure(self):
        result = self.recommend()
        self.assertEqual(len(result["recommendations"]), 5)
        first = result["recommendations"][0]
        for key in ("start_time", "end_time", "appliance_type", "appliance_id", "appliance_name",
                    "predicted_occupancy_pct", "crowding_level", "free_machines"):
            self.assertIn(key, first)
        self.assertEqual(result["model"], self.system.predictor.selected_model_name)

    def test_every_recommendation_is_really_bookable(self):
        result = self.recommend()
        for rec in result["recommendations"]:
            self.assertIsNone(self.system.reservations.find_conflict(
                rec["appliance_id"], rec["start_time"], rec["duration_minutes"]))
            self.assertNotEqual(rec["appliance_id"], "W4")           # under maintenance
            self.assertGreaterEqual(rec["start_time"].hour, 7)       # opening hours
            self.assertLessEqual(rec["end_time"],
                                 rec["start_time"].replace(hour=0, minute=0) + timedelta(days=1))
            self.assertLessEqual(rec["start_time"], self.system.now + timedelta(hours=24))
        top = result["recommendations"][0]
        booked = self.system.make_reservation("S002", top["appliance_id"], "Cotton", top["start_time"])
        self.assertEqual(booked.start_time, top["start_time"])

    def test_ranking_level_first_then_time(self):
        recs = self.recommend()["recommendations"]
        keys = [(LEVEL_RANK[r["crowding_level"]], r["start_time"]) for r in recs]
        self.assertEqual(keys, sorted(keys))
        hours = [(r["start_time"].date(), r["start_time"].hour) for r in recs]
        self.assertEqual(len(hours), len(set(hours)))               # one per clock hour

    def test_existing_reservations_are_avoided(self):
        first = self.recommend()["recommendations"][0]
        for student, machine in (("S001", "W1"), ("S003", "W2"), ("S005", "W3")):
            self.system.make_reservation(student, machine, "Cotton", first["start_time"])
        for rec in self.recommend()["recommendations"]:
            self.assertIsNone(self.system.reservations.find_conflict(
                rec["appliance_id"], rec["start_time"], rec["duration_minutes"]))
            self.assertNotEqual(rec["start_time"], first["start_time"])  # that time is now full

    def test_duration_depends_on_program_and_machine(self):
        heavy = self.recommend(program="Cotton", heavy_load=True)["recommendations"]
        self.assertTrue(all(r["duration_minutes"] == 70 for r in heavy))
        dryers = self.recommend(appliance_type="dryer", program="Normal Heat")["recommendations"]
        for rec in dryers:
            appliance = self.system.get_appliance(rec["appliance_id"])
            self.assertEqual(rec["duration_minutes"], appliance.calculate_cycle_duration("Normal Heat"))

    def test_fairness_rules_apply(self):
        with self.assertRaisesRegex(LaundryError, "3 of 3"):
            self.recommend(student="S008")                           # weekly limit
        self.assertTrue(self.recommend(student="S008", appliance_type="dryer",
                                       program="Normal Heat")["recommendations"])
        with self.assertRaisesRegex(LaundryError, "upcoming"):
            self.recommend(student="S004")                           # already has R0009
        with self.assertRaisesRegex(LaundryError, "only students"):
            self.recommend(student="A001")

    def test_next_week_slots_offered_when_this_week_is_used_up(self):
        for _ in range(4):
            self.system.advance_time(24 * 60)                        # -> Sunday 18:00
        recs = self.recommend(student="S008")["recommendations"]
        self.assertTrue(recs)
        self.assertTrue(all(r["start_time"] >= at(7, 0, day=14) for r in recs))  # Monday

    def test_recommended_slots_are_less_crowded_than_first_free_slot(self):
        comparison = self.recommend()["comparison"]
        self.assertLess(comparison["recommended_avg_pct"], comparison["first_available_pct"])
        self.assertLessEqual(comparison["recommended_avg_pct"], comparison["busiest_available_pct"])
        self.assertIn("estimate", comparison["note"])

    def test_recommending_changes_nothing(self):
        before = [r.to_dict() for r in self.system.reservations.all()]
        files = {f.name: f.read_bytes() for f in self.data_dir.iterdir() if f.is_file()}
        self.recommend()
        self.assertEqual([r.to_dict() for r in self.system.reservations.all()], before)
        self.assertEqual({f.name: f.read_bytes() for f in self.data_dir.iterdir() if f.is_file()}, files)

    def test_invalid_input(self):
        with self.assertRaisesRegex(LaundryError, "not a program"):
            self.recommend(program="High Heat")
        with self.assertRaisesRegex(LaundryError, "Unknown appliance type"):
            self.recommend(appliance_type="iron")


class TestWithoutHistory(SystemTestCase):

    def test_recommendations_still_work_without_predictions(self):
        (self.data_dir / "usage_history.csv").write_text(
            "timestamp,date,day_of_week,hour,appliance_type,occupied_machines,"
            "total_machines,occupancy_pct,data_source\n", encoding="utf-8")
        system = LaundrySystem(self.data_dir, seed_dir=SEED_DIR)
        self.assertFalse(system.predictor.is_ready)
        self.assertIn("No historical usage data", system.prediction_error)
        result = system.recommend_slots("S002", "washer", "Cotton")
        recs = result["recommendations"]
        self.assertTrue(recs)
        self.assertTrue(all(r["crowding_level"] == "Unknown" for r in recs))
        starts = [r["start_time"] for r in recs]
        self.assertEqual(starts, sorted(starts))
        self.assertIsNone(result["comparison"])
        self.assertTrue(system.reports.predicted_peak_hours().empty)


if __name__ == "__main__":
    unittest.main()
