"""QueueManager: fair First-Come-First-Served (FCFS) waiting queues.

* There is one queue for washers and one for dryers.
* Students wait for "any free machine of that type", not a specific machine.
* When a machine is free, the FIRST student in line gets it: the system
  creates a reservation for them that starts right now (source = "queue").
  The normal 10-minute no-show rule applies, so if they do not show up the
  machine moves on to the next student automatically.
* Strict FCFS: if no machine fits the student at the front, nobody behind
  them may overtake.
* The fairness rules are checked twice: when joining AND again when a machine
  is assigned. A student who became ineligible in the meantime (e.g. the admin
  lowered the limit) is removed from the queue with a notification.
"""
from datetime import timedelta

from .clock import format_time, parse_time
from .exceptions import LaundryError, error
from .messages import Message
from .fairness import APPLIANCE_TYPES
from .opening_hours import earliest_start
from .reservation import ReservationSource


class QueueOutcome:
    """How a queue entry ended (stored in queue_history.csv for the reports)."""
    ASSIGNED = "Assigned"
    LEFT = "Left queue"
    REMOVED = "Removed (not eligible)"


class QueueEntry:
    """One student waiting in one queue."""

    def __init__(self, student_id, appliance_type, program, joined_at, heavy_load=False):
        self._student_id = student_id
        self._appliance_type = appliance_type
        self._program = program
        self._joined_at = joined_at
        self._heavy_load = bool(heavy_load)

    student_id = property(lambda self: self._student_id)
    appliance_type = property(lambda self: self._appliance_type)
    program = property(lambda self: self._program)
    joined_at = property(lambda self: self._joined_at)
    heavy_load = property(lambda self: self._heavy_load)

    def waiting_minutes(self, now):
        return int((now - self._joined_at).total_seconds() // 60)

    def to_dict(self):
        return {"student_id": self._student_id, "appliance_type": self._appliance_type,
                "program": self._program, "heavy_load": self._heavy_load,
                "joined_at": format_time(self._joined_at)}

    @classmethod
    def from_dict(cls, data):
        return cls(data["student_id"], data["appliance_type"], data["program"],
                   parse_time(data["joined_at"]), data.get("heavy_load", False))

    def __repr__(self):
        return f"QueueEntry({self._student_id}, {self._appliance_type}, {self._program})"


class QueueManager:

    HISTORY_COLUMNS = ["student_id", "appliance_type", "program", "joined_at", "left_at",
                       "wait_minutes", "outcome", "reservation_id"]

    def __init__(self, clock, policy, reservation_manager, notifications,
                 saved_queues=None, saved_history=None):
        self._clock = clock
        self._policy = policy
        self._reservations = reservation_manager
        self._notifications = notifications
        saved_queues = saved_queues or {}
        # A list per type; index 0 is the front of the queue.
        self._queues = {t: [QueueEntry.from_dict(d) for d in saved_queues.get(t, [])]
                        for t in APPLIANCE_TYPES}
        self._history = [dict(row) for row in (saved_history or [])]

    # ==================================================================
    # Looking at the queues
    # ==================================================================
    def _check_type(self, appliance_type):
        if appliance_type not in self._queues:
            raise error("error.unknown_appliance_type_hint", value=appliance_type)

    def entries(self, appliance_type):
        self._check_type(appliance_type)
        return list(self._queues[appliance_type])

    def _find(self, student_id, appliance_type):
        for entry in self._queues[appliance_type]:
            if entry.student_id == student_id:
                return entry
        return None

    def position(self, student_id, appliance_type):
        """1-based position in the queue, or None if the student is not waiting."""
        self._check_type(appliance_type)
        for index, entry in enumerate(self._queues[appliance_type], start=1):
            if entry.student_id == student_id:
                return index
        return None

    def is_waiting(self, student_id, appliance_type):
        return self.position(student_id, appliance_type) is not None

    def estimated_waits(self, appliance_type):
        """{student_id: estimated minutes until a machine is assigned}.

        Simple simulation:
          1. find when each working machine of this type becomes free;
          2. walk through the queue in order; each student gets the machine
             that becomes free first;
          3. that machine is then busy for the student's program duration.
        Opening hours are respected: a cycle that cannot finish before
        midnight is moved to 07:00 the next morning.
        It assumes everybody starts on time, so it is an estimate.
        """
        self._check_type(appliance_type)
        now = self._clock.now
        machines = [a for a in self._reservations.appliances_of_type(appliance_type)
                    if not a.is_under_maintenance()]
        if not machines:
            return {entry.student_id: None for entry in self._queues[appliance_type]}

        grace = self._reservations.grace_minutes
        free_at = {a.appliance_id: self._reservations.busy_until(a) for a in machines}
        waits = {}
        for entry in self._queues[appliance_type]:
            # When could each machine really start THIS student's cycle?
            options = {}
            for machine_id, moment in free_at.items():
                appliance = self._reservations.get_appliance(machine_id)
                duration = appliance.calculate_cycle_duration(entry.program, entry.heavy_load)
                options[machine_id] = (earliest_start(moment, duration + grace), duration)
            machine_id = min(options, key=lambda mid: (options[mid][0], mid))
            start, duration = options[machine_id]
            waits[entry.student_id] = max(0, int((start - now).total_seconds() // 60))
            free_at[machine_id] = start + timedelta(minutes=duration)
        return waits

    # ==================================================================
    # Joining and leaving
    # ==================================================================
    def join(self, student_id, appliance_type, program, heavy_load=False):
        self._check_type(appliance_type)
        student = self._reservations.get_student(student_id)

        position = self.position(student_id, appliance_type)
        if position is not None:
            raise error("error.already_in_queue", appliance_type=appliance_type, position=position)
        machines = [a for a in self._reservations.appliances_of_type(appliance_type)
                    if not a.is_under_maintenance()]
        if not machines:
            raise error("error.queue_closed", appliance_types=appliance_type)
        machines[0].get_base_duration(program)  # clear error if the program is invalid
        self._policy.check_can_book(student, appliance_type, self._clock.now,
                                    self._reservations.all())

        entry = QueueEntry(student_id, appliance_type, program, self._clock.now, heavy_load)
        self._queues[appliance_type].append(entry)

        position = len(self._queues[appliance_type])
        wait = self.estimated_waits(appliance_type)[student_id]
        wait_text = Message("note.wait_minutes", minutes=wait) if wait else Message("note.machine_free_now")
        self._notifications.notify(
            student_id, Message("notify.queue_joined", appliance_type=appliance_type, position=position,
                                wait=wait_text), "info")
        return entry

    def leave(self, student_id, appliance_type, booked_appliance_id=None):
        self._check_type(appliance_type)
        entry = self._find(student_id, appliance_type)
        if entry is None:
            raise error("error.not_in_queue", appliance_type=appliance_type)
        self._remove(entry, QueueOutcome.LEFT)
        if booked_appliance_id:
            message = Message("notify.queue_left_booked", appliance_type=appliance_type,
                              appliance_id=booked_appliance_id)
        else:
            message = Message("notify.queue_left", appliance_type=appliance_type)
        self._notifications.notify(student_id, message, "info")

    def _remove(self, entry, outcome, reservation_id=""):
        """Take an entry out of its queue and record what happened."""
        now = self._clock.now
        self._queues[entry.appliance_type].remove(entry)
        self._history.append({
            "student_id": entry.student_id, "appliance_type": entry.appliance_type,
            "program": entry.program, "joined_at": format_time(entry.joined_at),
            "left_at": format_time(now), "wait_minutes": str(entry.waiting_minutes(now)),
            "outcome": outcome, "reservation_id": reservation_id,
        })

    # ==================================================================
    # Automatic assignment (called every simulated minute)
    # ==================================================================
    def allocate(self):
        """Give free machines to the students at the front of each queue."""
        now = self._clock.now
        assigned = []
        for appliance_type in APPLIANCE_TYPES:
            queue = self._queues[appliance_type]
            while queue:
                entry = queue[0]
                student = self._reservations.get_student(entry.student_id)

                # Fairness is checked again: things may have changed while waiting.
                problem = self._policy.get_violation(student, appliance_type, now,
                                                     self._reservations.all())
                if problem:
                    self._remove(entry, QueueOutcome.REMOVED)
                    self._notifications.notify(
                        entry.student_id,
                        Message("notify.queue_removed", appliance_type=appliance_type, problem=problem),
                        "warning")
                    continue

                appliance = self._reservations.find_free_appliance(
                    appliance_type, entry.program, entry.heavy_load)
                if appliance is None:
                    break  # strict FCFS: nobody may overtake the student at the front

                reservation = self._reservations.create_reservation(
                    entry.student_id, appliance.appliance_id, entry.program, now,
                    entry.heavy_load, source=ReservationSource.QUEUE)
                self._remove(entry, QueueOutcome.ASSIGNED, reservation.reservation_id)
                assigned.append(reservation)
        return assigned

    # ==================================================================
    # Recovery and saving
    # ==================================================================
    def remove_invalid_entries(self, users):
        """Start-up check: drop entries of unknown users and duplicate entries."""
        log = []
        for appliance_type, queue in self._queues.items():
            seen, kept = set(), []
            for entry in queue:
                user = users.get(entry.student_id)
                if user is None or not user.can_join_queue():
                    log.append(Message("recovery.queue_unknown_user", user_id=entry.student_id,
                                       appliance_type=appliance_type))
                elif entry.student_id in seen:
                    log.append(Message("recovery.queue_duplicate", user_id=entry.student_id,
                                       appliance_type=appliance_type))
                else:
                    seen.add(entry.student_id)
                    kept.append(entry)
            self._queues[appliance_type] = kept
        return log

    def history_rows(self):
        return [dict(row) for row in self._history]

    def to_dict(self):
        return {t: [entry.to_dict() for entry in queue] for t, queue in self._queues.items()}
