"""Tests for the prediction models, the chronological evaluation and model selection."""
import unittest
from datetime import datetime

import numpy as np
import pandas as pd

from helpers import trained_predictor
from laundry import (DemandModel, LaundryError, PeakHourPredictor, RandomForestModel,
                     UsageHistory, WeightedAverageModel, crowding_level, generate_usage_history)
from laundry.predictor import add_features


def tiny_history(values_by_week):
    """Washer, Monday 20:00, one value per week (weeks starting 02 Nov 2026)."""
    rows = []
    for week, pct in enumerate(values_by_week):
        day = pd.Timestamp("2026-11-02") + pd.Timedelta(weeks=week)
        rows.append({"timestamp": f"{day:%Y-%m-%d} 20:00", "date": f"{day:%Y-%m-%d}",
                     "day_of_week": "Monday", "hour": 20, "appliance_type": "washer",
                     "occupied_machines": 4 * pct / 100, "total_machines": 4,
                     "occupancy_pct": pct, "data_source": "synthetic"})
    return UsageHistory(pd.DataFrame(rows))


def query(appliance_type, day_index, hour):
    return pd.DataFrame([{"appliance_type": appliance_type, "day_index": day_index, "hour": hour}])


class TestCrowdingLevels(unittest.TestCase):

    def test_thresholds(self):
        self.assertEqual(crowding_level(0), "Quiet")
        self.assertEqual(crowding_level(39.9), "Quiet")
        self.assertEqual(crowding_level(40), "Moderate")
        self.assertEqual(crowding_level(74.9), "Moderate")
        self.assertEqual(crowding_level(75), "Busy")
        self.assertEqual(crowding_level(None), "Unknown")


class TestWeightedAverage(unittest.TestCase):

    def test_recent_weeks_count_more(self):
        model = WeightedAverageModel(decay=0.8).fit(add_features(tiny_history([50, 100]).frame))
        # (0.8 * 50 + 1.0 * 100) / (0.8 + 1.0) = 77.78
        self.assertAlmostEqual(model.predict(query("washer", 0, 20))[0], 77.78, places=2)

    def test_fallbacks_for_missing_combinations(self):
        model = WeightedAverageModel().fit(add_features(tiny_history([50, 100]).frame))
        same_hour_other_day = model.predict(query("washer", 3, 20))[0]
        unknown_type = model.predict(query("dryer", 0, 9))[0]
        self.assertAlmostEqual(same_hour_other_day, 77.78, places=2)  # (type, hour) fallback
        self.assertAlmostEqual(unknown_type, 77.78, places=2)         # overall fallback

    def test_errors(self):
        with self.assertRaises(LaundryError):
            WeightedAverageModel(decay=0)
        with self.assertRaises(LaundryError):
            WeightedAverageModel().predict(query("washer", 0, 20))   # not trained
        with self.assertRaises(LaundryError):
            WeightedAverageModel().fit(add_features(UsageHistory().frame))


class TestRandomForest(unittest.TestCase):

    def test_learns_the_daily_pattern_and_stays_in_range(self):
        data = add_features(UsageHistory(generate_usage_history(weeks=4)).frame)
        model = RandomForestModel(n_estimators=20).fit(data)
        evening = model.predict(query("washer", 0, 20))[0]
        morning = model.predict(query("washer", 0, 8))[0]
        self.assertGreater(evening, morning)
        all_predictions = model.predict(data)
        self.assertTrue(((all_predictions >= 0) & (all_predictions <= 100)).all())

    def test_must_be_trained_first(self):
        with self.assertRaises(LaundryError):
            RandomForestModel().predict(query("washer", 0, 20))


class TestEvaluationAndSelection(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.predictor = trained_predictor()
        cls.evaluation = cls.predictor.evaluation

    def test_split_is_chronological(self):
        train_start, train_end = self.evaluation["train_period"]
        test_start, test_end = self.evaluation["test_period"]
        self.assertLess(train_end, test_start)                       # no future data in training
        self.assertEqual(test_start, pd.Timestamp("2026-11-23 07:00"))  # last 2 weeks
        self.assertEqual(test_end, pd.Timestamp("2026-12-06 23:00"))
        self.assertEqual((self.evaluation["train_weeks"], self.evaluation["test_weeks"]), (8, 2))

    def test_both_models_are_compared(self):
        names = [r["model"] for r in self.evaluation["results"]]
        self.assertEqual(names, [WeightedAverageModel.name, RandomForestModel.name])
        for result in self.evaluation["results"]:
            self.assertGreater(result["mae"], 0)
            self.assertTrue(0 <= result["level_accuracy_pct"] <= 100)
        self.assertEqual(list(self.evaluation["mae_by_day"].index)[0], "Monday")
        self.assertEqual(len(self.evaluation["mae_by_hour"]), 17)

    def test_selection_follows_the_rule(self):
        baseline, other = (r["mae"] for r in self.evaluation["results"])
        if other < baseline - PeakHourPredictor.MIN_IMPROVEMENT:
            expected = RandomForestModel.name
        else:
            expected = WeightedAverageModel.name
        self.assertEqual(self.predictor.selected_model_name, expected)
        self.assertTrue(self.predictor.selection_reason)

    def test_clearly_better_model_is_selected(self):
        class ConstantModel(DemandModel):          # a deliberately bad baseline
            name = "Always 50 %"

            def fit(self, frame):
                self._fitted = True
                return self

            def predict(self, frame):
                return np.full(len(frame), 50.0)

        history = UsageHistory(generate_usage_history(weeks=5))
        predictor = PeakHourPredictor(history, [ConstantModel, WeightedAverageModel]).train()
        self.assertEqual(predictor.selected_model_name, WeightedAverageModel.name)
        self.assertIn("reduced the MAE", predictor.selection_reason)

    def test_empty_history(self):
        with self.assertRaisesRegex(LaundryError, "No historical usage data"):
            PeakHourPredictor(UsageHistory()).train()
        self.assertFalse(PeakHourPredictor(UsageHistory()).is_ready)

    def test_insufficient_history_uses_baseline(self):
        predictor = PeakHourPredictor(UsageHistory(generate_usage_history(weeks=1))).train()
        self.assertIsNone(predictor.evaluation)
        self.assertEqual(predictor.selected_model_name, WeightedAverageModel.name)
        self.assertIn("not enough", predictor.selection_reason)
        self.assertTrue(predictor.is_ready)


class TestForecasts(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.predictor = trained_predictor()

    def test_forecast_table_is_complete_and_valid(self):
        table = self.predictor.forecast_table()
        self.assertEqual(len(table), 2 * 7 * 17)
        self.assertTrue(table["predicted_occupancy_pct"].between(0, 100).all())
        self.assertTrue(set(table["crowding_level"]) <= {"Quiet", "Moderate", "Busy"})
        self.assertEqual(set(table["data_source"]), {"AI prediction"})

    def test_peak_and_off_peak_classification(self):
        p = self.predictor
        self.assertEqual(crowding_level(p.predict_occupancy("washer", datetime(2026, 12, 7, 20, 0))), "Busy")
        self.assertEqual(crowding_level(p.predict_occupancy("washer", datetime(2026, 12, 8, 10, 0))), "Quiet")
        self.assertEqual(crowding_level(p.predict_occupancy("washer", datetime(2026, 12, 11, 20, 0))), "Moderate")

    def test_peak_and_quiet_hours_are_sorted(self):
        peaks = self.predictor.peak_hours("washer", 5)["predicted_occupancy_pct"].tolist()
        quiet = self.predictor.quiet_hours("washer", 5)["predicted_occupancy_pct"].tolist()
        self.assertEqual(peaks, sorted(peaks, reverse=True))
        self.assertEqual(quiet, sorted(quiet))
        self.assertGreater(min(peaks), max(quiet))

    def test_closed_hours_and_window_average(self):
        self.assertIsNone(self.predictor.predict_occupancy("washer", datetime(2026, 12, 9, 3, 0)))
        p18 = self.predictor.predict_occupancy("washer", datetime(2026, 12, 9, 18, 0))
        p19 = self.predictor.predict_occupancy("washer", datetime(2026, 12, 9, 19, 0))
        window = self.predictor.predict_window("washer", datetime(2026, 12, 9, 18, 30), 60)
        self.assertAlmostEqual(window, (p18 + p19) / 2, places=1)


if __name__ == "__main__":
    unittest.main()
