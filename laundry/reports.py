"""ReportGenerator: statistics and tables for the dashboards (Pandas).

Every table has a `data_source` column, so the GUI can label clearly where
the numbers come from:
    "Historical (synthetic)"  - the generated 10-week dataset
    "Live simulation"         - reservations / queue records of the running demo
    "AI prediction"           - output of the PeakHourPredictor

All methods return Pandas DataFrames (long format: easy to plot with Plotly)
or plain dictionaries for KPI cards.
"""
from datetime import datetime, time, timedelta

import pandas as pd

from .fairness import APPLIANCE_TYPES
from .queue_manager import QueueManager, QueueOutcome
from .reservation import CancelReason, ReservationStatus
from .usage_history import CLOSE_HOUR, DAY_NAMES, OPEN_HOUR

SOURCE_HISTORY = "Historical (synthetic)"
SOURCE_SIMULATION = "Live simulation"
SOURCE_PREDICTION = "AI prediction"


def overlap_minutes(start_a, end_a, start_b, end_b):
    """Minutes shared by the intervals [start_a, end_a) and [start_b, end_b)."""
    seconds = (min(end_a, end_b) - max(start_a, start_b)).total_seconds()
    return max(0, int(seconds // 60))


def opening_minutes_between(start, end):
    """Minutes of laundry-room opening time (07:00-24:00) between two moments."""
    total, day = 0, start.date()
    while day <= end.date():
        day_open = datetime.combine(day, time(OPEN_HOUR))
        day_close = datetime.combine(day, time()) + timedelta(hours=CLOSE_HOUR)
        total += overlap_minutes(start, end, day_open, day_close)
        day += timedelta(days=1)
    return total


def time_period(hour):
    if hour < 12:
        return "Morning (07-12)"
    if hour < 17:
        return "Afternoon (12-17)"
    return "Evening (17-24)"


def jain_fairness_index(values):
    """Jain's index: 1.0 = everybody used the machines equally; 1/n = one person used all.

        J = (sum of x)^2 / (n * sum of x^2)
    Returns None when nobody used anything (fairness is undefined).
    """
    values = list(values)
    squares = sum(v * v for v in values)
    if not values or squares == 0:
        return None
    return round(sum(values) ** 2 / (len(values) * squares), 3)


class ReportGenerator:

    def __init__(self, clock, users, reservation_manager, queue_manager, policy,
                 usage_history, predictor):
        self._clock = clock
        self._users = users
        self._reservations = reservation_manager
        self._queue = queue_manager
        self._policy = policy
        self._history = usage_history
        self._predictor = predictor

    def _period(self, period_start):
        return (period_start or self._clock.week_start()), self._clock.now

    def _appliances(self):
        return [a for t in APPLIANCE_TYPES for a in self._reservations.appliances_of_type(t)]

    # ==================================================================
    # 1. Machine utilization (live simulation)
    # ==================================================================
    def machine_utilization(self, period_start=None):
        """Share of opening time each machine actually ran (this week by default)."""
        start, now = self._period(period_start)
        open_minutes = opening_minutes_between(start, now)
        rows = []
        for appliance in self._appliances():
            busy = 0
            for r in self._reservations.all():
                if r.appliance_id != appliance.appliance_id or r.actual_start is None:
                    continue
                cycle_end = r.actual_end or min(now, r.end_time)
                busy += overlap_minutes(r.actual_start, cycle_end, start, now)
            rows.append({
                "appliance_id": appliance.appliance_id, "name": appliance.name,
                "appliance_type": appliance.appliance_type, "current_status": appliance.status,
                "busy_minutes": busy, "open_minutes": open_minutes,
                "utilization_pct": round(100 * busy / open_minutes, 1) if open_minutes else 0.0,
                "data_source": SOURCE_SIMULATION,
            })
        return pd.DataFrame(rows)

    def utilization_by_type(self, period_start=None):
        df = self.machine_utilization(period_start)
        grouped = df.groupby("appliance_type")[["busy_minutes", "open_minutes"]].sum().reset_index()
        grouped["utilization_pct"] = (100 * grouped["busy_minutes"] / grouped["open_minutes"]).round(1)
        grouped["data_source"] = SOURCE_SIMULATION
        return grouped

    def historical_utilization(self):
        """Average historical occupancy per appliance type."""
        df = self._history.frame
        if df.empty:
            return pd.DataFrame(columns=["appliance_type", "avg_occupancy_pct", "data_source"])
        result = df.groupby("appliance_type")["occupancy_pct"].mean().round(1).reset_index(
            name="avg_occupancy_pct")
        result["data_source"] = SOURCE_HISTORY
        return result

    # ==================================================================
    # 2. Waiting times (live simulation: queue history)
    # ==================================================================
    def waiting_time_statistics(self):
        history = pd.DataFrame(self._queue.history_rows(), columns=QueueManager.HISTORY_COLUMNS)
        history["wait_minutes"] = pd.to_numeric(history["wait_minutes"])
        rows = []
        for appliance_type in (*APPLIANCE_TYPES, "all"):
            part = history if appliance_type == "all" else \
                history[history["appliance_type"] == appliance_type]
            assigned = part[part["outcome"] == QueueOutcome.ASSIGNED]
            rows.append({
                "appliance_type": appliance_type,
                "queue_entries": len(part),
                "assigned": len(assigned),
                "left_or_removed": len(part) - len(assigned),
                "avg_wait_minutes": round(float(assigned["wait_minutes"].mean()), 1)
                if len(assigned) else None,
                "max_wait_minutes": int(assigned["wait_minutes"].max()) if len(assigned) else None,
                "data_source": SOURCE_SIMULATION,
            })
        return pd.DataFrame(rows)

    # ==================================================================
    # 3. Most used hours (historical + live simulation)
    # ==================================================================
    def historical_hourly_profile(self):
        df = self._history.frame
        if df.empty:
            return pd.DataFrame(columns=["appliance_type", "hour", "avg_occupancy_pct", "data_source"])
        result = df.groupby(["appliance_type", "hour"])["occupancy_pct"].mean().round(1).reset_index(
            name="avg_occupancy_pct")
        result["data_source"] = SOURCE_HISTORY
        return result

    def busiest_historical_hours(self, top_n=5):
        profile = self.historical_hourly_profile()
        return profile.sort_values("avg_occupancy_pct", ascending=False).head(top_n).reset_index(drop=True)

    def simulation_hourly_usage(self):
        """How many cycles were started in each hour (live simulation records)."""
        rows = [{"appliance_type": r.appliance_type, "hour": r.actual_start.hour}
                for r in self._reservations.all() if r.actual_start is not None]
        df = pd.DataFrame(rows, columns=["appliance_type", "hour"])
        result = df.groupby(["appliance_type", "hour"]).size().reset_index(name="cycles_started")
        result["data_source"] = SOURCE_SIMULATION
        return result

    # ==================================================================
    # 4. No-shows (live simulation)
    # ==================================================================
    def no_show_statistics(self, period_start=None):
        """No-show rate = no-shows / reservations whose start time has been reached."""
        start, now = self._period(period_start)
        rows = []
        for appliance_type in (*APPLIANCE_TYPES, "all"):
            reached = no_shows = early_cancellations = 0
            for r in self._reservations.all():
                if appliance_type != "all" and r.appliance_type != appliance_type:
                    continue
                if not (start <= r.start_time <= now):
                    continue
                if r.cancel_reason == CancelReason.STUDENT and not r.counts_toward_weekly_limit():
                    early_cancellations += 1
                elif r.cancel_reason == CancelReason.ADMIN:
                    continue
                else:
                    reached += 1
                    no_shows += r.cancel_reason == CancelReason.NO_SHOW
            rows.append({
                "appliance_type": appliance_type, "reservations_due": reached,
                "no_shows": no_shows, "early_cancellations": early_cancellations,
                "no_show_rate_pct": round(100 * no_shows / reached, 1) if reached else 0.0,
                "data_source": SOURCE_SIMULATION,
            })
        return pd.DataFrame(rows)

    # ==================================================================
    # 5. Weekly usage distribution and fairness
    # ==================================================================
    def weekly_usage_by_student(self):
        """This week's counted uses per student (the same numbers as the limits)."""
        rows = []
        all_reservations = self._reservations.all()
        for user in self._users.values():
            if not user.can_reserve():
                continue
            summary = self._policy.usage_summary(user.user_id, all_reservations)
            rows.append({
                "student_id": user.user_id, "name": user.name,
                "washer_uses": summary["washer"]["used"], "washer_limit": summary["washer"]["limit"],
                "dryer_uses": summary["dryer"]["used"], "dryer_limit": summary["dryer"]["limit"],
                "data_source": SOURCE_SIMULATION,
            })
        return pd.DataFrame(rows)

    def fairness_summary(self):
        df = self.weekly_usage_by_student()
        summary = {}
        for appliance_type in APPLIANCE_TYPES:
            uses = df[f"{appliance_type}_uses"]
            limit = df[f"{appliance_type}_limit"]
            summary[appliance_type] = {
                "total_uses": int(uses.sum()),
                "average_uses": round(float(uses.mean()), 2),
                "max_uses": int(uses.max()),
                "students_at_limit": int((uses >= limit).sum()),
                "students_without_use": int((uses == 0).sum()),
                "jain_fairness_index": jain_fairness_index(uses),
            }
        summary["data_source"] = SOURCE_SIMULATION
        return summary

    def historical_weekly_distribution(self):
        """Average machine-hours per weekday and appliance type (historical)."""
        df = self._history.frame
        if df.empty:
            return pd.DataFrame(columns=["day_index", "day_name", "appliance_type",
                                         "avg_machine_hours", "data_source"])
        df["day_index"] = df["timestamp"].dt.day_of_week
        per_day = df.groupby(["date", "day_index", "appliance_type"])["occupied_machines"].sum().reset_index()
        result = per_day.groupby(["day_index", "appliance_type"])["occupied_machines"].mean().round(1)
        result = result.reset_index(name="avg_machine_hours")
        result.insert(1, "day_name", result["day_index"].map(lambda i: DAY_NAMES[i]))
        result["data_source"] = SOURCE_HISTORY
        return result

    # ==================================================================
    # 6. Predicted peak hours (AI prediction)
    # ==================================================================
    def predicted_peak_hours(self, top_n=5):
        if self._predictor is None or not self._predictor.is_ready:
            return pd.DataFrame(columns=["appliance_type", "day_name", "hour",
                                         "predicted_occupancy_pct", "crowding_level", "data_source"])
        parts = [self._predictor.peak_hours(t, top_n) for t in APPLIANCE_TYPES]
        result = pd.concat(parts, ignore_index=True)
        return result[["appliance_type", "day_name", "hour", "predicted_occupancy_pct",
                       "crowding_level", "data_source"]]

    # ==================================================================
    # 7. Available capacity (live bookings + AI prediction)
    # ==================================================================
    def available_capacity(self, hours_ahead=24):
        """Free machine-minutes per upcoming opening hour, next to the predicted demand."""
        now = self._clock.now
        block = now.replace(minute=0)
        end = now + timedelta(hours=hours_ahead)
        open_reservations = self._reservations.open_reservations()
        rows = []
        while block < end:
            if OPEN_HOUR <= block.hour < CLOSE_HOUR:
                block_end = block + timedelta(hours=1)
                for appliance_type in APPLIANCE_TYPES:
                    machines = [a for a in self._reservations.appliances_of_type(appliance_type)
                                if not a.is_under_maintenance()]
                    ids = {a.appliance_id for a in machines}
                    booked = sum(overlap_minutes(r.start_time, r.end_time, block, block_end)
                                 for r in open_reservations if r.appliance_id in ids)
                    capacity = 60 * len(machines)
                    predicted = None
                    if self._predictor is not None and self._predictor.is_ready:
                        predicted = self._predictor.predict_occupancy(appliance_type, block)
                    rows.append({
                        "block_start": block, "period": time_period(block.hour),
                        "appliance_type": appliance_type, "working_machines": len(machines),
                        "booked_minutes": booked, "free_minutes": capacity - booked,
                        "free_capacity_pct": round(100 * (capacity - booked) / capacity, 1)
                        if capacity else 0.0,
                        "predicted_occupancy_pct": predicted,
                        "data_source": f"{SOURCE_SIMULATION} + {SOURCE_PREDICTION}",
                    })
            block += timedelta(hours=1)
        return pd.DataFrame(rows)

    def capacity_by_period(self, hours_ahead=24):
        df = self.available_capacity(hours_ahead)
        if df.empty:
            return df
        df["date"] = df["block_start"].dt.date
        grouped = df.groupby(["date", "period", "appliance_type"], sort=False).agg(
            free_minutes=("free_minutes", "sum"), booked_minutes=("booked_minutes", "sum"),
            avg_predicted_occupancy_pct=("predicted_occupancy_pct", "mean")).reset_index()
        grouped["avg_predicted_occupancy_pct"] = grouped["avg_predicted_occupancy_pct"].round(1)
        return grouped

    # ==================================================================
    # Headline numbers for KPI cards
    # ==================================================================
    def summary(self):
        utilization = self.utilization_by_type().set_index("appliance_type")["utilization_pct"]
        waits = self.waiting_time_statistics().set_index("appliance_type")
        no_shows = self.no_show_statistics().set_index("appliance_type")
        fairness = self.fairness_summary()
        model = None
        if self._predictor is not None and self._predictor.is_ready:
            model = self._predictor.selected_model_name
        avg_wait = waits.loc["all", "avg_wait_minutes"]
        return {
            "simulated_time": self._clock.now,
            "washer_utilization_pct": float(utilization.get("washer", 0.0)),
            "dryer_utilization_pct": float(utilization.get("dryer", 0.0)),
            "avg_wait_minutes": None if pd.isna(avg_wait) else float(avg_wait),
            "no_show_rate_pct": float(no_shows.loc["all", "no_show_rate_pct"]),
            "washer_fairness_index": fairness["washer"]["jain_fairness_index"],
            "dryer_fairness_index": fairness["dryer"]["jain_fairness_index"],
            "prediction_model": model,
        }
