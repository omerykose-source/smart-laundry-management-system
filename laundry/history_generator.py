"""Generates the SYNTHETIC historical usage dataset (no real dormitory data needed).

How the numbers are made (all values are explainable assumptions)
----------------------------------------------------------------
For each hour we first compute the EXPECTED share of busy washers:

    share = hour profile  x  day factor  x  semester trend  x  random day factor

* hour profile   : weekdays peak in the evening (19-21 h), weekends around noon
* day factor     : Sunday busiest (1.10), Friday quietest (0.60)
* semester trend : +2 % per week (demand grows towards the exam period)
* random day     : some days are simply busier (normal distribution, sd 8 %)
* dryers         : follow the washers ONE HOUR LATER, at 85 % of their level

Then we "observe" the laundry room 4 times per hour (every 15 minutes): each
machine is busy with probability `share` (binomial distribution). The hourly
value is the average of these 4 snapshots.

A FIXED random seed (42) makes the dataset identical on every computer.
"""
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .exceptions import LaundryError
from .fairness import APPLIANCE_TYPES
from .usage_history import DAY_NAMES, OPEN_HOUR, OPEN_HOURS, UsageHistory

WEEKDAY_PROFILE = {7: 0.15, 8: 0.25, 9: 0.20, 10: 0.15, 11: 0.15, 12: 0.20, 13: 0.25,
                   14: 0.25, 15: 0.25, 16: 0.35, 17: 0.50, 18: 0.70, 19: 0.85, 20: 0.90,
                   21: 0.80, 22: 0.55, 23: 0.30}
WEEKEND_PROFILE = {7: 0.05, 8: 0.10, 9: 0.25, 10: 0.45, 11: 0.65, 12: 0.75, 13: 0.80,
                   14: 0.80, 15: 0.75, 16: 0.70, 17: 0.65, 18: 0.70, 19: 0.70, 20: 0.65,
                   21: 0.55, 22: 0.40, 23: 0.20}
DAY_FACTORS = [1.00, 0.90, 0.95, 0.85, 0.60, 0.90, 1.10]   # Monday ... Sunday
WEEKLY_TREND = 0.02
DRYER_FACTOR = 0.85
MACHINES = {"washer": 4, "dryer": 3}
SNAPSHOTS_PER_HOUR = 4

# 10 weeks that end just before the simulated week (which starts Mon 07 Dec 2026).
DEFAULT_START = date(2026, 9, 28)
DEFAULT_WEEKS = 10
DEFAULT_SEED = 42


def expected_share(appliance_type, day_index, hour, week_index):
    """Expected share of busy machines BEFORE randomness (0.0 - 1.0+)."""
    if appliance_type == "dryer":
        if hour - 1 < OPEN_HOUR:
            return 0.05
        return DRYER_FACTOR * expected_share("washer", day_index, hour - 1, week_index)
    profile = WEEKEND_PROFILE if day_index >= 5 else WEEKDAY_PROFILE
    return profile[hour] * DAY_FACTORS[day_index] * (1 + WEEKLY_TREND * week_index)


def generate_usage_history(start_date=DEFAULT_START, weeks=DEFAULT_WEEKS, seed=DEFAULT_SEED,
                           machines=None):
    """Return the synthetic dataset as a DataFrame (same columns as UsageHistory)."""
    if weeks < 1:
        raise LaundryError("At least one week of history must be generated.")
    if start_date.weekday() != 0:
        raise LaundryError("The history must start on a Monday.")
    machines = machines or MACHINES
    rng = np.random.default_rng(seed)

    rows = []
    for day_offset in range(weeks * 7):
        day = start_date + timedelta(days=day_offset)
        week_index = day_offset // 7
        random_day_factor = rng.normal(1.0, 0.08)
        for appliance_type in APPLIANCE_TYPES:
            total = machines[appliance_type]
            for hour in OPEN_HOURS:
                share = expected_share(appliance_type, day.weekday(), hour, week_index)
                share = float(np.clip(share * random_day_factor, 0.02, 0.97))
                snapshots = rng.binomial(total, share, size=SNAPSHOTS_PER_HOUR)
                occupied = float(snapshots.mean())
                rows.append({
                    "timestamp": f"{day:%Y-%m-%d} {hour:02d}:00",
                    "date": f"{day:%Y-%m-%d}",
                    "day_of_week": DAY_NAMES[day.weekday()],
                    "hour": hour,
                    "appliance_type": appliance_type,
                    "occupied_machines": round(occupied, 2),
                    "total_machines": total,
                    "occupancy_pct": round(100 * occupied / total, 1),
                    "data_source": "synthetic",
                })
    return pd.DataFrame(rows, columns=UsageHistory.COLUMNS)
