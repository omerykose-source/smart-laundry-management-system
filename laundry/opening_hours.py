"""Opening hours of the laundry room: 07:00 - 24:00.

One rule, used everywhere (manual bookings, the queue, recommendations,
reports): a booking must START at or after 07:00, and the cycle PLUS the
no-show start window must END by midnight. That way even a student who
starts at the last allowed minute finishes before the room closes.

Example (Cotton, 60 min, 10-minute start window): latest start = 22:50.
"""
from datetime import datetime, time, timedelta

OPEN_HOUR = 7
CLOSE_HOUR = 24
OPEN_HOURS = range(OPEN_HOUR, CLOSE_HOUR)          # 7, 8, ..., 23
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def opening_time(day):
    return datetime.combine(day, time(OPEN_HOUR))


def closing_time(day):
    return datetime.combine(day, time()) + timedelta(hours=CLOSE_HOUR)


def fits_opening_hours(start, minutes_needed):
    """True if [start, start + minutes_needed] lies inside that day's opening hours."""
    day = start.date()
    return opening_time(day) <= start and start + timedelta(minutes=minutes_needed) <= closing_time(day)


def latest_start(day, minutes_needed):
    return closing_time(day) - timedelta(minutes=minutes_needed)


def earliest_start(moment, minutes_needed):
    """The first moment >= `moment` at which a job of `minutes_needed` fits.

    Before 07:00 -> 07:00 the same day; too late for today -> 07:00 tomorrow.
    """
    if fits_opening_hours(moment, minutes_needed):
        return moment
    if moment < opening_time(moment.date()):
        return opening_time(moment.date())
    return opening_time(moment.date() + timedelta(days=1))
