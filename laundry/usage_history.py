"""UsageHistory: the historical hourly usage dataset (synthetic) used by the AI.

One row = one hour of one appliance type, e.g.
    2026-11-30 20:00 | Monday | washer | 3.75 of 4 machines busy | 93.8 %

IMPORTANT - three kinds of data are kept apart in this project:
    * Historical (synthetic) data  -> data/usage_history.csv   (this class)
    * Live simulation records      -> reservations.csv, queue_history.csv, ...
    * AI predictions               -> calculated in memory by PeakHourPredictor
The live simulation never writes into the historical file automatically.
"""
from pathlib import Path

import pandas as pd

from .clock import TIME_FORMAT
from .exceptions import LaundryError
from .fairness import APPLIANCE_TYPES
# Opening hours live in their own module; re-exported here for convenience.
from .opening_hours import CLOSE_HOUR, DAY_NAMES, OPEN_HOUR, OPEN_HOURS  # noqa: F401


class UsageHistory:
    """A validated Pandas DataFrame of historical usage, with load/append/save."""

    COLUMNS = ["timestamp", "date", "day_of_week", "hour", "appliance_type",
               "occupied_machines", "total_machines", "occupancy_pct", "data_source"]

    def __init__(self, frame=None):
        if frame is None:
            frame = pd.DataFrame(columns=self.COLUMNS)
        self._frame = self._validate(frame)

    # ------------------------------------------------------------------
    @classmethod
    def load(cls, path):
        """Read the CSV file. A missing or empty file gives an empty history."""
        path = Path(path)
        if not path.exists() or path.stat().st_size == 0:
            return cls()
        return cls(pd.read_csv(path))

    @classmethod
    def _validate(cls, frame):
        missing = [c for c in cls.COLUMNS if c not in frame.columns]
        if missing:
            raise LaundryError(f"Usage history is missing the column(s): {', '.join(missing)}.")
        df = frame[cls.COLUMNS].copy()
        try:
            df["timestamp"] = pd.to_datetime(df["timestamp"], format=TIME_FORMAT)
            df["hour"] = df["hour"].astype(int)
            df["occupied_machines"] = df["occupied_machines"].astype(float)
            df["total_machines"] = df["total_machines"].astype(int)
            df["occupancy_pct"] = df["occupancy_pct"].astype(float)
        except (ValueError, TypeError) as error:
            raise LaundryError(f"Usage history contains invalid values: {error}")
        if not df["appliance_type"].isin(APPLIANCE_TYPES).all():
            raise LaundryError("Usage history contains an unknown appliance type.")
        if ((df["occupancy_pct"] < 0) | (df["occupancy_pct"] > 100)).any():
            raise LaundryError("Occupancy percentages must be between 0 and 100.")
        if (df["occupied_machines"] > df["total_machines"]).any():
            raise LaundryError("Occupied machines cannot exceed the total number of machines.")
        df = df.sort_values(["timestamp", "appliance_type"]).reset_index(drop=True)
        return df

    # ------------------------------------------------------------------
    @property
    def frame(self):
        """A COPY of the data, so callers cannot accidentally change it."""
        return self._frame.copy()

    @property
    def is_empty(self):
        return self._frame.empty

    def __len__(self):
        return len(self._frame)

    def number_of_weeks(self):
        if self.is_empty:
            return 0
        ts = self._frame["timestamp"]
        week_starts = ts.dt.normalize() - pd.to_timedelta(ts.dt.day_of_week, unit="D")
        return week_starts.nunique()

    def date_range(self):
        if self.is_empty:
            return None, None
        return self._frame["timestamp"].min(), self._frame["timestamp"].max()

    # ------------------------------------------------------------------
    def append(self, new_rows):
        """Add rows (a DataFrame with the same columns). A row for an hour that
        already exists replaces the old one, so appending twice is harmless."""
        new_part = self._validate(new_rows)
        combined = pd.concat([self._frame, new_part], ignore_index=True)
        combined = combined.drop_duplicates(subset=["timestamp", "appliance_type"], keep="last")
        self._frame = self._validate(combined)

    def to_csv_frame(self):
        df = self._frame.copy()
        df["timestamp"] = df["timestamp"].dt.strftime(TIME_FORMAT)
        return df

    def save(self, storage):
        """Save through DataStorage (atomic write) to data/usage_history.csv."""
        storage.write_dataframe(storage.USAGE_HISTORY_FILE, self.to_csv_frame())
