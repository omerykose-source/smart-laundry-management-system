"""LaundrySystem: the single entry point (facade) of the application.

The Streamlit GUI (Step 6) will only talk to this class. It creates all the
other objects, gives them the SAME clock, settings and data, and coordinates
them:

    LaundrySystem
      ├── SimulationClock      (one shared clock)
      ├── FairAccessPolicy     (weekly limits, open-booking limit)
      ├── ReservationManager   (bookings, conflicts, no-shows, appliance status)
      ├── QueueManager         (FCFS washer and dryer queues)
      ├── NotificationCenter   (messages for users)
      └── DataStorage          (files)

Every public action follows the same three steps
------------------------------------------------
    1. the right manager performs the action (it validates BEFORE changing anything)
    2. the current minute is processed (no-shows, finished cycles, queue)
    3. everything is saved to disk
so memory and files are always in the same state.

The simulation loop
-------------------
advance_time(30) moves the clock ONE MINUTE AT A TIME and processes every
minute in a fixed order:
    1. finish cycles whose end time has come
    2. cancel no-shows whose grace period has expired
    3. give free machines to the queues (FCFS)
(appliance statuses are re-derived after each change).
Therefore a 30-minute jump gives exactly the same result as thirty
1-minute jumps: no event inside the interval can be skipped.
"""
import copy

from .clock import format_time, parse_time
from .demo_scenario import DemoScenario
from .exceptions import LaundryError, error
from .messages import Message, message_from_json, message_to_json
from .fairness import APPLIANCE_TYPES, FairAccessPolicy
from .notifications import NotificationCenter
from .predictor import PeakHourPredictor
from .queue_manager import QueueManager
from .recommender import SlotRecommender
from .reports import ReportGenerator
from .reservation_manager import ReservationManager
from .storage import DataStorage
from .usage_history import UsageHistory

MAX_ADVANCE_MINUTES = 24 * 60  # one call may skip at most one simulated day
MAX_LOG_ENTRIES = 30           # simulation event log: keep the latest 30 entries


class LaundrySystem:

    def __init__(self, data_dir, seed_dir=None):
        self._storage = DataStorage(data_dir, seed_dir)
        self._load()

    # ==================================================================
    # Loading, recovery and saving
    # ==================================================================
    def _load(self):
        """Build all objects from the files (also used after a reset)."""
        storage = self._storage
        self._settings = storage.load_settings()
        self._clock = storage.load_clock(self._settings)
        self._users = storage.load_users()
        self._appliances = storage.load_appliances()
        self._notifications = NotificationCenter(self._clock, self._users,
                                                 storage.load_notifications())
        self._policy = FairAccessPolicy(self._clock, self._settings)
        self._reservations = ReservationManager(
            self._clock, self._settings, self._users, self._appliances,
            storage.load_reservations(), self._policy, self._notifications)
        self._queue = QueueManager(
            self._clock, self._policy, self._reservations, self._notifications,
            storage.load_queue(), storage.load_queue_history())
        self._simulation_log = storage.load_simulation_log()
        # The AI part is created only when it is first needed ("lazy"), because
        # training takes about a second and many actions never need it.
        self._usage_history = None
        self._predictor = None
        self.prediction_error = None
        self.recovery_log = self._recover()

    def _recover(self):
        """Check that the saved files agree with each other and repair them if not.

        Each file is saved safely on its own, but a crash BETWEEN two files
        could leave them out of step (e.g. reservations saved, appliances not).
        Because appliance statuses are derived from the reservations, most
        problems repair themselves here. Returns a list of what was fixed.
        """
        log = []
        # Remember the statuses exactly as loaded, to report what was corrected.
        before = {a.appliance_id: (a.status, a.current_reservation_id)
                  for a in self._appliances.values()}
        for r in self._reservations.all():
            if r.student_id not in self._users or r.appliance_id not in self._appliances:
                raise error("error.data_inconsistent", reservation_id=r.reservation_id)

        log += self._queue.remove_invalid_entries(self._users)

        for appliance in self._appliances.values():
            if appliance.is_under_maintenance():
                for r in self._reservations.cancel_for_maintenance(appliance.appliance_id):
                    log.append(Message("recovery.cancelled_maintenance", reservation_id=r.reservation_id,
                                       appliance=appliance.name))

        self._process_current_minute()
        for appliance in self._appliances.values():
            old_status, _ = before[appliance.appliance_id]
            if before[appliance.appliance_id] != (appliance.status,
                                                  appliance.current_reservation_id):
                log.append(Message("recovery.status_corrected", appliance=appliance.name,
                                   old_status=old_status, new_status=appliance.status))
        if log:
            self.save_all()
        return log

    def save_all(self):
        """Write every part of the state to its file.

        The reservations (the source of truth) are written first and the
        clock last.
        """
        storage = self._storage
        storage.save_reservations(self._reservations.all())
        storage.save_queue(self._queue.to_dict())
        storage.save_queue_history(self._queue.history_rows(), QueueManager.HISTORY_COLUMNS)
        storage.save_appliances(self._appliances)
        storage.save_notifications(self._notifications.to_list())
        storage.save_simulation_log(self._simulation_log)
        storage.save_settings(self._settings)
        storage.save_clock(self._clock)

    def _process_current_minute(self):
        """Handle everything that is due at the current simulated minute."""
        self._reservations.complete_finished_cycles()
        self._reservations.cancel_no_shows()
        self._reservations.sync_appliance_statuses()
        if self._queue.allocate():
            self._reservations.sync_appliance_statuses()

    def _commit(self):
        """After every successful action: process the current minute, then save."""
        self._process_current_minute()
        self.save_all()

    # ==================================================================
    # Read access for the GUI
    # ==================================================================
    @property
    def clock(self):
        return self._clock

    @property
    def now(self):
        return self._clock.now

    @property
    def settings(self):
        """A COPY: settings may only be changed through the admin methods."""
        return copy.deepcopy(self._settings)

    @property
    def policy(self):
        return self._policy

    @property
    def reservations(self):
        return self._reservations

    @property
    def queue(self):
        return self._queue

    @property
    def notifications(self):
        return self._notifications

    def get_user(self, user_id):
        user = self._users.get(user_id)
        if user is None:
            raise error("error.unknown_user", user_id=user_id)
        return user

    def students(self):
        return [u for u in self._users.values() if u.can_reserve()]

    def admins(self):
        return [u for u in self._users.values() if u.can_manage_appliances()]

    def get_appliance(self, appliance_id):
        return self._reservations.get_appliance(appliance_id)

    def appliances(self, appliance_type=None):
        return [a for a in self._appliances.values()
                if appliance_type is None or a.appliance_type == appliance_type]

    def usage_summary(self, student_id):
        """This week's used / remaining uses per appliance type."""
        return self._policy.usage_summary(student_id, self._reservations.all())

    def queue_status(self, appliance_type):
        """Rows for the queue table: position, student, program, waited, estimated wait."""
        waits = self._queue.estimated_waits(appliance_type)
        rows = []
        for position, entry in enumerate(self._queue.entries(appliance_type), start=1):
            rows.append({"position": position, "student_id": entry.student_id,
                         "student_name": self._users[entry.student_id].name,
                         "program": entry.program, "joined_at": entry.joined_at,
                         "waited_minutes": entry.waiting_minutes(self.now),
                         "estimated_wait_minutes": waits[entry.student_id]})
        return rows

    # ==================================================================
    # AI prediction, recommendations and reports (Step 5)
    # ==================================================================
    @property
    def usage_history(self):
        """The historical (synthetic) dataset - separate from the simulation records."""
        if self._usage_history is None:
            path = self._storage.file_path(DataStorage.USAGE_HISTORY_FILE)
            self._usage_history = UsageHistory.load(path)
        return self._usage_history

    @property
    def predictor(self):
        """The trained PeakHourPredictor (trained on first use).

        If there is no usable history, the predictor stays "not ready",
        prediction_error explains why, and the rest of the app keeps working.
        """
        if self._predictor is None:
            predictor = PeakHourPredictor(self.usage_history)
            try:
                predictor.train()
                self.prediction_error = None
            except LaundryError as problem:
                self.prediction_error = problem.message
            self._predictor = predictor
        return self._predictor

    @property
    def reports(self):
        return ReportGenerator(self._clock, self._users, self._reservations, self._queue,
                               self._policy, self.usage_history, self.predictor)

    def recommend_slots(self, student_id, appliance_type, program, heavy_load=False,
                        hours_ahead=24, top_n=5):
        """Least crowded slots this student could book right now (books nothing)."""
        recommender = SlotRecommender(self._clock, self._settings, self._reservations,
                                      self._policy, self.predictor)
        return recommender.recommend(student_id, appliance_type, program, heavy_load,
                                     hours_ahead, top_n)

    # ==================================================================
    # Student actions
    # ==================================================================
    def make_reservation(self, student_id, appliance_id, program, start_time, heavy_load=False):
        reservation = self._reservations.create_reservation(
            student_id, appliance_id, program, start_time, heavy_load)
        # A student who books a machine no longer needs to wait in that queue.
        if self._queue.is_waiting(student_id, reservation.appliance_type):
            self._queue.leave(student_id, reservation.appliance_type,
                              booked_appliance_id=reservation.appliance_id)
        self._commit()
        return reservation

    def start_reservation(self, student_id, reservation_id):
        reservation = self._reservations.start_reservation(student_id, reservation_id)
        self._commit()
        return reservation

    def cancel_reservation(self, user_id, reservation_id):
        reservation = self._reservations.cancel_reservation(user_id, reservation_id)
        self._commit()  # the freed machine may go to the queue right away
        return reservation

    def join_queue(self, student_id, appliance_type, program, heavy_load=False):
        entry = self._queue.join(student_id, appliance_type, program, heavy_load)
        self._commit()  # if a machine is free, it is assigned immediately
        return entry

    def leave_queue(self, student_id, appliance_type):
        self._queue.leave(student_id, appliance_type)
        self._commit()

    def mark_notifications_read(self, user_id):
        self._notifications.mark_all_read(user_id)
        self.save_all()

    # ==================================================================
    # Admin actions
    # ==================================================================
    def _require_admin(self, user_id):
        user = self.get_user(user_id)
        if not user.can_manage_appliances():
            raise error("error.admins_only")
        return user

    def set_maintenance(self, admin_id, appliance_id, under_maintenance):
        admin = self._require_admin(admin_id)
        appliance = self.get_appliance(appliance_id)
        if under_maintenance:
            # Check everything BEFORE changing anything.
            if appliance.is_in_use():
                raise error("error.running_cannot_maintain", appliance=appliance.name)
            if appliance.is_under_maintenance():
                raise error("error.already_in_maintenance", appliance=appliance.name)
            cancelled = self._reservations.cancel_for_maintenance(appliance_id)
            appliance.set_maintenance(True)
            self._notifications.notify_admins(
                Message("notify.maintenance_on", admin_name=admin.name, appliance=appliance.name,
                        count=len(cancelled)), "info")
        else:
            appliance.set_maintenance(False)  # raises if it was not under maintenance
            self._notifications.notify_admins(
                Message("notify.maintenance_off", appliance=appliance.name), "info")
        self._commit()

    def set_weekly_limit(self, admin_id, appliance_type, limit):
        user = self.get_user(admin_id)
        if not user.can_change_settings():
            raise error("error.admins_only_settings")
        if appliance_type not in APPLIANCE_TYPES:
            raise error("error.unknown_appliance_type", value=appliance_type)
        new_settings = copy.deepcopy(self._settings)
        new_settings["weekly_limits"][appliance_type] = limit
        DataStorage.validate_settings(new_settings)          # raises if invalid
        self._settings["weekly_limits"][appliance_type] = limit  # change the SHARED dict
        self._commit()

    # ==================================================================
    # Simulation controls
    # ==================================================================
    def advance_time(self, minutes):
        """Move the simulated clock forward, processing every minute on the way.

        Returns the notifications created during the jump (oldest first).
        """
        if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes <= 0:
            raise error("error.advance_invalid")
        if minutes > MAX_ADVANCE_MINUTES:
            raise error("error.advance_too_large")
        last_number = self._notifications.last_number
        before = self._clock.now
        for _ in range(minutes):
            self._clock.advance(1)
            self._process_current_minute()
        new_notifications = self._notifications.created_after(last_number)
        self._add_log_entry(
            Message("log.clock_advanced", minutes=minutes), before,
            [(n.created_at, n.user_id, n.level, n.message) for n in new_notifications])
        self.save_all()
        return new_notifications

    def reset_simulation(self):
        """Restore the original demo data and start again from the beginning."""
        self._storage.reset_to_seed()
        self._load()

    def load_demo_scenario(self):
        """Reset, then build the presentation scenario with normal actions."""
        steps = DemoScenario().apply(self)
        self._add_log_entry(Message("log.scenario_loaded", title=Message("scenario.title")), self.now,
                            [(self.now, None, "info", step) for step in steps])
        self.save_all()
        return steps

    # ==================================================================
    # Simulation event log (shared by all browser tabs, saved to a file)
    # ==================================================================
    def _add_log_entry(self, title, started_at, events):
        self._simulation_log.insert(0, {
            "title": message_to_json(title), "from": format_time(started_at), "to": format_time(self.now),
            "events": [{"time": format_time(time), "user_id": user_id, "level": level,
                        "message": message_to_json(message)}
                       for time, user_id, level, message in events],
        })
        del self._simulation_log[MAX_LOG_ENTRIES:]

    @property
    def simulation_log(self):
        """Newest first. Times as datetimes, recipients as names."""
        entries = []
        for entry in self._simulation_log:
            entries.append({
                "title": message_from_json(entry["title"]),
                "from": parse_time(entry["from"]), "to": parse_time(entry["to"]),
                "events": [{"time": parse_time(e["time"]), "level": e["level"],
                            "message": message_from_json(e["message"]),
                            "to": self._users[e["user_id"]].name if e["user_id"] in self._users else "System"}
                           for e in entry["events"]],
            })
        return entries
