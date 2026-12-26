"""FairAccessPolicy: the fairness rules of the laundry room.

Rules (all configurable in settings.json)
-----------------------------------------
1. Only students may book machines or join queues.
2. Weekly limit, separately for washers and dryers (default 3 each).
   A "use" is counted by Reservation.counts_toward_weekly_limit():
   scheduled, running, completed, no-shows and late cancellations count;
   early cancellations and admin cancellations do not.
3. A student may hold at most `max_upcoming_per_type` open bookings
   (scheduled or running) per appliance type (default 1).

Why both rules 2 AND 3?  Rule 3 stops one student from blocking many future
time slots; rule 2 stops one student from using the machines all week.
Because open bookings count toward the limit immediately, a student can
never "stack" reservations to get past it.

The same policy object is used for normal bookings AND for the waiting queue,
so the queue cannot be used to get around the limits.
"""
from datetime import timedelta

from .exceptions import LaundryError
from .messages import Message

APPLIANCE_TYPES = ("washer", "dryer")


class FairAccessPolicy:

    def __init__(self, clock, settings):
        self._clock = clock
        # The settings dict is SHARED with the rest of the system, so a limit
        # changed by the admin is seen here immediately.
        self._settings = settings

    def weekly_limit(self, appliance_type):
        return self._settings["weekly_limits"][appliance_type]

    @property
    def max_upcoming_per_type(self):
        return self._settings["max_upcoming_per_type"]

    def week_bounds(self, moment=None):
        """(Monday 00:00, next Monday 00:00) of the week containing `moment`."""
        week_start = self._clock.week_start(moment)
        return week_start, week_start + timedelta(days=7)

    def count_weekly_uses(self, student_id, appliance_type, reservations, moment=None):
        """How many uses of this appliance type the student has in that week."""
        week_start, week_end = self.week_bounds(moment)
        return sum(1 for r in reservations
                   if r.student_id == student_id
                   and r.appliance_type == appliance_type
                   and week_start <= r.start_time < week_end
                   and r.counts_toward_weekly_limit())

    def open_bookings(self, student_id, appliance_type, reservations):
        return [r for r in reservations
                if r.student_id == student_id and r.appliance_type == appliance_type
                and r.is_open()]

    def get_violation(self, user, appliance_type, start_time, reservations):
        """Return a message explaining which rule is broken, or None if all is fine.

        `start_time` decides which week is checked, so a booking for next
        Monday is counted in next week's limit.
        """
        if not user.can_reserve():
            return Message("error.not_a_student", name=user.name)
        if appliance_type not in APPLIANCE_TYPES:
            return Message("error.unknown_appliance_type", value=appliance_type)

        limit = self.weekly_limit(appliance_type)
        used = self.count_weekly_uses(user.user_id, appliance_type, reservations, start_time)
        if used >= limit:
            week_start, _ = self.week_bounds(start_time)
            return Message("error.weekly_limit", name=user.name, used=used, limit=limit,
                           appliance_type=appliance_type, week_date=week_start)

        open_list = self.open_bookings(user.user_id, appliance_type, reservations)
        if len(open_list) >= self.max_upcoming_per_type:
            ids = ", ".join(r.reservation_id for r in open_list)
            return Message("error.open_booking_exists", name=user.name,
                           appliance_type=appliance_type, ids=ids)
        return None

    def check_can_book(self, user, appliance_type, start_time, reservations):
        """Like get_violation(), but raises a LaundryError instead of returning text."""
        violation = self.get_violation(user, appliance_type, start_time, reservations)
        if violation:
            raise LaundryError(violation)

    def usage_summary(self, student_id, reservations, moment=None):
        """{'washer': {'used': 1, 'limit': 3, 'remaining': 2}, 'dryer': {...}}"""
        summary = {}
        for appliance_type in APPLIANCE_TYPES:
            used = self.count_weekly_uses(student_id, appliance_type, reservations, moment)
            limit = self.weekly_limit(appliance_type)
            summary[appliance_type] = {"used": used, "limit": limit,
                                       "remaining": max(0, limit - used)}
        return summary
