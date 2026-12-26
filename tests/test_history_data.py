"""Tests for the synthetic dataset generator and the UsageHistory class."""
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from helpers import SEED_DIR
from laundry import DataStorage, LaundryError, UsageHistory, generate_usage_history


class TestGenerator(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.frame = generate_usage_history()

    def test_reproducible_with_fixed_seed(self):
        pd.testing.assert_frame_equal(generate_usage_history(), self.frame)
        self.assertFalse(generate_usage_history(seed=7).equals(self.frame))

    def test_shape_and_period(self):
        self.assertEqual(len(self.frame), 10 * 7 * 17 * 2)  # weeks x days x open hours x types
        self.assertEqual(list(self.frame.columns), UsageHistory.COLUMNS)
        self.assertEqual(self.frame["timestamp"].iloc[0], "2026-09-28 07:00")   # a Monday
        self.assertEqual(self.frame["timestamp"].iloc[-1], "2026-12-06 23:00")  # a Sunday
        self.assertEqual(set(self.frame["data_source"]), {"synthetic"})

    def test_values_are_valid(self):
        self.assertTrue(self.frame["occupancy_pct"].between(0, 100).all())
        self.assertTrue((self.frame["occupied_machines"] <= self.frame["total_machines"]).all())
        totals = self.frame.groupby("appliance_type")["total_machines"].unique()
        self.assertEqual(list(totals["washer"]), [4])
        self.assertEqual(list(totals["dryer"]), [3])

    def test_realistic_patterns(self):
        washers = self.frame[self.frame["appliance_type"] == "washer"]
        weekdays = washers[washers["day_of_week"].isin(["Monday", "Tuesday", "Wednesday", "Thursday"])]
        evening = weekdays[weekdays["hour"].between(19, 21)]["occupancy_pct"].mean()
        morning = weekdays[weekdays["hour"].between(7, 10)]["occupancy_pct"].mean()
        self.assertGreater(evening, 2 * morning)
        by_day = washers.groupby("day_of_week")["occupancy_pct"].mean()
        self.assertGreater(by_day["Sunday"], by_day["Friday"])

    def test_dryers_peak_one_hour_after_washers(self):
        weekday = self.frame[~self.frame["day_of_week"].isin(["Saturday", "Sunday"])]
        profile = weekday.groupby(["appliance_type", "hour"])["occupancy_pct"].mean()
        self.assertEqual(profile["dryer"].idxmax(), profile["washer"].idxmax() + 1)

    def test_seed_file_matches_generator(self):
        from_file = UsageHistory.load(SEED_DIR / "usage_history.csv").frame
        generated = UsageHistory(self.frame).frame
        pd.testing.assert_frame_equal(from_file, generated)

    def test_invalid_arguments(self):
        with self.assertRaises(LaundryError):
            generate_usage_history(weeks=0)
        with self.assertRaises(LaundryError):
            generate_usage_history(start_date=date(2026, 9, 29))  # a Tuesday


class TestUsageHistory(unittest.TestCase):

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def sample_rows(self):
        return generate_usage_history(weeks=1)

    def test_missing_file_gives_empty_history(self):
        history = UsageHistory.load(self.temp_dir / "nothing.csv")
        self.assertTrue(history.is_empty)
        self.assertEqual(history.number_of_weeks(), 0)

    def test_load_seed(self):
        history = UsageHistory.load(SEED_DIR / "usage_history.csv")
        self.assertEqual(len(history), 2380)
        self.assertEqual(history.number_of_weeks(), 10)
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(history.frame["timestamp"]))

    def test_validation(self):
        rows = self.sample_rows()
        with self.assertRaisesRegex(LaundryError, "missing the column"):
            UsageHistory(rows.drop(columns=["hour"]))
        bad = rows.copy()
        bad.loc[0, "occupancy_pct"] = 120
        with self.assertRaisesRegex(LaundryError, "between 0 and 100"):
            UsageHistory(bad)
        bad = rows.copy()
        bad.loc[0, "occupied_machines"] = 9
        with self.assertRaisesRegex(LaundryError, "cannot exceed"):
            UsageHistory(bad)
        bad = rows.copy()
        bad.loc[0, "appliance_type"] = "iron"
        with self.assertRaisesRegex(LaundryError, "unknown appliance type"):
            UsageHistory(bad)

    def test_append_replaces_duplicates(self):
        history = UsageHistory(self.sample_rows())
        size = len(history)
        changed = self.sample_rows().head(1).copy()
        changed["occupied_machines"], changed["occupancy_pct"] = 4.0, 100.0
        history.append(changed)
        self.assertEqual(len(history), size)                         # replaced, not added
        frame = history.frame
        row = frame[(frame["timestamp"] == "2026-09-28 07:00") & (frame["appliance_type"] == "washer")]
        self.assertEqual(row["occupancy_pct"].item(), 100.0)
        history.append(generate_usage_history(start_date=date(2026, 10, 5), weeks=1))
        self.assertEqual(len(history), 2 * size)

    def test_save_and_reload(self):
        storage = DataStorage(self.temp_dir / "data", seed_dir=SEED_DIR)
        history = UsageHistory(self.sample_rows())
        history.save(storage)
        reloaded = UsageHistory.load(storage.file_path(storage.USAGE_HISTORY_FILE))
        pd.testing.assert_frame_equal(reloaded.frame, history.frame)

    def test_frame_is_a_copy(self):
        history = UsageHistory(self.sample_rows())
        outside_copy = history.frame
        outside_copy.loc[0, "occupancy_pct"] = 99.0
        self.assertNotEqual(history.frame.loc[0, "occupancy_pct"], 99.0)


if __name__ == "__main__":
    unittest.main()
