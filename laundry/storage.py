"""DataStorage: the ONLY class that reads and writes files.

File layout
-----------
    data/seed/   original demo data (never modified by the program)
    data/        live data, changed while the app runs

On the very first run, every file missing from data/ is copied from data/seed/.
"Reset simulation" copies all seed files back, giving an identical clean start.

Formats
-------
    JSON : users, appliances, settings, queue, simulation clock, notifications
           (object-like data -> matches each class's to_dict()/from_dict())
    CSV  : reservations, cancelled reservations, usage history
           (table-like data -> easy to analyse with Pandas later)

Consistency
-----------
Every file is written "atomically": first to a temporary file, then the
temporary file replaces the real one in a single step. If the program crashes
during saving, the old file stays intact - we never end up with half a file.
"""
import copy
import csv
import io
import json
import os
import shutil
import time
from pathlib import Path

from .appliances import appliance_from_dict
from .clock import SimulationClock, parse_time
from .exceptions import LaundryError
from .reservation import Reservation, ReservationStatus
from .users import user_from_dict

# Used when settings.json is missing a value.
DEFAULT_SETTINGS = {
    "weekly_limits": {"washer": 3, "dryer": 3},  # uses per student per week, per type
    "max_upcoming_per_type": 1,                  # open bookings per student per type
    "no_show_grace_minutes": 10,                 # minutes to start before auto-cancel
    "reserved_lead_minutes": 15,                 # show "Reserved" this long before start
    "booking_horizon_days": 7,                   # how far ahead students may book
    "simulation_start": "2026-12-09 18:00",      # Wednesday evening (busy period)
}

APPLIANCE_TYPES = ("washer", "dryer")


class DataStorage:
    """Loads objects from files and saves them back."""

    USERS_FILE = "users.json"
    APPLIANCES_FILE = "appliances.json"
    SETTINGS_FILE = "settings.json"
    QUEUE_FILE = "queue.json"
    CLOCK_FILE = "simulation_state.json"
    NOTIFICATIONS_FILE = "notifications.json"
    RESERVATIONS_FILE = "reservations.csv"
    CANCELLED_FILE = "cancelled_reservations.csv"
    USAGE_HISTORY_FILE = "usage_history.csv"
    QUEUE_HISTORY_FILE = "queue_history.csv"
    SIMULATION_LOG_FILE = "simulation_log.json"

    def __init__(self, data_dir, seed_dir=None):
        self._data_dir = Path(data_dir)
        self._seed_dir = Path(seed_dir) if seed_dir else self._data_dir / "seed"
        if not self._seed_dir.is_dir():
            raise LaundryError(f"Seed data folder not found: {self._seed_dir}")
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._written = {}   # filename -> (text, file signature) of our last write
        self.ensure_data_files()

    @property
    def data_dir(self):
        return self._data_dir

    # ==================================================================
    # Seed handling
    # ==================================================================
    def _seed_files(self):
        return [f for f in self._seed_dir.iterdir() if f.is_file()]

    def ensure_data_files(self):
        """First run: copy every seed file that does not exist yet in data/."""
        for seed_file in self._seed_files():
            target = self._data_dir / seed_file.name
            if not target.exists():
                shutil.copy2(seed_file, target)

    def reset_to_seed(self):
        """Restore the original demo data (used by 'Reset simulation')."""
        seed_names = {f.name for f in self._seed_files()}
        # Remove live files that are not part of the seed (e.g. saved clock state).
        for live_file in self._data_dir.iterdir():
            if (live_file.is_file() and live_file.suffix in (".json", ".csv")
                    and live_file.name not in seed_names):
                live_file.unlink()
        for seed_file in self._seed_files():
            shutil.copy2(seed_file, self._data_dir / seed_file.name)

    # ==================================================================
    # Low-level helpers
    # ==================================================================
    def _path(self, filename):
        return self._data_dir / filename

    @staticmethod
    def _signature(path):
        """Identify one written version of a file.

        The modification time alone is not enough: two writes within the same
        clock tick get the same time. Every atomic write creates a new file, so
        the file ID (st_ino) tells them apart.
        """
        info = path.stat()
        return info.st_mtime_ns, info.st_size, info.st_ino

    def _atomic_write(self, filename, write_function, newline=None, encoding="utf-8"):
        """Write via a temporary file, then swap it in (see module docstring).

        Unchanged files are skipped: if the new text equals what this object
        wrote last time AND nobody touched the file since (same
        signature), writing again would change nothing. This saves many disk writes
        (and OneDrive syncs), because save_all() is called after every action.
        """
        buffer = io.StringIO()
        write_function(buffer)
        text = buffer.getvalue()
        target = self._path(filename)
        cached = self._written.get(filename)
        if cached and target.exists() and cached == (text, self._signature(target)):
            return

        temp = target.with_name(target.name + ".tmp")
        with open(temp, "w", encoding=encoding, newline=newline) as file:
            file.write(text)
        # On Windows, OneDrive or an open Excel window can briefly lock a file,
        # so we retry a few times before giving up.
        for attempt in range(5):
            try:
                os.replace(temp, target)
                self._written[filename] = (text, self._signature(target))
                return
            except PermissionError:
                if attempt == 4:
                    raise LaundryError(f"Could not save {filename}: the file is locked "
                                       "(is it open in Excel?).")
                time.sleep(0.2)

    def read_json(self, filename, default=None):
        path = self._path(filename)
        if not path.exists():
            return default
        with open(path, encoding="utf-8") as file:
            return json.load(file)

    def write_json(self, filename, data):
        self._atomic_write(filename,
                           lambda file: json.dump(data, file, indent=2, ensure_ascii=False))

    def file_path(self, filename):
        """Full path of a live data file (used by Pandas-based readers)."""
        return self._path(filename)

    def write_dataframe(self, filename, dataframe):
        """Atomically save a Pandas DataFrame as CSV."""
        self._atomic_write(filename, lambda file: dataframe.to_csv(file, index=False),
                           newline="")

    def read_csv(self, filename):
        """Return a list of dictionaries, one per row (values are strings)."""
        path = self._path(filename)
        if not path.exists():
            return []
        # utf-8-sig also accepts files saved by Excel (which adds a BOM).
        with open(path, newline="", encoding="utf-8-sig") as file:
            return list(csv.DictReader(file))

    def write_csv(self, filename, rows, columns):
        def write_rows(file):
            writer = csv.DictWriter(file, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
        # utf-8-sig lets Excel display Turkish characters (ş, ğ, ü ...) correctly.
        self._atomic_write(filename, write_rows, newline="", encoding="utf-8-sig")

    # ==================================================================
    # Settings
    # ==================================================================
    def load_settings(self):
        """Saved settings merged on top of the defaults, then validated."""
        saved = self.read_json(self.SETTINGS_FILE, {}) or {}
        settings = copy.deepcopy(DEFAULT_SETTINGS)
        for key, value in saved.items():
            if key == "weekly_limits":
                settings["weekly_limits"].update(value)
            else:
                settings[key] = value
        self.validate_settings(settings)
        return settings

    def save_settings(self, settings):
        self.validate_settings(settings)
        self.write_json(self.SETTINGS_FILE, settings)

    @staticmethod
    def validate_settings(settings):
        def is_positive_int(value):
            return isinstance(value, int) and not isinstance(value, bool) and value > 0

        for appliance_type in APPLIANCE_TYPES:
            if not is_positive_int(settings["weekly_limits"].get(appliance_type)):
                raise LaundryError(f"Weekly limit for {appliance_type}s must be a positive whole number.")
        for key in ("max_upcoming_per_type", "no_show_grace_minutes",
                    "reserved_lead_minutes", "booking_horizon_days"):
            if not is_positive_int(settings.get(key)):
                raise LaundryError(f"Setting '{key}' must be a positive whole number.")
        try:
            parse_time(settings["simulation_start"])
        except (KeyError, ValueError):
            raise LaundryError("Setting 'simulation_start' must look like 'YYYY-MM-DD HH:MM'.")

    # ==================================================================
    # Users and appliances (JSON)
    # ==================================================================
    def load_users(self):
        """Return {user_id: Student/DormAdmin object}."""
        users = {}
        for data in self.read_json(self.USERS_FILE, []):
            user = user_from_dict(data)
            if user.user_id in users:
                raise LaundryError(f"Duplicate user ID in {self.USERS_FILE}: {user.user_id}")
            users[user.user_id] = user
        return users

    def save_users(self, users):
        self.write_json(self.USERS_FILE, [user.to_dict() for user in users.values()])

    def load_appliances(self):
        """Return {appliance_id: WashingMachine/DryerMachine object}."""
        appliances = {}
        for data in self.read_json(self.APPLIANCES_FILE, []):
            appliance = appliance_from_dict(data)
            if appliance.appliance_id in appliances:
                raise LaundryError(f"Duplicate appliance ID: {appliance.appliance_id}")
            appliances[appliance.appliance_id] = appliance
        return appliances

    def save_appliances(self, appliances):
        # Polymorphism: each object's own to_dict() adds its subclass fields.
        self.write_json(self.APPLIANCES_FILE, [a.to_dict() for a in appliances.values()])

    # ==================================================================
    # Reservations (CSV)
    # ==================================================================
    def load_reservations(self):
        """Read both reservation files and return one list sorted by start time."""
        rows = self.read_csv(self.RESERVATIONS_FILE) + self.read_csv(self.CANCELLED_FILE)
        reservations = [Reservation.from_dict(row) for row in rows]
        ids = [r.reservation_id for r in reservations]
        if len(ids) != len(set(ids)):
            raise LaundryError("Duplicate reservation IDs found in the reservation files.")
        return sorted(reservations, key=lambda r: (r.start_time, r.reservation_id))

    def save_reservations(self, reservations):
        """Cancelled reservations go to their own history file, the rest to reservations.csv."""
        ordered = sorted(reservations, key=lambda r: (r.start_time, r.reservation_id))
        active_rows = [r.to_dict() for r in ordered if r.status != ReservationStatus.CANCELLED]
        cancelled_rows = [r.to_dict() for r in ordered if r.status == ReservationStatus.CANCELLED]
        self.write_csv(self.RESERVATIONS_FILE, active_rows, Reservation.CSV_COLUMNS)
        self.write_csv(self.CANCELLED_FILE, cancelled_rows, Reservation.CSV_COLUMNS)

    # ==================================================================
    # Queue, clock and notifications (JSON) - used by the Step 4 managers
    # ==================================================================
    def load_queue(self):
        data = self.read_json(self.QUEUE_FILE, {}) or {}
        return {t: list(data.get(t, [])) for t in APPLIANCE_TYPES}

    def save_queue(self, queue_data):
        self.write_json(self.QUEUE_FILE, queue_data)

    def load_queue_history(self):
        """Finished queue entries (for the waiting-time reports)."""
        return self.read_csv(self.QUEUE_HISTORY_FILE)

    def save_queue_history(self, rows, columns):
        self.write_csv(self.QUEUE_HISTORY_FILE, rows, columns)

    def load_clock(self, settings):
        """Continue from the saved simulated time, or start fresh from the settings."""
        state = self.read_json(self.CLOCK_FILE)
        if state:
            return SimulationClock.from_dict(state)
        return SimulationClock(parse_time(settings["simulation_start"]))

    def save_clock(self, clock):
        self.write_json(self.CLOCK_FILE, clock.to_dict())

    def load_simulation_log(self):
        """What happened in each clock jump (shown in the GUI's event log)."""
        return self.read_json(self.SIMULATION_LOG_FILE, []) or []

    def save_simulation_log(self, entries):
        self.write_json(self.SIMULATION_LOG_FILE, entries)

    def load_notifications(self):
        return self.read_json(self.NOTIFICATIONS_FILE, []) or []

    def save_notifications(self, notifications):
        self.write_json(self.NOTIFICATIONS_FILE, notifications)
