"""ReservationManager: creates, starts, completes and cancels reservations.

Responsibilities
----------------
* validate new bookings (time, machine, program, fairness rules, conflicts)
* move reservations through their life cycle using the shared clock
* keep every appliance's status in line with the reservations

Single source of truth
----------------------
Reservations are the truth. An appliance's status is DERIVED from them in
sync_appliance_statuses():
    running reservation                        -> In Use
    reservation starting within the lead time  -> Reserved
    otherwise                                  -> Available
(Under Maintenance is the one status set by hand, by the admin.)
The same function runs after every change AND when the app starts, so the
appliance statuses can never drift away from the reservations.

Conflict rule (with a late-start buffer)
----------------------------------------
A student may start up to `no_show_grace_minutes` late, and the cycle then
ends later too. So a booking that has not started yet blocks its machine for
    [start, start + duration + grace)
and a running cycle blocks exactly [start, actual end).
Two bookings on the same machine conflict when these windows overlap.
"""
from datetime import timedelta

from .appliances import ApplianceStatus
from .exceptions import LaundryError, error
from .messages import Message
from .opening_hours import CLOSE_HOUR, OPEN_HOUR, fits_opening_hours, latest_start
from .reservation import CancelReason, Reservation, ReservationSource, ReservationStatus


class ReservationManager:

    def __init__(self, clock, settings, users, appliances, reservations, policy, notifications):
        self._clock = clock
        self._settings = settings
        self._users = users
        self._appliances = appliances
        self._reservations = list(reservations)
        self._policy = policy
        self._notifications = notifications

    @property
    def grace_minutes(self):
        return self._settings["no_show_grace_minutes"]

    # ==================================================================
    # Lookups
    # ==================================================================
    def all(self):
        """All reservations, sorted by start time (the same order as after loading)."""
        return sorted(self._reservations, key=lambda r: (r.start_time, r.reservation_id))

    def get(self, reservation_id):
        for reservation in self._reservations:
            if reservation.reservation_id == reservation_id:
                return reservation
        raise error("error.reservation_not_found", reservation_id=reservation_id)

    def get_student(self, student_id):
        """Return the user, but only if their class allows reserving."""
        user = self._users.get(student_id)
        if user is None:
            raise error("error.unknown_user", user_id=student_id)
        if not user.can_reserve():
            raise error("error.not_a_student", name=user.name)
        return user

    def get_appliance(self, appliance_id):
        appliance = self._appliances.get(appliance_id)
        if appliance is None:
            raise error("error.unknown_appliance", appliance_id=appliance_id)
        return appliance

    def appliances_of_type(self, appliance_type):
        return [a for a in self._appliances.values() if a.appliance_type == appliance_type]

    def open_reservations(self, appliance_id=None, student_id=None):
        """Scheduled + running reservations, earliest first (optionally filtered)."""
        found = [r for r in self._reservations if r.is_open()
                 and (appliance_id is None or r.appliance_id == appliance_id)
                 and (student_id is None or r.student_id == student_id)]
        return sorted(found, key=lambda r: r.start_time)

    def for_student(self, student_id):
        """All reservations of one student, newest first."""
        found = [r for r in self._reservations if r.student_id == student_id]
        return sorted(found, key=lambda r: r.start_time, reverse=True)

    # ==================================================================
    # Conflicts and free machines
    # ==================================================================
    def latest_end(self, reservation):
        """Latest moment this reservation may still occupy its machine."""
        if reservation.status == ReservationStatus.ACTIVE:
            return reservation.end_time
        return reservation.end_time + timedelta(minutes=self.grace_minutes)

    def find_conflict(self, appliance_id, start_time, duration_minutes):
        """Return the open reservation that clashes with a new booking, or None."""
        new_latest_end = start_time + timedelta(minutes=duration_minutes + self.grace_minutes)
        for other in self.open_reservations(appliance_id=appliance_id):
            # Interval overlap test: s1 < e2 and s2 < e1
            if other.start_time < new_latest_end and start_time < self.latest_end(other):
                return other
        return None

    def fits_opening_hours(self, start_time, duration_minutes):
        """Cycle + start window must fit inside 07:00-24:00 (see opening_hours.py)."""
        return fits_opening_hours(start_time, duration_minutes + self.grace_minutes)

    def find_free_appliance(self, appliance_type, program, heavy_load=False):
        """First machine of this type that can start this program RIGHT NOW."""
        now = self._clock.now
        for appliance in self.appliances_of_type(appliance_type):
            if appliance.is_under_maintenance():
                continue
            duration = appliance.calculate_cycle_duration(program, heavy_load)
            if not self.fits_opening_hours(now, duration):
                continue
            if self.find_conflict(appliance.appliance_id, now, duration) is None:
                return appliance
        return None

    def find_free_slots(self, appliance_type, program, start_from, end_at,
                        heavy_load=False, step_minutes=15):
        """Every bookable (start time, machine) pair between two moments.

        Used by the booking form and by the peak-hour recommendations (Step 5).
        """
        start_from = max(start_from, self._clock.now).replace(second=0, microsecond=0)
        # round up to the next multiple of step_minutes (e.g. 18:07 -> 18:15)
        extra = (-(start_from.hour * 60 + start_from.minute)) % step_minutes
        slot = start_from + timedelta(minutes=extra)
        machines = [a for a in self.appliances_of_type(appliance_type)
                    if not a.is_under_maintenance()]
        slots = []
        while slot <= end_at:
            for appliance in machines:
                duration = appliance.calculate_cycle_duration(program, heavy_load)
                if not self.fits_opening_hours(slot, duration):
                    continue
                if self.find_conflict(appliance.appliance_id, slot, duration) is None:
                    slots.append({"start_time": slot, "appliance_id": appliance.appliance_id,
                                  "duration_minutes": duration})
            slot += timedelta(minutes=step_minutes)
        return slots

    # ==================================================================
    # Creating a reservation
    # ==================================================================
    def _next_id(self):
        numbers = [int(r.reservation_id[1:]) for r in self._reservations
                   if r.reservation_id[1:].isdigit()]
        return f"R{max(numbers, default=0) + 1:04d}"

    def create_reservation(self, student_id, appliance_id, program, start_time,
                           heavy_load=False, source=ReservationSource.MANUAL):
        """Validate everything first; only then create and store the reservation."""
        now = self._clock.now
        student = self.get_student(student_id)
        appliance = self.get_appliance(appliance_id)
        start_time = start_time.replace(second=0, microsecond=0)

        if appliance.is_under_maintenance():
            raise error("error.booking_in_maintenance", appliance=appliance.name)
        if start_time < now:
            raise error("error.start_in_past", start_dt=start_time, now_dt=now)
        horizon = self._settings["booking_horizon_days"]
        if start_time > now + timedelta(days=horizon):
            raise error("error.beyond_horizon", days=horizon)

        # Polymorphic call: washer and dryer calculate this differently.
        # It also raises a clear error if the program does not exist.
        duration = appliance.calculate_cycle_duration(program, heavy_load)

        if not self.fits_opening_hours(start_time, duration):
            needed = duration + self.grace_minutes
            latest = latest_start(start_time.date(), needed)
            raise error("error.outside_opening_hours", open_time=f"{OPEN_HOUR:02d}:00",
                        close_time=f"{CLOSE_HOUR:02d}:00", program=program, duration=duration,
                        grace=self.grace_minutes, latest_time=f"{latest:%H:%M}")

        self._policy.check_can_book(student, appliance.appliance_type, start_time,
                                    self._reservations)

        conflict = self.find_conflict(appliance_id, start_time, duration)
        if conflict is not None:
            raise error("error.booking_conflict", appliance=appliance.name, from_dt=conflict.start_time,
                        to_time=f"{self.latest_end(conflict):%H:%M}", grace=self.grace_minutes)

        reservation = Reservation(self._next_id(), student_id, appliance_id,
                                  appliance.appliance_type, program, start_time, duration,
                                  created_at=now, source=source)
        self._reservations.append(reservation)
        self.sync_appliance_statuses()

        deadline = reservation.no_show_deadline(self.grace_minutes)
        if source == ReservationSource.QUEUE:
            message = Message("notify.queue_assigned", appliance=appliance.name,
                              appliance_type=appliance.appliance_type, program=program,
                              deadline_time=f"{deadline:%H:%M}")
        else:
            message = Message("notify.reservation_confirmed", reservation_id=reservation.reservation_id,
                              appliance=appliance.name, program=program, start_dt=start_time,
                              end_time=f"{reservation.end_time:%H:%M}", deadline_time=f"{deadline:%H:%M}")
        self._notifications.notify(student_id, message, "success")
        return reservation

    # ==================================================================
    # Actions by users
    # ==================================================================
    def start_reservation(self, student_id, reservation_id):
        reservation = self.get(reservation_id)
        if reservation.student_id != student_id:
            raise error("error.start_own_only")
        appliance = self.get_appliance(reservation.appliance_id)
        if appliance.is_under_maintenance():
            raise error("error.machine_in_maintenance", appliance=appliance.name)
        reservation.start(self._clock.now, self.grace_minutes)  # checks the start window
        self.sync_appliance_statuses()
        self._notifications.notify(
            student_id, Message("notify.cycle_started", appliance=appliance.name, program=reservation.program,
                                end_time=f"{reservation.end_time:%H:%M}"), "info")
        return reservation

    def cancel_reservation(self, user_id, reservation_id):
        """Students cancel their own bookings; admins may cancel any booking."""
        user = self._users.get(user_id)
        if user is None:
            raise error("error.unknown_user", user_id=user_id)
        reservation = self.get(reservation_id)
        if reservation.student_id == user_id:
            reason = CancelReason.STUDENT
        elif user.can_cancel_any_reservation():
            reason = CancelReason.ADMIN
        else:
            raise error("error.cancel_own_only")

        reservation.cancel(self._clock.now, reason)
        self.sync_appliance_statuses()

        name = self.get_appliance(reservation.appliance_id).name
        if reason == CancelReason.STUDENT:
            if reservation.counts_toward_weekly_limit():
                note = Message("note.late_cancel_counts")
            else:
                note = Message("note.cancel_does_not_count")
            self._notifications.notify(
                user_id, Message("notify.cancelled_by_student", reservation_id=reservation_id,
                                 appliance=name, note=note), "info")
        else:
            self._notifications.notify(
                reservation.student_id,
                Message("notify.cancelled_by_admin", reservation_id=reservation_id, appliance=name,
                        admin_name=user.name), "warning")
        return reservation

    def cancel_for_maintenance(self, appliance_id):
        """Cancel all not-yet-started bookings of a machine that goes into maintenance."""
        appliance = self.get_appliance(appliance_id)
        cancelled = []
        for reservation in self.open_reservations(appliance_id=appliance_id):
            if reservation.status == ReservationStatus.SCHEDULED:
                reservation.cancel(self._clock.now, CancelReason.ADMIN)
                self._notifications.notify(
                    reservation.student_id,
                    Message("notify.cancelled_for_maintenance", reservation_id=reservation.reservation_id,
                            appliance=appliance.name), "warning")
                cancelled.append(reservation)
        self.sync_appliance_statuses()
        return cancelled

    # ==================================================================
    # Automatic processing (called once per simulated minute)
    # ==================================================================
    def complete_finished_cycles(self):
        now = self._clock.now
        finished = [r for r in self._reservations if r.is_cycle_finished(now)]
        for reservation in finished:
            reservation.complete(now)
            name = self.get_appliance(reservation.appliance_id).name
            self._notifications.notify(
                reservation.student_id,
                Message("notify.laundry_ready", appliance=name), "success")
        if finished:
            self.sync_appliance_statuses()
        return finished

    def cancel_no_shows(self):
        now = self._clock.now
        missed = [r for r in self._reservations if r.is_no_show(now, self.grace_minutes)]
        for reservation in missed:
            reservation.cancel(now, CancelReason.NO_SHOW)
            name = self.get_appliance(reservation.appliance_id).name
            deadline = reservation.no_show_deadline(self.grace_minutes)
            self._notifications.notify(
                reservation.student_id,
                Message("notify.no_show_student", reservation_id=reservation.reservation_id,
                        appliance=name, deadline_time=f"{deadline:%H:%M}"), "warning")
            student_name = self._users[reservation.student_id].name
            self._notifications.notify_admins(
                Message("notify.no_show_admin", name=student_name, appliance=name,
                        reservation_id=reservation.reservation_id), "info")
        if missed:
            self.sync_appliance_statuses()
        return missed

    # ==================================================================
    # Appliance status (derived from the reservations)
    # ==================================================================
    def current_holder(self, appliance):
        """(status, reservation) the appliance SHOULD have right now."""
        now = self._clock.now
        lead = timedelta(minutes=self._settings["reserved_lead_minutes"])
        open_list = self.open_reservations(appliance_id=appliance.appliance_id)

        running = [r for r in open_list if r.status == ReservationStatus.ACTIVE]
        if len(running) > 1:
            ids = ", ".join(r.reservation_id for r in running)
            raise error("error.two_running_cycles", appliance=appliance.name, ids=ids)
        if running:
            return ApplianceStatus.IN_USE, running[0]

        starting_soon = [r for r in open_list if r.start_time - lead <= now]
        if starting_soon:
            return ApplianceStatus.RESERVED, starting_soon[0]
        return ApplianceStatus.AVAILABLE, None

    def sync_appliance_statuses(self):
        """Bring every appliance into the status its reservations require.

        Only the appliance's own transition methods are used, so the
        encapsulation rules from Step 3 still protect every change.
        """
        changed = []
        for appliance in self._appliances.values():
            if appliance.is_under_maintenance():
                continue
            status, reservation = self.current_holder(appliance)
            reservation_id = reservation.reservation_id if reservation else None
            if appliance.status == status and appliance.current_reservation_id == reservation_id:
                continue
            # 1) leave the current state ...
            if appliance.is_in_use():
                appliance.finish_cycle()
            elif appliance.status == ApplianceStatus.RESERVED:
                appliance.release()
            # 2) ... and enter the new one
            if status == ApplianceStatus.RESERVED:
                appliance.mark_reserved(reservation_id)
            elif status == ApplianceStatus.IN_USE:
                appliance.start_cycle(reservation_id)
            changed.append(appliance)
        return changed

    def busy_until(self, appliance):
        """When this machine is expected to be free (assuming on-time starts)."""
        now = self._clock.now
        _, reservation = self.current_holder(appliance)
        if reservation is None:
            return now
        return max(now, reservation.end_time)
