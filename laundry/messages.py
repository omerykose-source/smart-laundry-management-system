"""Message catalogue: every text the backend shows to a user has a KEY.

Why?  The interface is bilingual (Turkish / English), but the business rules
live in the backend. Instead of building finished English sentences, the
backend creates a `Message`:

    Message("notify.laundry_ready", appliance="Washer 1")

A Message IS a normal Python string (a subclass of `str`) containing the
English text, so the backend, the files and the tests work exactly as before.
In addition it remembers its `key` and `params`, so the interface can render
the SAME message again in another language (see ui/i18n.py).

Parameter naming rules (they decide how a value is displayed):
    *_dt                    date-time  -> "Wed 18:00"   (weekday + time)
    *_date                  date       -> "07 Dec"
    *_time                  already formatted "18:10" text (same in all languages)
    appliance, *_appliance  machine name ("Washer 1")
    appliance_type          "washer" / "dryer"        appliance_types: plural
    program                 program name ("Cotton")   programs: a list of them
    status, *_status        appliance / reservation status
    *model                  prediction model name
    a nested Message        is rendered in the same language
"""
from datetime import datetime

from .clock import format_time, parse_time

MESSAGES = {
    # ----- reservations -------------------------------------------------
    "error.reservation_not_found": "Reservation {reservation_id} does not exist.",
    "error.unknown_user": "Unknown user ID: {user_id}.",
    "error.not_a_student": "{name} is not allowed to reserve appliances (only students can).",
    "error.unknown_appliance": "Unknown appliance: {appliance_id}.",
    "error.booking_in_maintenance": "{appliance} is under maintenance and cannot be booked.",
    "error.start_in_past": "The start time {start_dt} is in the past (it is now {now_dt}).",
    "error.beyond_horizon": "Bookings can be made at most {days} days in advance.",
    "error.outside_opening_hours": (
        "The laundry room is open {open_time}-{close_time}. A {program} cycle ({duration} min) plus the "
        "{grace}-minute start window must finish by midnight, so the allowed start times are "
        "{open_time} to {latest_time}."),
    "error.booking_conflict": (
        "{appliance} is already booked from {from_dt} to {to_time} (including the {grace}-minute "
        "start window). Please choose another time or machine."),
    "error.start_own_only": "You can only start your own reservations.",
    "error.cancel_own_only": "You can only cancel your own reservations.",
    "error.machine_in_maintenance": "{appliance} is under maintenance.",
    "error.two_running_cycles": "Data problem: {appliance} has more than one running cycle ({ids}).",
    "error.cannot_start_status": "Reservation {reservation_id} is {status} and cannot be started.",
    "error.outside_start_window": "This reservation can only be started between {start_time} and {deadline_time}.",
    "error.not_running": "Reservation {reservation_id} is not running.",
    "error.cycle_not_finished": "The cycle only ends at {end_time}.",
    "error.cancel_only_scheduled": "Only reservations that have not started yet can be cancelled.",
    # ----- fairness -----------------------------------------------------
    "error.unknown_appliance_type": "Unknown appliance type: '{value}'.",
    "error.unknown_appliance_type_hint": "Unknown appliance type: '{value}'. Use 'washer' or 'dryer'.",
    "error.weekly_limit": (
        "{name} has already used {used} of {limit} weekly {appliance_type} uses (week of {week_date}). "
        "No-shows and late cancellations count as uses. The limit resets on Monday."),
    "error.open_booking_exists": (
        "{name} already has an upcoming or running {appliance_type} reservation ({ids}). "
        "Finish or cancel it before booking another one."),
    # ----- appliances ---------------------------------------------------
    "error.invalid_program": "'{program}' is not a program of {appliance}. Choose one of: {programs}.",
    "error.cannot_reserve_status": "{appliance} cannot be reserved because it is {status}.",
    "error.not_reserved": "{appliance} is not reserved, so it cannot be released.",
    "error.already_running": "{appliance} is already running a cycle.",
    "error.reserved_for_other": "{appliance} is reserved for another student.",
    "error.not_running_cycle": "{appliance} is not running a cycle.",
    "error.running_wait": "{appliance} is running. Wait until the cycle finishes.",
    "error.not_in_maintenance": "{appliance} is not under maintenance.",
    # ----- queue --------------------------------------------------------
    "error.already_in_queue": "You are already in the {appliance_type} queue (position #{position}).",
    "error.queue_closed": "All {appliance_types} are under maintenance, so the queue is closed.",
    "error.not_in_queue": "You are not in the {appliance_type} queue.",
    # ----- system / administration ---------------------------------------
    "error.data_inconsistent": (
        "The saved data is inconsistent: reservation {reservation_id} refers to an unknown student or "
        "appliance. Use 'Reset simulation' to restore the demo data."),
    "error.admins_only": "Only dormitory administrators can do this.",
    "error.admins_only_settings": "Only dormitory administrators can change the settings.",
    "error.running_cannot_maintain": "{appliance} is running a cycle. Wait until it finishes.",
    "error.already_in_maintenance": "{appliance} is already under maintenance.",
    "error.advance_invalid": "Time can only be advanced by a positive whole number of minutes.",
    "error.advance_too_large": "Time can be advanced by at most 24 hours at once.",
    "error.no_history": "No historical usage data is available, so demand cannot be predicted yet.",
    "error.model_not_ready": "The prediction model is not available (no historical data).",
    # ----- notifications ------------------------------------------------
    "notify.reservation_confirmed": (
        "Reservation {reservation_id} confirmed: {appliance}, {program}, {start_dt}-{end_time}. "
        "Start it before {deadline_time}."),
    "notify.queue_assigned": (
        "Your turn! {appliance} has been assigned to you from the {appliance_type} queue ({program}). "
        "Start it before {deadline_time}, otherwise it goes to the next student."),
    "notify.cycle_started": "{appliance} started ({program}). Your laundry will be ready at {end_time}.",
    "notify.cancelled_by_student": "Reservation {reservation_id} on {appliance} cancelled. {note}",
    "note.late_cancel_counts": "It was cancelled after its start time, so it still counts as a weekly use.",
    "note.cancel_does_not_count": "It does not count toward your weekly limit.",
    "notify.cancelled_by_admin": (
        "Reservation {reservation_id} on {appliance} was cancelled by the dormitory administration "
        "({admin_name}). It does not count toward your weekly limit."),
    "notify.cancelled_for_maintenance": (
        "Reservation {reservation_id} on {appliance} was cancelled because the machine needs maintenance. "
        "It does not count toward your weekly limit. Please book another machine."),
    "notify.laundry_ready": (
        "Your laundry in {appliance} is ready! Please collect it so the next student can use the machine."),
    "notify.no_show_student": (
        "Reservation {reservation_id} on {appliance} was cancelled because the cycle was not started by "
        "{deadline_time}. This no-show counts toward your weekly limit."),
    "notify.no_show_admin": (
        "No-show: {name} did not start {appliance} (reservation {reservation_id}). The machine was released."),
    "notify.queue_joined": "You joined the {appliance_type} queue at position #{position}. Estimated wait: {wait}.",
    "note.wait_minutes": "about {minutes} min",
    "note.machine_free_now": "a machine is free now",
    "notify.queue_left": "You left the {appliance_type} queue.",
    "notify.queue_left_booked": "You left the {appliance_type} queue. You booked {appliance_id} instead.",
    "notify.queue_removed": "You were removed from the {appliance_type} queue: {problem}",
    "notify.maintenance_on": "{admin_name} put {appliance} under maintenance ({count} reservation(s) cancelled).",
    "notify.maintenance_off": "{appliance} is back in service.",
    # ----- start-up recovery -------------------------------------------
    "recovery.queue_unknown_user": "Removed unknown user {user_id} from the {appliance_type} queue.",
    "recovery.queue_duplicate": "Removed duplicate entry of {user_id} from the {appliance_type} queue.",
    "recovery.cancelled_maintenance": "Cancelled {reservation_id}: {appliance} is under maintenance.",
    "recovery.status_corrected": "{appliance}: status corrected from '{old_status}' to '{new_status}'.",
    # ----- simulation log and demo scenario -----------------------------
    "log.clock_advanced": "Clock advanced {minutes} min",
    "log.scenario_loaded": "Demo scenario loaded: {title}",
    "scenario.title": "Wednesday evening rush",
    "scenario.started": "{name} started {appliance} ({program}, ready {end_time}).",
    "scenario.no_show_pending": (
        "{name} reserved {appliance} for {start_time} but has not started it "
        "(automatic no-show at {deadline_time})."),
    "scenario.queue_waiting": (
        "{name} joined the washer queue - every washer is busy, reserved or in maintenance."),
    "scenario.seed_running": (
        "Seed data: {name} is washing on {appliance} (ready {end_time}); "
        "{maintenance_appliance} is under maintenance."),
    "scenario.seed_booked": (
        "Seed data: {name} booked {appliance} for {start_time}; "
        "{other_name} has used all {limit} weekly washer uses."),
    "demo.step_1": "Dashboard: no free washer, 2 free dryers, 3/3 washer uses left.",
    "demo.step_2": "Reservations → Washing machine · Cotton · Today · 18:45 · Washer 3 → Confirm (success).",
    "demo.step_3": "Reservations → Washing machine → Confirm → refused: 3 of 3 weekly washer uses.",
    "demo.step_4": "Waiting Queue → washer · Quick Wash → Join (position #2, estimated wait).",
    "demo.step_5": "Sidebar: +10 min → 18:10 Emre's no-show, Washer 1 assigned to Elif (queue #1).",
    "demo.step_6": "Dashboard → My reservations → Start (Washer 1, ready 18:40).",
    "demo.step_7": "Sidebar: +30 min → Deniz and Zeynep finish, Elif's wash is ready, Washer 1 goes to Mehmet.",
    "demo.step_8": "Smart Recommendations → Washing machine · Cotton → Find the best time slots.",
    "demo.step_9": "Overview, then Analytics & Reports (heatmap, model comparison).",
    "demo.any_account": "any account",
    # ----- prediction model selection -----------------------------------
    "model.reason_insufficient": (
        "Only {weeks} week(s) of history are available - not enough to compare models fairly, so the "
        "simple baseline ({model}) is used."),
    "model.reason_baseline_best": (
        "{model} had the lowest error on the last {test_weeks} weeks (MAE {mae} points), so the simpler "
        "model is used."),
    "model.reason_too_small": (
        "{best_model} was only {improvement} points better than {model} - too small to justify a more "
        "complex model, so the simpler baseline is kept."),
    "model.reason_better": (
        "{best_model} reduced the MAE from {baseline_mae} to {best_mae} points on the last {test_weeks} "
        "weeks, so it is used for the forecasts."),
}


class MessageFormatter:
    """Turns a Message into text. This base class produces ENGLISH.

    The GUI defines a Turkish subclass that overrides the methods below
    (method overriding + polymorphism: render() never asks which language).
    """

    DAY_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    APPLIANCE_PARAMS = {"appliance", "maintenance_appliance"}
    STATUS_PARAMS = {"status", "old_status", "new_status"}

    def template(self, key):
        return MESSAGES[key]

    def datetime(self, moment):
        return f"{self.DAY_ABBR[moment.weekday()]} {moment:%H:%M}"

    def date(self, moment):
        return f"{moment.day:02d} {self.MONTH_ABBR[moment.month - 1]}"

    def appliance(self, name):
        return name

    def appliance_type(self, appliance_type):
        return appliance_type

    def appliance_types(self, appliance_type):
        return appliance_type + "s"

    def program(self, program):
        return program

    def status(self, status):
        return status

    def model(self, model_name):
        return model_name

    def param(self, name, value):
        """Display one parameter according to its name (see the module docstring)."""
        if isinstance(value, Message):
            return self.render(value)
        if isinstance(value, dict) and "key" in value:
            return self.render(Message.from_dict(value))
        if name.endswith("_dt"):
            return self.datetime(_as_datetime(value))
        if name.endswith("_date"):
            return self.date(_as_datetime(value))
        if name in self.APPLIANCE_PARAMS:
            return self.appliance(value)
        if name == "appliance_type":
            return self.appliance_type(value)
        if name == "appliance_types":
            return self.appliance_types(value)
        if name == "program":
            return self.program(value)
        if name == "programs":
            return ", ".join(self.program(p) for p in value)
        if name in self.STATUS_PARAMS:
            return self.status(value)
        if name.endswith("model"):
            return self.model(value)
        return str(value)

    def render_parts(self, key, params):
        shown = {name: self.param(name, value) for name, value in params.items()}
        return self.template(key).format(**shown)

    def render(self, message):
        return self.render_parts(message.key, message.params)


ENGLISH = MessageFormatter()


class Message(str):
    """A user-facing message: English text + key + parameters (see module docstring)."""

    def __new__(cls, key, **params):
        if key not in MESSAGES:
            raise KeyError(f"Unknown message key: {key}")
        message = str.__new__(cls, ENGLISH.render_parts(key, params))
        message.key, message.params = key, params
        return message

    def to_dict(self):
        """JSON-friendly form (date-times as text, nested messages as dicts)."""
        return {"key": self.key, "params": {n: _encode(v) for n, v in self.params.items()}}

    @classmethod
    def from_dict(cls, data):
        return cls(data["key"], **{n: _decode(v) for n, v in data.get("params", {}).items()})


def message_to_json(value):
    """A Message becomes {"text", "key", "params"}; a plain string stays a string."""
    if isinstance(value, Message):
        return {"text": str(value), **value.to_dict()}
    return value


def message_from_json(value):
    """Reverse of message_to_json (older files contain plain strings)."""
    if isinstance(value, dict) and value.get("key") in MESSAGES:
        return Message.from_dict(value)
    if isinstance(value, dict):
        return value.get("text", "")
    return value


def _encode(value):
    if isinstance(value, Message):
        return value.to_dict()
    if isinstance(value, datetime):
        return format_time(value)
    if isinstance(value, (list, tuple)):
        return [_encode(v) for v in value]
    return value


def _decode(value):
    if isinstance(value, dict) and "key" in value:
        return Message.from_dict(value)
    return value


def _as_datetime(value):
    return value if isinstance(value, datetime) else parse_time(value)
