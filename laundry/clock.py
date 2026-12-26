"""Simulated clock shared by every module of the system.

Why a simulated clock?
----------------------
* The live demo must never wait for real time to pass.
* Results must be identical on every run (no surprises during a live demo).

Therefore NO module in this project calls datetime.now(). Exactly one
SimulationClock object is created and the SAME object is given to every class
that needs to know the current time.
"""
from datetime import datetime, timedelta

from .exceptions import LaundryError

# One single text format for all dates/times stored in CSV and JSON files.
TIME_FORMAT = "%Y-%m-%d %H:%M"


def parse_time(text):
    """Convert a 'YYYY-MM-DD HH:MM' string (as stored in files) to a datetime."""
    return datetime.strptime(str(text).strip(), TIME_FORMAT)


def format_time(moment):
    """Convert a datetime to the 'YYYY-MM-DD HH:MM' string used in files."""
    return moment.strftime(TIME_FORMAT)


class SimulationClock:
    """A clock that only moves when we tell it to (minute precision)."""

    def __init__(self, start_time, current_time=None):
        # Seconds are irrelevant for laundry, so we drop them everywhere.
        self._start_time = start_time.replace(second=0, microsecond=0)
        if current_time is None:
            current_time = self._start_time
        current_time = current_time.replace(second=0, microsecond=0)
        if current_time < self._start_time:
            raise LaundryError("The current time cannot be before the simulation start.")
        self._current_time = current_time

    # ----- read-only properties (encapsulation: nobody can set the time directly)
    @property
    def now(self):
        """The current simulated time."""
        return self._current_time

    @property
    def start_time(self):
        """The time the simulation started at (used by reset)."""
        return self._start_time

    @property
    def elapsed_minutes(self):
        """How many simulated minutes have passed since the start."""
        return int((self._current_time - self._start_time).total_seconds() // 60)

    # ----- changing the time
    def advance(self, minutes):
        """Move the clock forward by a positive whole number of minutes."""
        if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes <= 0:
            raise LaundryError("The clock can only advance by a positive whole number of minutes.")
        self._current_time += timedelta(minutes=minutes)
        return self._current_time

    def reset(self):
        """Go back to the simulation start time."""
        self._current_time = self._start_time

    # ----- helpers used by other modules
    def week_start(self, moment=None):
        """Monday 00:00 of the week that contains `moment` (default: now).

        Weekly usage limits are counted from this moment.
        """
        moment = moment or self._current_time
        monday = moment - timedelta(days=moment.weekday())
        return monday.replace(hour=0, minute=0, second=0, microsecond=0)

    def minutes_until(self, moment):
        """Whole minutes from now until `moment` (negative if it is in the past)."""
        return int((moment - self._current_time).total_seconds() // 60)

    # ----- saving / loading
    def to_dict(self):
        return {"start_time": format_time(self._start_time),
                "current_time": format_time(self._current_time)}

    @classmethod
    def from_dict(cls, data):
        return cls(parse_time(data["start_time"]), parse_time(data["current_time"]))

    def __str__(self):
        return self._current_time.strftime("%A %d %b %Y, %H:%M")
