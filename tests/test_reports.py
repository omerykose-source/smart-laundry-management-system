"""Tests for ReportGenerator and the AI integration in LaundrySystem."""
import unittest
from datetime import datetime

from helpers import SystemTestCase, at
from laundry.reports import (SOURCE_HISTORY, SOURCE_PREDICTION, SOURCE_SIMULATION,
                             jain_fairness_index, opening_minutes_between)


class TestHelpers(unittest.TestCase):

    def test_opening_minutes(self):
        # Mon 07-24 (1020) + Tue 07-24 (1020) + Wed 07-18 (660)
        self.assertEqual(opening_minutes_between(datetime(2026, 12, 7), at(18, 0)), 2700)

    def test_jain_index(self):
        self.assertEqual(jain_fairness_index([2, 2, 2, 2]), 1.0)
        self.assertEqual(jain_fairness_index([4, 0, 0, 0]), 0.25)
        self.assertIsNone(jain_fairness_index([0, 0]))


class TestReports(SystemTestCase):

    def setUp(self):
        super().setUp()
        self.use_shared_predictor()
        self.reports = self.system.reports

    def test_machine_utilization(self):
        df = self.reports.machine_utilization().set_index("appliance_id")
        self.assertEqual(df.loc["W1", "busy_minutes"], 90)   # R0001 60 min + R0004 30 min
        self.assertEqual(df.loc["W1", "open_minutes"], 2700)
        self.assertEqual(df.loc["W1", "utilization_pct"], 3.3)
        self.assertEqual(df.loc["W4", "busy_minutes"], 0)
        self.assertEqual(set(df["data_source"]), {SOURCE_SIMULATION})
        r = self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        self.system.start_reservation("S001", r.reservation_id)
        self.system.advance_time(60)
        self.assertEqual(self.system.reports.machine_utilization().set_index(
            "appliance_id").loc["W1", "busy_minutes"], 150)

    def test_utilization_by_type_and_history(self):
        by_type = self.reports.utilization_by_type().set_index("appliance_type")
        self.assertEqual(set(by_type.index), {"washer", "dryer"})
        history = self.reports.historical_utilization()
        self.assertEqual(set(history["data_source"]), {SOURCE_HISTORY})

    def test_waiting_times(self):
        empty = self.reports.waiting_time_statistics().set_index("appliance_type")
        self.assertEqual(empty.loc["all", "assigned"], 0)
        self.assertIsNone(empty.loc["all", "avg_wait_minutes"])
        self.occupy_free_washers()
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.advance_time(10)                              # assigned after 10 min
        stats = self.system.reports.waiting_time_statistics().set_index("appliance_type")
        self.assertEqual(stats.loc["washer", "avg_wait_minutes"], 10.0)
        self.assertEqual(self.system.reports.summary()["avg_wait_minutes"], 10.0)

    def test_hourly_profiles(self):
        profile = self.reports.historical_hourly_profile()
        self.assertEqual(len(profile), 2 * 17)
        busiest = self.reports.busiest_historical_hours(5)["avg_occupancy_pct"].tolist()
        self.assertEqual(busiest, sorted(busiest, reverse=True))
        usage = self.reports.simulation_hourly_usage()
        self.assertEqual(usage["cycles_started"].sum(), 8)       # R0001-R0008 were started
        self.assertEqual(set(usage["data_source"]), {SOURCE_SIMULATION})

    def test_no_show_statistics(self):
        stats = self.reports.no_show_statistics().set_index("appliance_type")
        self.assertEqual(stats.loc["all", "reservations_due"], 9)
        self.assertEqual(stats.loc["all", "no_shows"], 1)        # R0010
        self.assertEqual(stats.loc["all", "early_cancellations"], 1)  # R0011
        self.assertEqual(stats.loc["all", "no_show_rate_pct"], 11.1)
        self.assertEqual(stats.loc["washer", "no_show_rate_pct"], 14.3)

    def test_weekly_usage_and_fairness(self):
        df = self.reports.weekly_usage_by_student().set_index("student_id")
        self.assertEqual(len(df), 8)
        self.assertEqual(df.loc["S008", "washer_uses"], 3)
        fairness = self.reports.fairness_summary()
        self.assertEqual(fairness["washer"]["students_at_limit"], 1)
        self.assertTrue(0 < fairness["washer"]["jain_fairness_index"] <= 1)

    def test_historical_weekly_distribution(self):
        df = self.reports.historical_weekly_distribution()
        self.assertEqual(len(df), 14)
        washers = df[df["appliance_type"] == "washer"].set_index("day_name")
        self.assertGreater(washers.loc["Sunday", "avg_machine_hours"],
                           washers.loc["Friday", "avg_machine_hours"])

    def test_predicted_peak_hours(self):
        df = self.reports.predicted_peak_hours(5)
        self.assertEqual(len(df), 10)
        self.assertEqual(set(df["data_source"]), {SOURCE_PREDICTION})
        self.assertEqual(set(df["crowding_level"]), {"Busy"})

    def test_available_capacity(self):
        df = self.reports.available_capacity(24)
        self.assertEqual(len(df), (6 + 11) * 2)                  # Wed 18-23 + Thu 07-17
        self.assertTrue(df["free_capacity_pct"].between(0, 100).all())
        washers = df[df["appliance_type"] == "washer"].set_index("block_start")
        self.assertEqual(washers.loc[at(18, 0), "working_machines"], 3)   # W4 in maintenance
        self.assertEqual(washers.loc[at(18, 0), "booked_minutes"], 22)    # W3 until 18:22
        self.assertEqual(washers.loc[at(19, 0), "booked_minutes"], 40)    # R0009 19:00-19:40
        periods = self.reports.capacity_by_period(24)
        self.assertEqual(set(periods["period"]),
                         {"Morning (07-12)", "Afternoon (12-17)", "Evening (17-24)"})

    def test_summary(self):
        summary = self.reports.summary()
        self.assertEqual(summary["simulated_time"], at(18, 0))
        self.assertEqual(summary["no_show_rate_pct"], 11.1)
        self.assertEqual(summary["prediction_model"], self.system.predictor.selected_model_name)


class TestSystemIntegration(SystemTestCase):

    def test_predictor_is_trained_from_the_live_data_folder(self):
        self.assertTrue((self.data_dir / "usage_history.csv").exists())
        self.assertTrue(self.system.predictor.is_ready)
        self.assertIsNone(self.system.prediction_error)
        self.assertEqual(len(self.system.usage_history), 2380)

    def test_simulation_never_changes_the_historical_file(self):
        self.use_shared_predictor()
        history_file = self.data_dir / "usage_history.csv"
        before = history_file.read_bytes()
        self.occupy_free_washers()
        self.system.join_queue("S002", "washer", "Cotton")
        self.system.advance_time(90)
        self.assertEqual(history_file.read_bytes(), before)

    def test_recommend_then_book_respects_all_rules(self):
        self.use_shared_predictor()
        top = self.system.recommend_slots("S002", "washer", "Cotton")["recommendations"][0]
        self.system.make_reservation("S002", top["appliance_id"], "Cotton", top["start_time"])
        with self.assertRaisesRegex(Exception, "upcoming"):
            self.system.recommend_slots("S002", "washer", "Cotton")

    def test_reset_keeps_predictions_working(self):
        self.system.reset_simulation()
        self.assertTrue(self.system.predictor.is_ready)


if __name__ == "__main__":
    unittest.main()
