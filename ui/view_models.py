"""View models: turn backend objects into simple data for the screens.

This module does NOT draw anything with Streamlit, so it can be unit-tested
directly. It never changes anything - it only READS from LaundrySystem.
Every change goes through a LaundrySystem method (see ui/state.py: run_action).
All visible text goes through the translation functions of ui/i18n.py.
"""
from datetime import timedelta

from laundry import ApplianceStatus, ReservationStatus
from laundry.opening_hours import CLOSE_HOUR, OPEN_HOUR, closing_time, opening_time
from laundry.reports import SOURCE_HISTORY, SOURCE_PREDICTION, SOURCE_SIMULATION
from ui.i18n import (fmt_day_date, format_minutes, machine_name, program_label, status_label, t,
                     tm, type_label)

# ----------------------------------------------------------------------
# Colours (one place, used by cards, badges and charts). Keys are the
# INTERNAL (English) values; labels are translated when shown.
# ----------------------------------------------------------------------
STATUS_STYLES = {
    ApplianceStatus.AVAILABLE:   {"color": "#15803d", "background": "#dcfce7"},
    ApplianceStatus.RESERVED:    {"color": "#1d4ed8", "background": "#dbeafe"},
    ApplianceStatus.IN_USE:      {"color": "#c2410c", "background": "#ffedd5"},
    ApplianceStatus.MAINTENANCE: {"color": "#b91c1c", "background": "#fee2e2"},
}
LEVEL_STYLES = {
    "Quiet":    {"color": "#15803d", "background": "#dcfce7"},
    "Moderate": {"color": "#a16207", "background": "#fef9c3"},
    "Busy":     {"color": "#b91c1c", "background": "#fee2e2"},
    "Unknown":  {"color": "#475569", "background": "#e2e8f0"},
}
SOURCE_STYLES = {
    SOURCE_HISTORY:    {"color": "#6b21a8", "background": "#f3e8ff", "icon": "🗂️"},
    SOURCE_SIMULATION: {"color": "#0f766e", "background": "#ccfbf1", "icon": "⏱️"},
    SOURCE_PREDICTION: {"color": "#3730a3", "background": "#e0e7ff", "icon": "🤖"},
}
NOTIFICATION_ICONS = {"info": "ℹ️", "success": "✅", "warning": "⚠️", "error": "❌"}

__all__ = ["format_minutes"]   # re-exported for older imports


def format_day(moment, now):
    if moment.date() == now.date():
        return t("day.today")
    if moment.date() == (now + timedelta(days=1)).date():
        return t("day.tomorrow")
    return fmt_day_date(moment)


def appliance_description(appliance):
    """Localized version of appliance.get_description() (washer: rpm, dryer: drying mode)."""
    kg = f"{appliance.capacity_kg:g}"
    if appliance.appliance_type == "washer":
        return t("card.desc_washer", kg=kg, rpm=appliance.spin_speed_rpm)
    mode = t("card.sensor_dry") if appliance.sensor_dry else t("card.timer_dry")
    return t("card.desc_dryer", kg=kg, mode=mode)


# ----------------------------------------------------------------------
# Appliance cards
# ----------------------------------------------------------------------
def appliance_card(system, appliance, viewer):
    """Everything an appliance card shows.

    Students see only their OWN name on the board; the admin sees all names.
    """
    now = system.now
    style = STATUS_STYLES[appliance.status]
    show_names = viewer.can_manage_appliances()
    detail = t("card.free_now")
    is_mine = False

    if appliance.current_reservation_id:
        r = system.reservations.get(appliance.current_reservation_id)
        is_mine = r.student_id == viewer.user_id
        who = t("card.you") if is_mine else (system.get_user(r.student_id).name if show_names
                                             else t("card.another_student"))
        if appliance.is_in_use():
            left = max(0, system.clock.minutes_until(r.end_time))
            detail = t("card.in_use_detail", who=who, program=program_label(r.program),
                       end=f"{r.end_time:%H:%M}", left=format_minutes(left))
        else:
            deadline = r.no_show_deadline(system.reservations.grace_minutes)
            detail = t("card.reserved_detail", who=who, start=f"{r.start_time:%H:%M}",
                       deadline=f"{deadline:%H:%M}")
    elif appliance.is_under_maintenance():
        detail = t("card.out_of_service")

    upcoming = [r for r in system.reservations.open_reservations(appliance_id=appliance.appliance_id)
                if r.reservation_id != appliance.current_reservation_id]
    if upcoming:
        next_booking = t("card.next_booking", when=f"{format_day(upcoming[0].start_time, now)} "
                                                   f"{upcoming[0].start_time:%H:%M}")
    else:
        next_booking = t("card.no_further_bookings")
    return {
        "appliance_id": appliance.appliance_id, "name": machine_name(appliance.name),
        "type_label": type_label(appliance.appliance_type),
        "description": appliance_description(appliance),
        "status": status_label(appliance.status), "color": style["color"], "background": style["background"],
        "detail": detail, "next_booking": next_booking, "is_mine": is_mine,
    }


def status_counts(system):
    counts = {status: 0 for status in STATUS_STYLES}
    for appliance in system.appliances():
        counts[appliance.status] += 1
    return counts


def free_machine_count(system, appliance_type):
    machines = system.appliances(appliance_type)
    return sum(a.is_available() for a in machines), len(machines)


# ----------------------------------------------------------------------
# Programs and booking options
# ----------------------------------------------------------------------
def program_options(system, appliance_type, heavy_load=False):
    """[(program, 'Cotton · 60 min')] - shows a range if machines differ (dryers)."""
    machines = [a for a in system.appliances(appliance_type) if not a.is_under_maintenance()] \
        or system.appliances(appliance_type)
    options = []
    for program in machines[0].get_programs():
        durations = sorted({a.calculate_cycle_duration(program, heavy_load) for a in machines})
        text = (t("unit.minutes", n=durations[0]) if len(durations) == 1
                else t("unit.minutes_range", low=durations[0], high=durations[-1]))
        options.append((program, f"{program_label(program)} · {text}"))
    return options


def booking_days(system):
    """Days a student may book: today until the booking horizon."""
    now = system.now
    horizon = system.settings["booking_horizon_days"]
    return [(now + timedelta(days=i)).date() for i in range(horizon + 1)]


def start_time_options(system, appliance_type, program, heavy_load, day):
    """Bookable start times on one day, each with the machines free at that time.

    Uses ReservationManager.find_free_slots(), so overlaps, the start buffer,
    maintenance and opening hours are all respected by the backend.
    """
    start_from = max(opening_time(day), system.now)
    end_at = closing_time(day) - timedelta(minutes=1)
    if start_from > end_at:
        return []
    slots = system.reservations.find_free_slots(appliance_type, program, start_from, end_at,
                                                heavy_load=heavy_load, step_minutes=15)
    by_start = {}
    for slot in slots:
        machine = system.get_appliance(slot["appliance_id"])
        by_start.setdefault(slot["start_time"], []).append({
            "appliance_id": machine.appliance_id, "name": machine_name(machine.name),
            "duration_minutes": slot["duration_minutes"],
            "end_time": slot["start_time"] + timedelta(minutes=slot["duration_minutes"]),
        })
    return [{"start_time": start, "machines": machines} for start, machines in sorted(by_start.items())]


def opening_hours_text(system):
    grace = system.settings["no_show_grace_minutes"]
    return t("res.opening_hours", open=f"{OPEN_HOUR:02d}:00", close=f"{CLOSE_HOUR:02d}:00", grace=grace)


# ----------------------------------------------------------------------
# Reservations
# ----------------------------------------------------------------------
def reservation_actions(system, reservation):
    """Which buttons make sense for this reservation right now (UI hints only;
    the backend validates again when a button is pressed)."""
    now = system.now
    grace = system.reservations.grace_minutes
    scheduled = reservation.status == ReservationStatus.SCHEDULED
    deadline = reservation.no_show_deadline(grace)
    can_start = scheduled and reservation.is_within_start_window(now, grace)
    if reservation.status == ReservationStatus.ACTIVE:
        left = max(0, system.clock.minutes_until(reservation.end_time))
        hint = t("res.hint_running", end=f"{reservation.end_time:%H:%M}", left=format_minutes(left))
    elif can_start:
        hint = t("res.hint_start_now", deadline=f"{deadline:%H:%M}")
    elif scheduled:
        hint = t("res.hint_window", start=f"{reservation.start_time:%H:%M}", deadline=f"{deadline:%H:%M}")
    else:
        hint = status_label(reservation.status)
    progress = None
    if reservation.status == ReservationStatus.ACTIVE:
        done = reservation.duration_minutes - max(0, system.clock.minutes_until(reservation.end_time))
        progress = min(1.0, max(0.0, done / reservation.duration_minutes))
    return {"can_start": can_start, "can_cancel": scheduled, "hint": hint, "progress": progress}


def reservation_status_text(reservation):
    if reservation.status == ReservationStatus.CANCELLED:
        return t("res.cancelled_with_reason", reason=t(f"reason.{reservation.cancel_reason}"))
    return status_label(reservation.status)


def reservation_rows(system, reservations, include_student=False):
    rows = []
    for r in reservations:
        row = {t("col.id"): r.reservation_id}
        if include_student:
            row[t("col.student")] = system.get_user(r.student_id).name
        row.update({
            t("col.machine"): machine_name(system.get_appliance(r.appliance_id).name),
            t("col.program"): program_label(r.program),
            t("col.start"): f"{format_day(r.start_time, system.now)} {r.start_time:%H:%M}",
            t("col.end"): f"{r.end_time:%H:%M}",
            t("col.status"): reservation_status_text(r),
            t("col.source"): t("res.source_queue") if r.source == "queue" else t("res.source_booking"),
            t("col.counts"): t("common.yes") if r.counts_toward_weekly_limit() else t("common.no"),
        })
        rows.append(row)
    return rows


def my_open_reservations(system, student_id):
    return system.reservations.open_reservations(student_id=student_id)


def my_past_reservations(system, student_id):
    return [r for r in system.reservations.for_student(student_id) if not r.is_open()]


# ----------------------------------------------------------------------
# Queue and notifications
# ----------------------------------------------------------------------
def my_queue_status(system, student_id, appliance_type):
    """None if not waiting, else {'position': 2, 'estimated_wait_minutes': 30, ...}."""
    for row in system.queue_status(appliance_type):
        if row["student_id"] == student_id:
            return row
    return None


def notification_rows(system, user_id, limit=None):
    items = system.notifications.for_user(user_id)
    if limit:
        items = items[:limit]
    return [{"time": n.created_at, "icon": NOTIFICATION_ICONS[n.level], "level": n.level,
             "message": tm(n.message), "read": n.read} for n in items]


def event_log_entry(system, time_before, minutes, notifications):
    """One entry of the simulation event log (what happened during a time jump)."""
    events = []
    for n in notifications:
        events.append({"time": n.created_at, "to": system.get_user(n.user_id).name,
                       "level": n.level, "message": tm(n.message)})
    return {"from": time_before, "to": system.now, "minutes": minutes, "events": events}
