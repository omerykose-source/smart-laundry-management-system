"""Peak-hour prediction: the AI component of the project.

Class hierarchy (the same OOP ideas as the appliances):

    DemandModel                  base class: fit() / predict() must be overridden
    ├── WeightedAverageModel     baseline - recency-weighted historical average
    └── RandomForestModel        machine learning - scikit-learn random forest

PeakHourPredictor
    1. evaluates every model with a CHRONOLOGICAL split: train on the older
       weeks, test on the last 2 weeks (the model never sees the "future"),
    2. selects the model with the lowest Mean Absolute Error (MAE); the simpler
       baseline is kept unless the other model is clearly better,
    3. retrains the selected model on ALL weeks and pre-computes a forecast
       for every (appliance type, weekday, hour) combination.

Crowding levels:  Quiet < 40 %  <=  Moderate  < 75 %  <=  Busy
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor

from .exceptions import LaundryError, error
from .messages import Message
from .fairness import APPLIANCE_TYPES
from .usage_history import DAY_NAMES, OPEN_HOURS

QUIET_BELOW = 40.0
BUSY_FROM = 75.0
CROWDING_LEVELS = ("Quiet", "Moderate", "Busy")
UNKNOWN_LEVEL = "Unknown"


def crowding_level(occupancy_pct):
    """Turn a percentage into Quiet / Moderate / Busy."""
    if occupancy_pct is None or pd.isna(occupancy_pct):
        return UNKNOWN_LEVEL
    if occupancy_pct < QUIET_BELOW:
        return "Quiet"
    if occupancy_pct < BUSY_FROM:
        return "Moderate"
    return "Busy"


def add_features(history_frame):
    """Add the columns the models need: day_index (0 = Monday) and week_start."""
    df = history_frame.copy()
    df["day_index"] = df["timestamp"].dt.day_of_week
    df["week_start"] = df["timestamp"].dt.normalize() - pd.to_timedelta(df["day_index"], unit="D")
    return df


# ======================================================================
# Models
# ======================================================================
class DemandModel:
    """Base class. Input rows need: appliance_type, day_index, hour."""

    name = "Demand model"
    explanation = ""

    def __init__(self):
        self._fitted = False

    @property
    def is_fitted(self):
        return self._fitted

    def fit(self, frame):
        raise NotImplementedError("Each model must implement fit().")

    def predict(self, frame):
        raise NotImplementedError("Each model must implement predict().")

    def _check_fitted(self):
        if not self._fitted:
            raise LaundryError(f"The model '{self.name}' has not been trained yet.")

    @staticmethod
    def _check_not_empty(frame):
        if frame.empty:
            raise LaundryError("A model cannot be trained on an empty dataset.")


class WeightedAverageModel(DemandModel):
    """Baseline: weighted average of the same weekday + hour in past weeks."""

    name = "Recency-weighted average"
    explanation = (
        "For every appliance type, weekday and hour (e.g. washers, Monday, 20:00) it takes "
        "the average occupancy of all past weeks. Recent weeks count more: each older week "
        "gets 80 % of the weight of the week after it (weights 1, 0.8, 0.64, ...), because "
        "demand changes during the semester. Missing combinations fall back to the average "
        "for that hour, then for the appliance type.")

    def __init__(self, decay=0.8):
        super().__init__()
        if not 0 < decay <= 1:
            raise LaundryError("The decay factor must be between 0 and 1.")
        self._decay = decay

    @staticmethod
    def _weighted_mean(df, keys):
        sums = df.groupby(keys)[["weighted_value", "weight"]].sum()
        return (sums["weighted_value"] / sums["weight"]).to_dict()

    def fit(self, frame):
        self._check_not_empty(frame)
        df = frame.copy()
        age_in_weeks = (df["week_start"].max() - df["week_start"]).dt.days // 7
        df["weight"] = self._decay ** age_in_weeks
        df["weighted_value"] = df["weight"] * df["occupancy_pct"]
        self._by_slot = self._weighted_mean(df, ["appliance_type", "day_index", "hour"])
        self._by_hour = self._weighted_mean(df, ["appliance_type", "hour"])
        self._by_type = self._weighted_mean(df, "appliance_type")
        self._overall = df["weighted_value"].sum() / df["weight"].sum()
        self._fitted = True
        return self

    def predict_one(self, appliance_type, day_index, hour):
        self._check_fitted()
        for table, key in ((self._by_slot, (appliance_type, day_index, hour)),
                           (self._by_hour, (appliance_type, hour)),
                           (self._by_type, appliance_type)):
            if key in table:
                return float(table[key])
        return float(self._overall)

    def predict(self, frame):
        values = [self.predict_one(row.appliance_type, row.day_index, row.hour)
                  for row in frame.itertuples()]
        return np.clip(np.array(values, dtype=float), 0, 100)


class RandomForestModel(DemandModel):
    """Machine learning: a forest of decision trees from scikit-learn."""

    name = "Random forest (scikit-learn)"
    explanation = (
        "A random forest is a group of 100 decision trees. Each tree learns rules such as "
        "'weekend AND hour >= 10 -> high occupancy' from a random sample of the training "
        "data, and the forest predicts the average of all trees. Inputs: weekday, hour, "
        "weekend flag and appliance type. It was chosen instead of linear regression because "
        "laundry demand is not a straight line: it has an evening peak on weekdays and a "
        "midday peak at weekends, which trees learn automatically.")
    FEATURES = ["day_index", "hour", "is_weekend", "is_dryer"]

    def __init__(self, n_estimators=100, random_state=42):
        super().__init__()
        self._n_estimators = n_estimators
        self._random_state = random_state  # fixed -> identical results every run
        self._forest = None

    @classmethod
    def _features(cls, frame):
        return pd.DataFrame({
            "day_index": frame["day_index"].astype(int),
            "hour": frame["hour"].astype(int),
            "is_weekend": (frame["day_index"] >= 5).astype(int),
            "is_dryer": (frame["appliance_type"] == "dryer").astype(int),
        })[cls.FEATURES]

    def fit(self, frame):
        self._check_not_empty(frame)
        self._forest = RandomForestRegressor(n_estimators=self._n_estimators,
                                             min_samples_leaf=5,
                                             random_state=self._random_state)
        self._forest.fit(self._features(frame), frame["occupancy_pct"])
        self._fitted = True
        return self

    def predict(self, frame):
        self._check_fitted()
        return np.clip(self._forest.predict(self._features(frame)), 0, 100)


# ======================================================================
# Predictor: evaluation, selection and forecasts
# ======================================================================
class PeakHourPredictor:

    TEST_WEEKS = 2          # the last 2 weeks are used for testing
    MIN_TRAIN_WEEKS = 2     # at least 2 older weeks are needed for training
    MIN_IMPROVEMENT = 0.5   # percentage points of MAE needed to prefer a complex model

    def __init__(self, history, model_classes=None):
        self._history = history
        # The FIRST class is the baseline. Polymorphism: every class is used the same way.
        self._model_classes = list(model_classes or [WeightedAverageModel, RandomForestModel])
        self._model = None
        self._evaluation = None
        self._selection_reason = ""
        self._forecast = None
        self._lookup = {}

    # ----- status -------------------------------------------------------
    @property
    def is_ready(self):
        return self._model is not None

    @property
    def selected_model_name(self):
        return self._model.name if self._model else None

    @property
    def selection_reason(self):
        return self._selection_reason

    @property
    def evaluation(self):
        return self._evaluation

    def describe_models(self):
        return [{"model": c.name, "explanation": c.explanation} for c in self._model_classes]

    def _require_ready(self):
        if not self.is_ready:
            raise error("error.model_not_ready")

    # ----- training -----------------------------------------------------
    def evaluate(self):
        """Chronological evaluation. Returns None if there is too little history."""
        df = add_features(self._history.frame)
        weeks = sorted(df["week_start"].unique())
        if len(weeks) < self.TEST_WEEKS + self.MIN_TRAIN_WEEKS:
            return None
        first_test_week = weeks[-self.TEST_WEEKS]
        train = df[df["week_start"] < first_test_week]
        test = df[df["week_start"] >= first_test_week]

        actual = test["occupancy_pct"].to_numpy()
        actual_levels = np.array([crowding_level(v) for v in actual])
        busy_mask = actual_levels == "Busy"
        results, by_day, by_hour = [], {}, {}
        for model_class in self._model_classes:
            model = model_class().fit(train)
            predicted = model.predict(test)
            errors = np.abs(predicted - actual)
            predicted_levels = np.array([crowding_level(v) for v in predicted])
            results.append({
                "model": model.name,
                "mae": round(float(errors.mean()), 2),
                "level_accuracy_pct": round(100 * float((predicted_levels == actual_levels).mean()), 1),
                "busy_hours_detected_pct": (round(100 * float((predicted_levels[busy_mask] == "Busy").mean()), 1)
                                            if busy_mask.any() else None),
            })
            by_day[model.name] = pd.Series(errors).groupby(test["day_index"].to_numpy()).mean()
            by_hour[model.name] = pd.Series(errors).groupby(test["hour"].to_numpy()).mean()

        mae_by_day = pd.DataFrame(by_day).round(2)
        mae_by_day.index = [DAY_NAMES[i] for i in mae_by_day.index]
        mae_by_hour = pd.DataFrame(by_hour).round(2)
        return {
            "train_weeks": len(weeks) - self.TEST_WEEKS,
            "test_weeks": self.TEST_WEEKS,
            "train_period": (train["timestamp"].min(), train["timestamp"].max()),
            "test_period": (test["timestamp"].min(), test["timestamp"].max()),
            "results": results,
            "mae_by_day": mae_by_day,
            "mae_by_hour": mae_by_hour,
        }

    def _choose_model_class(self):
        baseline_class = self._model_classes[0]
        if self._evaluation is None:
            weeks = self._history.number_of_weeks()
            return baseline_class, Message("model.reason_insufficient", weeks=weeks,
                                           model=baseline_class.name)
        results = self._evaluation["results"]
        best_index = min(range(len(results)), key=lambda i: results[i]["mae"])
        baseline, best = results[0], results[best_index]
        if best_index == 0:
            return baseline_class, Message("model.reason_baseline_best", model=baseline["model"],
                                           test_weeks=self.TEST_WEEKS, mae=f"{baseline['mae']:.2f}")
        improvement = baseline["mae"] - best["mae"]
        if improvement < self.MIN_IMPROVEMENT:
            return baseline_class, Message("model.reason_too_small", best_model=best["model"],
                                           improvement=f"{improvement:.2f}", model=baseline["model"])
        return self._model_classes[best_index], Message(
            "model.reason_better", best_model=best["model"], baseline_mae=f"{baseline['mae']:.2f}",
            best_mae=f"{best['mae']:.2f}", test_weeks=self.TEST_WEEKS)

    def train(self):
        """Evaluate, select, retrain on all data and build the forecast table."""
        if self._history.is_empty:
            raise error("error.no_history")
        self._evaluation = self.evaluate()
        model_class, self._selection_reason = self._choose_model_class()
        self._model = model_class().fit(add_features(self._history.frame))
        self._build_forecast()
        return self

    def _build_forecast(self):
        rows = [{"appliance_type": t, "day_index": d, "hour": h}
                for t in APPLIANCE_TYPES for d in range(7) for h in OPEN_HOURS]
        forecast = pd.DataFrame(rows)
        forecast["predicted_occupancy_pct"] = np.round(self._model.predict(forecast), 1)
        forecast["day_name"] = forecast["day_index"].map(lambda i: DAY_NAMES[i])
        forecast["crowding_level"] = forecast["predicted_occupancy_pct"].map(crowding_level)
        forecast["data_source"] = "AI prediction"
        self._forecast = forecast
        self._lookup = {(r.appliance_type, r.day_index, r.hour): float(r.predicted_occupancy_pct)
                        for r in forecast.itertuples()}

    # ----- using the predictions ----------------------------------------
    def predict_occupancy(self, appliance_type, moment):
        """Predicted occupancy % for that weekday and hour (None outside opening hours)."""
        self._require_ready()
        return self._lookup.get((appliance_type, moment.weekday(), moment.hour))

    def predict_window(self, appliance_type, start, duration_minutes):
        """Average predicted occupancy DURING a cycle (minute-weighted)."""
        self._require_ready()
        values = []
        for minute in range(duration_minutes):
            value = self.predict_occupancy(appliance_type, start + pd.Timedelta(minutes=minute))
            if value is None:
                return None
            values.append(value)
        return round(sum(values) / len(values), 1)

    def forecast_table(self, appliance_type=None):
        self._require_ready()
        table = self._forecast.copy()
        if appliance_type is not None:
            table = table[table["appliance_type"] == appliance_type]
        return table.reset_index(drop=True)

    def peak_hours(self, appliance_type, top_n=5):
        table = self.forecast_table(appliance_type)
        return table.sort_values(["predicted_occupancy_pct", "day_index", "hour"],
                                 ascending=[False, True, True]).head(top_n).reset_index(drop=True)

    def quiet_hours(self, appliance_type, top_n=5):
        table = self.forecast_table(appliance_type)
        return table.sort_values(["predicted_occupancy_pct", "day_index", "hour"]).head(
            top_n).reset_index(drop=True)
