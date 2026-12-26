"""The Reservation class: one booking of one machine by one student.

Life cycle of a reservation
---------------------------
    Scheduled --start()--> Active --complete()--> Completed
        |
        +--cancel(reason)--> Cancelled   (reason: No-show / by student / by admin)

The class guards its own state: for example, a completed reservation can never
be cancelled, and a cycle can only be started inside its start window.
"""
from datetime import timedelta

from .clock import format_time, parse_time
from .exceptions import LaundryError, error


class ReservationStatus:
    SCHEDULED = "Scheduled"
    ACTIVE = "Active"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"
    ALL = (SCHEDULED, ACTIVE, COMPLETED, CANCELLED)
    OPEN = (SCHEDULED, ACTIVE)  # reservations that still block a machine


class CancelReason:
    NO_SHOW = "No-show"
    STUDENT = "Cancelled by student"
    ADMIN = "Cancelled by admin"
    ALL = (NO_SHOW, STUDENT, ADMIN)


class ReservationSource:
    MANUAL = "manual"  # the student booked a time slot
    QUEUE = "queue"    # the system gave the student a machine from the waiting queue
    ALL = (MANUAL, QUEUE)


def _optional_time(text):
    """'' in a CSV file means 'no value'."""
    return parse_time(text) if text else None


def _time_or_blank(moment):
    return format_time(moment) if moment else ""


class Reservation:
    """A booking of one appliance by one student for one program."""

    # Column order of reservations.csv and cancelled_reservations.csv
    CSV_COLUMNS = ["reservation_id", "student_id", "appliance_id", "appliance_type",
                   "program", "start_time", "duration_minutes", "status", "source",
                   "created_at", "actual_start", "actual_end", "cancelled_at", "cancel_reason"]

    def __init__(self, reservation_id, student_id, appliance_id, appliance_type, program,
                 start_time, duration_minutes, created_at,
                 status=ReservationStatus.SCHEDULED, source=ReservationSource.MANUAL,
                 actual_start=None, actual_end=None, cancelled_at=None, cancel_reason=None):
        for label, value in (("Reservation ID", reservation_id), ("Student ID", student_id),
                             ("Appliance ID", appliance_id), ("Program", program)):
            if not str(value).strip():
                raise LaundryError(f"{label} cannot be empty.")
        if isinstance(duration_minutes, bool) or not isinstance(duration_minutes, int) \
                or duration_minutes <= 0:
            raise LaundryError("Duration must be a positive whole number of minutes.")
        if status not in ReservationStatus.ALL:
            raise LaundryError(f"Unknown reservation status: {status!r}.")
        if source not in ReservationSource.ALL:
            raise LaundryError(f"Unknown reservation source: {source!r}.")
        if cancel_reason is not None and cancel_reason not in CancelReason.ALL:
            raise LaundryError(f"Unknown cancel reason: {cancel_reason!r}.")
        if status == ReservationStatus.CANCELLED and cancel_reason is None:
            raise LaundryError("A cancelled reservation needs a cancel reason.")

        self._reservation_id = reservation_id
        self._student_id = student_id
        self._appliance_id = appliance_id
        self._appliance_type = appliance_type
        self._program = program
        self._start_time = start_time
        self._duration_minutes = duration_minutes
        self._created_at = created_at
        self._status = status
        self._source = source
        self._actual_start = actual_start
        self._actual_end = actual_end
        self._cancelled_at = cancelled_at
        self._cancel_reason = cancel_reason

    # ------------------------------------------------------------------
    # Read-only properties
    # `x = property(lambda self: self._x)` is a one-line shortcut for:
    #     @property
    #     def x(self):
    #         return self._x
    # ------------------------------------------------------------------
    reservation_id = property(lambda self: self._reservation_id)
    student_id = property(lambda self: self._student_id)
    appliance_id = property(lambda self: self._appliance_id)
    appliance_type = property(lambda self: self._appliance_type)
    program = property(lambda self: self._program)
    start_time = property(lambda self: self._start_time)
    duration_minutes = property(lambda self: self._duration_minutes)
    created_at = property(lambda self: self._created_at)
    status = property(lambda self: self._status)
    source = property(lambda self: self._source)
    actual_start = property(lambda self: self._actual_start)
    actual_end = property(lambda self: self._actual_end)
    cancelled_at = property(lambda self: self._cancelled_at)
    cancel_reason = property(lambda self: self._cancel_reason)

    @property
    def end_time(self):
        """When the machine becomes free again.

        Before the cycle starts this is the planned end. If the student starts
        a few minutes late, the cycle (and so the end time) shifts with them.
        """
        begin = self._actual_start or self._start_time
        return begin + timedelta(minutes=self._duration_minutes)

    # ------------------------------------------------------------------
    # Questions about the reservation
    # ------------------------------------------------------------------
    def is_open(self):
        """True while the reservation still blocks its machine."""
        return self._status in ReservationStatus.OPEN

    def overlaps(self, start, end):
        """Does this reservation's time window intersect [start, end)?

        Two intervals [s1, e1) and [s2, e2) overlap exactly when
        s1 < e2 and s2 < e1. Touching intervals (e1 == s2) do NOT overlap.
        """
        return self._start_time < end and start < self.end_time

    def no_show_deadline(self, grace_minutes):
        """Latest moment the student may still start the cycle."""
        return self._start_time + timedelta(minutes=grace_minutes)

    def is_within_start_window(self, now, grace_minutes):
        """A cycle may be started from start_time until (not including) the deadline."""
        return self._start_time <= now < self.no_show_deadline(grace_minutes)

    def is_no_show(self, now, grace_minutes):
        """True if the student did not start in time and the booking must be cancelled."""
        return (self._status == ReservationStatus.SCHEDULED
                and now >= self.no_show_deadline(grace_minutes))

    def is_cycle_finished(self, now):
        return self._status == ReservationStatus.ACTIVE and now >= self.end_time

    def counts_toward_weekly_limit(self):
        """Fair-access rule: does this booking use up one of the weekly uses?

        Counts:        Scheduled, Active, Completed, No-show,
                       and LATE student cancellations (after the start time).
        Does not count: student cancellations BEFORE the start time,
                       and cancellations made by the admin (not the student's fault).
        """
        if self._status != ReservationStatus.CANCELLED:
            return True
        if self._cancel_reason == CancelReason.NO_SHOW:
            return True
        if self._cancel_reason == CancelReason.STUDENT:
            return self._cancelled_at is not None and self._cancelled_at >= self._start_time
        return False

    # ------------------------------------------------------------------
    # State changes
    # ------------------------------------------------------------------
    def start(self, now, grace_minutes):
        """The student starts the cycle."""
        if self._status != ReservationStatus.SCHEDULED:
            raise error("error.cannot_start_status", reservation_id=self._reservation_id, status=self._status)
        if not self.is_within_start_window(now, grace_minutes):
            deadline = self.no_show_deadline(grace_minutes)
            raise error("error.outside_start_window", start_time=f"{self._start_time:%H:%M}",
                        deadline_time=f"{deadline:%H:%M}")
        self._status = ReservationStatus.ACTIVE
        self._actual_start = now

    def complete(self, now):
        """The cycle has ended."""
        if self._status != ReservationStatus.ACTIVE:
            raise error("error.not_running", reservation_id=self._reservation_id)
        if now < self.end_time:
            raise error("error.cycle_not_finished", end_time=f"{self.end_time:%H:%M}")
        self._status = ReservationStatus.COMPLETED
        self._actual_end = now

    def cancel(self, now, reason):
        """Cancel a reservation that has not started yet."""
        if self._status != ReservationStatus.SCHEDULED:
            raise error("error.cancel_only_scheduled")
        if reason not in CancelReason.ALL:
            raise LaundryError(f"Unknown cancel reason: {reason!r}.")
        self._status = ReservationStatus.CANCELLED
        self._cancelled_at = now
        self._cancel_reason = reason

    # ------------------------------------------------------------------
    # Saving / loading (one CSV row)
    # ------------------------------------------------------------------
    def to_dict(self):
        return {
            "reservation_id": self._reservation_id,
            "student_id": self._student_id,
            "appliance_id": self._appliance_id,
            "appliance_type": self._appliance_type,
            "program": self._program,
            "start_time": format_time(self._start_time),
            "duration_minutes": self._duration_minutes,
            "status": self._status,
            "source": self._source,
            "created_at": format_time(self._created_at),
            "actual_start": _time_or_blank(self._actual_start),
            "actual_end": _time_or_blank(self._actual_end),
            "cancelled_at": _time_or_blank(self._cancelled_at),
            "cancel_reason": self._cancel_reason or "",
        }

    @classmethod
    def from_dict(cls, data):
        """Build a Reservation from a CSV row (all values arrive as text)."""
        return cls(
            reservation_id=data["reservation_id"],
            student_id=data["student_id"],
            appliance_id=data["appliance_id"],
            appliance_type=data["appliance_type"],
            program=data["program"],
            start_time=parse_time(data["start_time"]),
            duration_minutes=int(data["duration_minutes"]),
            created_at=parse_time(data["created_at"]),
            status=data["status"],
            source=data.get("source") or ReservationSource.MANUAL,
            actual_start=_optional_time(data.get("actual_start")),
            actual_end=_optional_time(data.get("actual_end")),
            cancelled_at=_optional_time(data.get("cancelled_at")),
            cancel_reason=data.get("cancel_reason") or None,
        )

    def __repr__(self):
        return (f"Reservation({self._reservation_id}, {self._student_id} -> {self._appliance_id}, "
                f"{self._start_time:%a %H:%M}, {self._status})")
