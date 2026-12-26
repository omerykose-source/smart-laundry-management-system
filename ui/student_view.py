"""Student pages. Every button calls a LaundrySystem method through
state.run_action(); no business rule is re-implemented here.
All visible text comes from t() / tm() (ui/i18n.py)."""
from datetime import datetime

import pandas as pd
import streamlit as st

from laundry import LaundryError
from laundry.reports import SOURCE_PREDICTION
from ui import charts, components, state
from ui.i18n import (error_text, fmt_day_date, fmt_dt, fmt_long_date, format_minutes, machine_name,
                     model_label, program_label, status_label, t, tm, type_label)
from ui.view_models import (booking_days, format_day, free_machine_count, my_past_reservations,
                            my_queue_status, opening_hours_text, program_options, reservation_rows,
                            start_time_options)

TYPE_OPTIONS = ["washer", "dryer"]


def _type_noun(appliance_type):
    return t(f"type_noun.{appliance_type}")


def _program_select(system, appliance_type, key, heavy_load=False):
    options = program_options(system, appliance_type, heavy_load)
    labels = dict(options)
    return state.kept(st.selectbox, t("form.program"), key, [p for p, _ in options], format_func=labels.get)


def _confirmed(reservation):
    return t("res.confirmed_ok", id=reservation.reservation_id,
             machine=machine_name(reservation_machine_name(reservation)),
             program=program_label(reservation.program), start=fmt_dt(reservation.start_time),
             end=f"{reservation.end_time:%H:%M}")


def reservation_machine_name(reservation):
    return state.get_system().get_appliance(reservation.appliance_id).name


# ======================================================================
# Dashboard
# ======================================================================
def dashboard_page(system, student):
    now = system.now
    components.page_header(t("dash.welcome", name=student.name.split()[0]),
                           t("dash.subtitle", room=student.room_number, date=fmt_long_date(now),
                             time=f"{now:%H:%M}"))
    usage = system.usage_summary(student.user_id)
    free_w, total_w = free_machine_count(system, "washer")
    free_d, total_d = free_machine_count(system, "dryer")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(t("dash.free_washers"), f"{free_w} / {total_w}")
    c2.metric(t("dash.free_dryers"), f"{free_d} / {total_d}")
    c3.metric(t("dash.washer_uses_left"), f"{usage['washer']['remaining']} / {usage['washer']['limit']}")
    c4.metric(t("dash.dryer_uses_left"), f"{usage['dryer']['remaining']} / {usage['dryer']['limit']}")

    st.subheader(t("dash.laundry_room"))
    components.status_legend()
    st.write("")
    components.machine_grid(system, student, "washer", columns=4)
    components.machine_grid(system, student, "dryer", columns=4)

    left, right = st.columns([3, 2])
    with left:
        st.subheader(t("dash.my_reservations"))
        components.my_reservation_list(system, student, key_prefix="dash")
    with right:
        st.subheader(t("dash.my_queues"))
        for appliance_type in TYPE_OPTIONS:
            status = my_queue_status(system, student.user_id, appliance_type)
            if status:
                st.info(t("dash.queue_status", type=type_label(appliance_type), position=status["position"],
                          wait=format_minutes(status["estimated_wait_minutes"])))
            else:
                st.caption(t("dash.not_waiting", type=_type_noun(appliance_type)))
        st.subheader(t("dash.latest_notifications"))
        components.notification_list(system, student.user_id, limit=4)


# ======================================================================
# Reservations
# ======================================================================
def reservations_page(system, student):
    components.page_header(t("res.title"), t("res.subtitle"))
    st.caption("🕖 " + opening_hours_text(system) + " " + t("res.limit_note"))

    st.subheader(t("res.new"))
    with st.container(border=True):
        _booking_form(system, student)
    with st.expander(t("res.manual_title")):
        _manual_booking(system, student)

    st.subheader(t("res.open_title"))
    components.my_reservation_list(system, student, key_prefix="res")

    st.subheader(t("res.history"))
    past = my_past_reservations(system, student.user_id)
    if past:
        st.dataframe(pd.DataFrame(reservation_rows(system, past)), hide_index=True, width="stretch")
    else:
        st.caption(t("res.no_history"))


def _booking_form(system, student):
    col_type, col_program, col_heavy = st.columns([1.2, 2, 1])
    with col_type:
        appliance_type = state.kept(st.radio, t("form.appliance_type"), "book_type", TYPE_OPTIONS,
                                    format_func=type_label, horizontal=True)
    with col_heavy:
        st.write("")
        heavy = state.kept(st.checkbox, t("form.heavy_load"), "book_heavy", help=t("form.heavy_help"))
    with col_program:
        program = _program_select(system, appliance_type, f"book_program_{appliance_type}", heavy)

    days = booking_days(system)
    col_day, col_time, col_machine = st.columns(3)
    with col_day:
        day = state.kept(st.selectbox, t("form.date"), "book_day", days,
                         format_func=lambda d: _day_label(system, d))
    options = start_time_options(system, appliance_type, program, heavy, day)
    if not options:
        st.warning(t("res.no_free_time"))
        return
    by_start = {o["start_time"]: o["machines"] for o in options}
    with col_time:
        start = st.selectbox(t("form.start_time"), list(by_start),
                             key=f"book_start_{appliance_type}_{program}_{heavy}_{day}",
                             format_func=lambda s: t("res.start_option", time=f"{s:%H:%M}",
                                                     count=len(by_start[s])))
    machines = {m["appliance_id"]: m for m in by_start[start]}
    with col_machine:
        appliance_id = st.selectbox(t("form.machine"), list(machines), key=f"book_machine_{start:%Y%m%d%H%M}",
                                    format_func=lambda a: t("res.machine_option", name=machines[a]["name"],
                                                            duration=machines[a]["duration_minutes"],
                                                            end=f"{machines[a]['end_time']:%H:%M}"))
    chosen = machines[appliance_id]
    grace = system.settings["no_show_grace_minutes"]
    usage = system.usage_summary(student.user_id)[appliance_type]
    st.caption(t("res.form_note", start=f"{start:%H:%M}",
                 deadline=f"{(start + pd.Timedelta(minutes=grace)):%H:%M}",
                 use=usage["used"] + 1, limit=usage["limit"], type=_type_noun(appliance_type)))
    if st.button(t("res.confirm_button", machine=chosen["name"], start=fmt_dt(start)), key="book_confirm",
                 type="primary"):
        state.run_action(
            lambda: system.make_reservation(student.user_id, appliance_id, program, start, heavy),
            _confirmed)


def _day_label(system, day):
    moment = datetime.combine(day, datetime.min.time())
    relative = format_day(moment, system.now)
    full = fmt_day_date(moment)
    return full if relative == full else f"{relative} · {full}"


def _manual_booking(system, student):
    st.caption(t("res.manual_note"))
    machines = system.appliances()
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        appliance_id = state.kept(
            st.selectbox, t("form.machine"), "manual_machine", [a.appliance_id for a in machines],
            format_func=lambda a: t("res.manual_machine_option",
                                    name=machine_name(system.get_appliance(a).name),
                                    status=status_label(system.get_appliance(a).status)))
    appliance = system.get_appliance(appliance_id)
    with c2:
        program = state.kept(st.selectbox, t("form.program"), f"manual_program_{appliance.appliance_type}",
                             appliance.get_programs(), format_func=program_label)
    with c3:
        day = st.date_input(t("form.date"), value=system.now.date(), key="manual_date",
                            format="DD.MM.YYYY")
    with c4:
        start_time = st.time_input(t("form.start_time"), value=system.now.time(), step=300, key="manual_time")
    heavy = state.kept(st.checkbox, t("form.heavy_load"), "manual_heavy")
    if st.button(t("res.manual_button"), key="manual_confirm"):
        start = datetime.combine(day, start_time)
        state.run_action(
            lambda: system.make_reservation(student.user_id, appliance_id, program, start, heavy),
            _confirmed)


# ======================================================================
# Smart recommendations
# ======================================================================
def recommendations_page(system, student):
    components.page_header(t("rec.title"), t("rec.subtitle"))
    components.source_tag(SOURCE_PREDICTION)

    c1, c2, c3, c4 = st.columns([1.3, 2, 1, 1.6])
    with c1:
        appliance_type = state.kept(st.radio, t("form.appliance_type"), "rec_type", TYPE_OPTIONS,
                                    format_func=type_label, horizontal=True)
    with c3:
        st.write("")
        heavy = state.kept(st.checkbox, t("form.heavy_load"), "rec_heavy")
    with c2:
        program = _program_select(system, appliance_type, f"rec_program_{appliance_type}", heavy)
    with c4:
        hours = state.kept(st.select_slider, t("rec.look_ahead"), "rec_hours", [12, 24, 48], initial=24,
                           format_func=lambda h: t("rec.hours", n=h))
    if st.button(t("rec.search_button"), key="rec_search", type="primary"):
        st.session_state["rec_request"] = {"student_id": student.user_id, "appliance_type": appliance_type,
                                           "program": program, "heavy_load": heavy, "hours_ahead": hours}

    request = st.session_state.get("rec_request")
    if request and request["student_id"] == student.user_id:
        _show_recommendations(system, student, request)

    with st.expander(t("rec.how_title")):
        predictor = system.predictor
        reason = tm(predictor.selection_reason) or tm(system.prediction_error)
        st.markdown(t("rec.how_body", model=model_label(predictor.selected_model_name or "-"), reason=reason))
        st.warning(t("rec.disclaimer"))


def _show_recommendations(system, student, request):
    try:
        result = system.recommend_slots(request["student_id"], request["appliance_type"], request["program"],
                                        heavy_load=request["heavy_load"], hours_ahead=request["hours_ahead"])
    except LaundryError as error:
        st.warning(t("rec.none_reason", reason=error_text(error)))
        return
    recs = result["recommendations"]
    if not recs:
        st.info(t("rec.none_found"))
        return

    st.markdown(t("rec.top_title", count=len(recs), program=program_label(request["program"]),
                  type=_type_noun(request["appliance_type"])))
    widths = [0.5, 2.2, 1.6, 1.1, 2.2, 1.3, 1.3]
    header = st.columns(widths)
    for col, key in zip(header, ["#", "rec.col_when", "rec.col_machine", "rec.col_duration",
                                 "rec.col_occupancy", "rec.col_crowding", ""]):
        col.markdown(f"**{t(key) if key.startswith('rec.') else key}**")
    for index, rec in enumerate(recs, start=1):
        cols = st.columns(widths)
        cols[0].markdown(f"**{index}**")
        cols[1].markdown(f"{format_day(rec['start_time'], system.now)} {rec['start_time']:%H:%M}"
                         f"-{rec['end_time']:%H:%M}")
        cols[2].markdown(f"{machine_name(rec['appliance_name'])}  \n"
                         f"<small>{t('rec.free_count', count=rec['free_machines'])}</small>",
                         unsafe_allow_html=True)
        cols[3].markdown(format_minutes(rec["duration_minutes"]))
        pct = rec["predicted_occupancy_pct"]
        if pct is None:
            cols[4].markdown(t("rec.no_prediction"))
        else:
            cols[4].progress(min(1.0, pct / 100), text=f"{pct:.0f} %")
        cols[5].markdown(components.level_pill(rec["crowding_level"]), unsafe_allow_html=True)
        if cols[6].button(t("rec.book_button"), key=f"rec_book_{index}", width="stretch"):
            def book(rec=rec):
                reservation = system.make_reservation(student.user_id, rec["appliance_id"], request["program"],
                                                      rec["start_time"], request["heavy_load"])
                st.session_state.pop("rec_request", None)   # the old list is no longer needed
                return reservation
            state.run_action(book, _confirmed)

    comparison = result["comparison"]
    if comparison:
        st.markdown(t("rec.compare_title"))
        k1, k2, k3 = st.columns(3)
        k1.metric(t("rec.recommended_avg"), f"{comparison['recommended_avg_pct']:.0f} %")
        k2.metric(t("rec.first_free", when=fmt_dt(comparison["first_available_start"])),
                  f"{comparison['first_available_pct']:.0f} %",
                  delta=t("rec.points", n=f"{comparison['first_available_pct'] - comparison['recommended_avg_pct']:+.0f}"),
                  delta_color="inverse")
        k3.metric(t("rec.busiest_free", when=fmt_dt(comparison["busiest_available_start"])),
                  f"{comparison['busiest_available_pct']:.0f} %",
                  delta=t("rec.points", n=f"{comparison['busiest_available_pct'] - comparison['recommended_avg_pct']:+.0f}"),
                  delta_color="inverse")
        st.caption(t("rec.estimate_note"))
        capacity = system.reports.available_capacity(request["hours_ahead"])
        st.plotly_chart(charts.recommendation_timeline(capacity, request["appliance_type"], recs),
                        width="stretch", key="rec_chart")


# ======================================================================
# Waiting queue
# ======================================================================
def queue_page(system, student):
    components.page_header(t("queue.title"), t("queue.subtitle"))
    st.caption(t("queue.rules"))
    columns = st.columns(2)
    for column, appliance_type in zip(columns, TYPE_OPTIONS):
        with column, st.container(border=True):
            _queue_panel(system, student, appliance_type)


def _queue_panel(system, student, appliance_type):
    st.markdown(f"### {t(f'queue.panel_title.{appliance_type}')}")
    mine = my_queue_status(system, student.user_id, appliance_type)
    if mine:
        a, b = st.columns(2)
        a.metric(t("queue.your_position"), f"#{mine['position']}")
        b.metric(t("queue.estimated_wait"), format_minutes(mine["estimated_wait_minutes"]))
        st.caption(t("queue.my_entry", program=program_label(mine["program"]),
                     waited=format_minutes(mine["waited_minutes"])))
        if st.button(t("queue.leave_button"), key=f"queue_leave_{appliance_type}"):
            state.run_action(lambda: system.leave_queue(student.user_id, appliance_type),
                             t("queue.left_ok", type=_type_noun(appliance_type)))
    else:
        heavy = state.kept(st.checkbox, t("form.heavy_load"), f"queue_heavy_{appliance_type}")
        program = _program_select(system, appliance_type, f"queue_program_{appliance_type}", heavy)
        if st.button(t(f"queue.join_button.{appliance_type}"), key=f"queue_join_{appliance_type}",
                     type="primary"):
            def message(_entry):
                if system.queue.is_waiting(student.user_id, appliance_type):
                    pos = system.queue.position(student.user_id, appliance_type)
                    return t("queue.joined_ok", type=_type_noun(appliance_type), position=pos)
                return t("queue.assigned_now", type=_type_noun(appliance_type))
            state.run_action(lambda: system.join_queue(student.user_id, appliance_type, program, heavy),
                             message)

    rows = system.queue_status(appliance_type)
    if rows:
        table = pd.DataFrame([{
            "#": r["position"],
            t("col.student"): t("card.you") if r["student_id"] == student.user_id else t("card.another_student"),
            t("col.program"): program_label(r["program"]),
            t("queue.col_waited"): format_minutes(r["waited_minutes"]),
            t("queue.col_est_wait"): format_minutes(r["estimated_wait_minutes"]),
        } for r in rows])
        st.dataframe(table, hide_index=True, width="stretch")
    else:
        st.caption(t("queue.nobody"))


# ======================================================================
# Notifications
# ======================================================================
def notifications_page(system, student):
    unread = system.notifications.unread_count(student.user_id)
    components.page_header(t("notif.title"), t("notif.unread", count=unread))
    if st.button(t("notif.mark_read"), key="notif_read", disabled=unread == 0):
        state.run_action(lambda: system.mark_notifications_read(student.user_id), t("notif.marked_ok"))
    components.notification_list(system, student.user_id)
