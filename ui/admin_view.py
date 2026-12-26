"""Administrator pages: overview, machines, reservations & queues, analytics, simulation.
All visible text comes from t() / tm() (ui/i18n.py)."""
import pandas as pd
import streamlit as st

from laundry import DEMO_SCRIPT, ReservationStatus
from laundry.reports import SOURCE_HISTORY, SOURCE_PREDICTION, SOURCE_SIMULATION
from ui import charts, components, state
from ui.i18n import (day_name, fmt_day_date, fmt_dt, fmt_long_date, format_minutes, level_label,
                     machine_name, model_label, program_label, source_label, status_label, t, tm,
                     type_label)
from ui.view_models import appliance_card, reservation_rows, status_counts

TYPES = ["washer", "dryer"]
DAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _type_or_all(value):
    return t("common.all") if value == "all" else type_label(value)


# ======================================================================
# Overview
# ======================================================================
def overview_page(system, admin):
    now = system.now
    components.page_header(t("admin.overview_title"),
                           t("admin.overview_subtitle", name=admin.name, office=admin.office,
                             date=fmt_long_date(now), time=f"{now:%H:%M}"))
    if system.recovery_log:
        with st.expander(t("admin.repaired"), expanded=True):
            for line in system.recovery_log:
                st.caption(tm(line))

    counts = status_counts(system)
    summary = system.reports.summary()
    waiting = sum(len(system.queue.entries(kind)) for kind in TYPES)
    c = st.columns(5)
    c[0].metric(t("admin.kpi_appliances"), len(system.appliances()))
    c[1].metric(status_label("Available"), counts["Available"])
    c[2].metric(status_label("Reserved"), counts["Reserved"])
    c[3].metric(status_label("In Use"), counts["In Use"])
    c[4].metric(status_label("Under Maintenance"), counts["Under Maintenance"])
    c = st.columns(5)
    c[0].metric(t("admin.kpi_waiting"), waiting)
    no_shows = system.reports.no_show_statistics().set_index("appliance_type").loc["all"]
    c[1].metric(t("admin.kpi_no_shows"), int(no_shows["no_shows"]),
                help=t("admin.kpi_no_shows_help", rate=no_shows["no_show_rate_pct"]))
    avg_wait = summary["avg_wait_minutes"]
    c[2].metric(t("admin.kpi_avg_wait"), format_minutes(avg_wait) if avg_wait is not None else t("common.no_data"))
    c[3].metric(t("admin.kpi_utilization"), f"{summary['washer_utilization_pct']:.1f} %")
    fairness = summary["washer_fairness_index"]
    c[4].metric(t("admin.kpi_fairness"), fairness if fairness is not None else "-", help=t("admin.kpi_fairness_help"))
    components.source_tag(SOURCE_SIMULATION)

    st.subheader(t("dash.laundry_room"))
    components.status_legend()
    st.write("")
    components.machine_grid(system, admin, "washer", columns=4)
    components.machine_grid(system, admin, "dryer", columns=4)

    left, right = st.columns([3, 2])
    with left:
        st.subheader(t("admin.current_reservations"))
        open_list = system.reservations.open_reservations()
        if open_list:
            st.dataframe(pd.DataFrame(reservation_rows(system, open_list, include_student=True)),
                         hide_index=True, width="stretch")
        else:
            st.caption(t("admin.no_open_reservations"))
    with right:
        st.subheader(t("admin.system_events"))
        events = [e for entry in system.simulation_log for e in entry["events"]][:8]
        if not events:
            st.caption(t("admin.no_events"))
        for e in events:
            recipient = t("log.system") if e["to"] == "System" else e["to"]
            st.markdown(f"`{fmt_dt(e['time'])}` **{recipient}**: {tm(e['message'])}")


# ======================================================================
# Machine management
# ======================================================================
def machines_page(system, admin):
    components.page_header(t("admin.machines_title"), t("admin.machines_subtitle"))
    st.subheader(t("admin.maintenance"))
    st.caption(t("admin.maintenance_note"))
    for appliance_type in TYPES:
        machines = system.appliances(appliance_type)
        cols = st.columns(len(machines) if len(machines) > 3 else 4)
        for col, appliance in zip(cols, machines):
            with col:
                components.machine_card(appliance_card(system, appliance, admin))
                name = machine_name(appliance.name)
                if appliance.is_under_maintenance():
                    label, target, message = t("admin.back_in_service"), False, t("admin.back_ok", machine=name)
                else:
                    label, target, message = t("admin.to_maintenance"), True, t("admin.maintenance_ok", machine=name)
                if st.button(label, key=f"maint_{appliance.appliance_id}", width="stretch"):
                    state.run_action(lambda a=appliance, on=target: system.set_maintenance(admin.user_id, a.appliance_id, on),
                                     message)

    st.subheader(t("admin.fairness_settings"))
    settings = system.settings
    with st.container(border=True):
        a, b, c = st.columns(3)
        washer_limit = a.number_input(t("admin.limit_washer"), min_value=1, max_value=14,
                                      value=settings["weekly_limits"]["washer"], step=1, key="limit_washer")
        dryer_limit = b.number_input(t("admin.limit_dryer"), min_value=1, max_value=14,
                                     value=settings["weekly_limits"]["dryer"], step=1, key="limit_dryer")
        c.markdown(t("admin.fixed_rules", grace=settings["no_show_grace_minutes"],
                     open=settings["max_upcoming_per_type"], horizon=settings["booking_horizon_days"]))
        if st.button(t("admin.save_limits"), key="limits_save", type="primary"):
            def save():
                for appliance_type, limit in (("washer", washer_limit), ("dryer", dryer_limit)):
                    if limit != settings["weekly_limits"][appliance_type]:
                        system.set_weekly_limit(admin.user_id, appliance_type, int(limit))
            state.run_action(save, t("admin.limits_saved", washer=washer_limit, dryer=dryer_limit))


# ======================================================================
# Reservations and queues
# ======================================================================
def reservations_queues_page(system, admin):
    components.page_header(t("admin.resq_title"), t("admin.resq_subtitle"))
    components.source_tag(SOURCE_SIMULATION)
    tabs = st.tabs([t("admin.tab_all"), t("admin.tab_queues"), t("admin.tab_no_shows"), t("admin.tab_usage")])

    with tabs[0]:
        statuses = state.kept(st.multiselect, t("col.status"), "admin_status_filter", list(ReservationStatus.ALL),
                              initial=list(ReservationStatus.ALL), format_func=status_label)
        shown = [r for r in reversed(system.reservations.all()) if r.status in statuses]
        st.dataframe(pd.DataFrame(reservation_rows(system, shown, include_student=True)),
                     hide_index=True, width="stretch")
        cancellable = [r for r in system.reservations.open_reservations()
                       if r.status == ReservationStatus.SCHEDULED]
        if cancellable:
            with st.container(border=True):
                st.markdown(t("admin.cancel_title"))
                a, b = st.columns([3, 1])
                chosen = a.selectbox(t("admin.reservation"), [r.reservation_id for r in cancellable],
                                     key="admin_cancel_select", label_visibility="collapsed",
                                     format_func=lambda rid: _reservation_label(system, rid))
                if b.button(t("admin.cancel_button"), key="admin_cancel", width="stretch"):
                    state.run_action(lambda: system.cancel_reservation(admin.user_id, chosen),
                                     t("admin.cancelled_ok", id=chosen))

    with tabs[1]:
        cols = st.columns(2)
        for col, appliance_type in zip(cols, TYPES):
            with col:
                st.markdown(f"**{t(f'queue.panel_title.{appliance_type}')}**")
                rows = system.queue_status(appliance_type)
                if rows:
                    st.dataframe(pd.DataFrame([{
                        "#": r["position"], t("col.student"): r["student_name"],
                        t("col.program"): program_label(r["program"]), t("queue.col_joined"): f"{r['joined_at']:%H:%M}",
                        t("queue.col_waited"): format_minutes(r["waited_minutes"]),
                        t("queue.col_est_wait"): format_minutes(r["estimated_wait_minutes"])} for r in rows]),
                        hide_index=True, width="stretch")
                else:
                    st.caption(t("common.empty"))
        st.markdown(f"**{t('admin.queue_history')}**")
        history = system.queue.history_rows()
        if history:
            st.dataframe(pd.DataFrame([{
                t("col.student"): system.get_user(h["student_id"]).name,
                t("col.type"): type_label(h["appliance_type"]), t("col.program"): program_label(h["program"]),
                t("queue.col_joined"): h["joined_at"][-5:], t("queue.col_left"): h["left_at"][-5:],
                t("queue.col_waited"): format_minutes(int(h["wait_minutes"])),
                t("queue.col_outcome"): t(f"outcome.{h['outcome']}"), t("col.id"): h["reservation_id"] or "-",
            } for h in reversed(history)]), hide_index=True, width="stretch")
        else:
            st.caption(t("admin.no_queue_activity"))

    with tabs[2]:
        missed = [r for r in reversed(system.reservations.all()) if r.cancel_reason == "No-show"]
        st.dataframe(pd.DataFrame(reservation_rows(system, missed, include_student=True)),
                     hide_index=True, width="stretch")
        stats = system.reports.no_show_statistics()
        st.dataframe(pd.DataFrame([{
            t("col.type"): _type_or_all(row["appliance_type"]), t("admin.col_due"): row["reservations_due"],
            t("admin.col_no_shows"): row["no_shows"], t("admin.col_early_cancel"): row["early_cancellations"],
            t("admin.col_no_show_rate"): row["no_show_rate_pct"], t("col.source"): source_label(row["data_source"]),
        } for _, row in stats.iterrows()]), hide_index=True, width="stretch")

    with tabs[3]:
        usage = system.reports.weekly_usage_by_student()
        washer_col, dryer_col = t("admin.col_washer_uses"), t("admin.col_dryer_uses")
        table = pd.DataFrame({
            t("col.id"): usage["student_id"], t("col.student"): usage["name"],
            washer_col: usage["washer_uses"], t("admin.col_washer_limit"): usage["washer_limit"],
            dryer_col: usage["dryer_uses"], t("admin.col_dryer_limit"): usage["dryer_limit"]})
        st.dataframe(table, hide_index=True, width="stretch", column_config={
            washer_col: st.column_config.ProgressColumn(washer_col, min_value=0,
                                                        max_value=int(usage["washer_limit"].max()), format="%d"),
            dryer_col: st.column_config.ProgressColumn(dryer_col, min_value=0,
                                                       max_value=int(usage["dryer_limit"].max()), format="%d")})


def _reservation_label(system, reservation_id):
    r = system.reservations.get(reservation_id)
    return (f"{r.reservation_id} · {system.get_user(r.student_id).name} · "
            f"{machine_name(system.get_appliance(r.appliance_id).name)} · {fmt_dt(r.start_time)}")


# ======================================================================
# Analytics and reports
# ======================================================================
def analytics_page(system, admin):
    components.page_header(t("admin.analytics_title"), t("admin.analytics_subtitle"))
    with st.spinner(t("admin.loading_model")):
        predictor = system.predictor
    reports = system.reports
    tabs = st.tabs([t("admin.tab_live"), t("admin.tab_history"), t("admin.tab_ai"), t("admin.tab_models")])

    with tabs[0]:
        components.source_tag(SOURCE_SIMULATION)
        st.plotly_chart(charts.utilization_by_machine(reports.machine_utilization()), width="stretch",
                        key="chart_util")
        a, b = st.columns(2)
        with a:
            st.plotly_chart(charts.waiting_times(reports.waiting_time_statistics()), width="stretch",
                            key="chart_wait")
        with b:
            st.plotly_chart(charts.no_shows(reports.no_show_statistics()), width="stretch", key="chart_noshow")
        fairness = reports.fairness_summary()
        st.plotly_chart(charts.student_usage(reports.weekly_usage_by_student(), system.settings["weekly_limits"]),
                        width="stretch", key="chart_usage")
        f = st.columns(4)
        f[0].metric(t("admin.fairness_washers"), fairness["washer"]["jain_fairness_index"] or "-")
        f[1].metric(t("admin.fairness_dryers"), fairness["dryer"]["jain_fairness_index"] or "-")
        f[2].metric(t("admin.at_washer_limit"), fairness["washer"]["students_at_limit"])
        f[3].metric(t("admin.without_wash"), fairness["washer"]["students_without_use"])
        st.caption(t("admin.jain_note"))
        usage = reports.simulation_hourly_usage()
        if not usage.empty:
            st.plotly_chart(charts.simulation_hourly_usage(usage), width="stretch", key="chart_sim_hours")

    with tabs[1]:
        components.source_tag(SOURCE_HISTORY)
        st.info(t("admin.synthetic_note"))
        st.plotly_chart(charts.historical_hourly_demand(reports.historical_hourly_profile()), width="stretch",
                        key="chart_hist_hours")
        st.plotly_chart(charts.weekday_distribution(reports.historical_weekly_distribution()), width="stretch",
                        key="chart_hist_week")

    with tabs[2]:
        components.source_tag(SOURCE_PREDICTION)
        if not predictor.is_ready:
            st.warning(t("admin.no_predictions", reason=tm(system.prediction_error)))
        else:
            forecast = predictor.forecast_table()
            a, b = st.columns([1, 1])
            with a:
                appliance_type = state.kept(st.radio, t("form.appliance_type"), "ai_type", TYPES,
                                            format_func=type_label, horizontal=True)
            with b:
                day = state.kept(st.selectbox, t("admin.day_for_chart"), "ai_day", DAY_ORDER,
                                 initial=DAY_ORDER[system.now.weekday()],
                                 format_func=lambda d: day_name(DAY_ORDER.index(d)))
            st.plotly_chart(charts.demand_heatmap(forecast, appliance_type), width="stretch", key="chart_heatmap")
            st.plotly_chart(charts.predicted_day_profile(forecast, appliance_type, day), width="stretch",
                            key="chart_day")
            st.plotly_chart(charts.capacity_outlook(reports.available_capacity(24), appliance_type),
                            width="stretch", key="chart_capacity")
            st.markdown(f"**{t('admin.top_peaks')}**")
            peaks = reports.predicted_peak_hours(5)
            st.dataframe(pd.DataFrame([{
                t("col.type"): type_label(row["appliance_type"]),
                t("col.day"): day_name(DAY_ORDER.index(row["day_name"])), t("col.hour"): f"{row['hour']:02d}:00",
                t("admin.col_predicted"): row["predicted_occupancy_pct"],
                t("rec.col_crowding"): level_label(row["crowding_level"]),
                t("col.source"): source_label(row["data_source"]),
            } for _, row in peaks.iterrows()]), hide_index=True, width="stretch")
            st.markdown(f"**{t('admin.capacity_by_period')}**")
            periods = reports.capacity_by_period(24)
            st.dataframe(pd.DataFrame([{
                t("col.day"): fmt_day_date(pd.Timestamp(row["date"])), t("col.period"): t(f"period.{row['period']}"),
                t("col.type"): type_label(row["appliance_type"]), t("admin.col_free_minutes"): row["free_minutes"],
                t("admin.col_booked_minutes"): row["booked_minutes"],
                t("admin.col_avg_predicted"): row["avg_predicted_occupancy_pct"],
            } for _, row in periods.iterrows()]), hide_index=True, width="stretch")

    with tabs[3]:
        components.source_tag(SOURCE_PREDICTION)
        evaluation = predictor.evaluation
        if evaluation is None:
            st.warning(tm(predictor.selection_reason) or tm(system.prediction_error))
        else:
            train, test = evaluation["train_period"], evaluation["test_period"]
            st.markdown(t("admin.split_note", train_start=fmt_day_date(train[0]), train_end=fmt_day_date(train[1]),
                          train_weeks=evaluation["train_weeks"], test_start=fmt_day_date(test[0]),
                          test_end=fmt_day_date(test[1]), test_weeks=evaluation["test_weeks"]))
            st.plotly_chart(charts.model_mae(evaluation["results"], predictor.selected_model_name),
                            width="stretch", key="chart_mae")
            st.dataframe(pd.DataFrame([{
                t("admin.col_model"): model_label(r["model"]), t("admin.col_mae"): r["mae"],
                t("admin.col_level_accuracy"): r["level_accuracy_pct"],
                t("admin.col_busy_detected"): r["busy_hours_detected_pct"],
            } for r in evaluation["results"]]), hide_index=True, width="stretch")
            st.success(t("admin.selected_model", model=model_label(predictor.selected_model_name),
                         reason=tm(predictor.selection_reason)))
            st.plotly_chart(charts.mae_by_day(evaluation["mae_by_day"]), width="stretch", key="chart_mae_day")
        for model in predictor.describe_models():
            with st.expander(t("admin.how_model_works", model=model_label(model["model"]))):
                st.write(t(f"model_explain.{model['model']}"))


# ======================================================================
# Simulation controls
# ======================================================================
def simulation_page(system, admin):
    components.page_header(t("admin.sim_title"), t("admin.sim_subtitle"))
    now = system.now
    start = system.clock.start_time
    c = st.columns([2, 1, 1, 1])
    c[0].markdown(f'<div class="clock"><div class="date">{fmt_long_date(now)}</div>'
                  f'<div class="time">{now:%H:%M}</div>'
                  f'<div class="date">{t("admin.since_start", elapsed=format_minutes(system.clock.elapsed_minutes), start=fmt_dt(start))}'
                  f'</div></div>', unsafe_allow_html=True)
    for col, minutes in zip(c[1:], (5, 10, 30)):
        if col.button(t("admin.advance_button", n=minutes), key=f"admin_sim_{minutes}", width="stretch",
                      type="primary"):
            state.advance_time(minutes)
    st.caption(t("admin.sim_explanation"))

    st.subheader(t("admin.event_log"))
    st.caption(t("admin.event_log_note"))
    log = system.simulation_log
    if not log:
        st.caption(t("admin.event_log_empty"))
    for index, entry in enumerate(log[:10]):
        title = t("admin.log_title", title=tm(entry["title"]), start=fmt_dt(entry["from"]),
                  end=f"{entry['to']:%H:%M}", count=len(entry["events"]))
        with st.expander(title, expanded=index == 0):
            if not entry["events"]:
                st.caption(t("log.nothing_happened"))
            else:
                st.dataframe(pd.DataFrame([{
                    t("col.time"): f"{e['time']:%H:%M}",
                    t("col.to"): t("log.system") if e["to"] == "System" else e["to"],
                    t("col.event"): tm(e["message"])} for e in entry["events"]]), hide_index=True, width="stretch")

    st.subheader(t("admin.demo_title"))
    st.caption(t("admin.demo_note"))
    confirm = st.checkbox(t("admin.demo_confirm"), key="admin_demo_confirm")
    a, b = st.columns(2)
    if a.button(t("admin.load_demo_button"), key="admin_load_demo", disabled=not confirm, type="primary",
                width="stretch"):
        state.load_demo_scenario()
    if b.button(t("sim.reset_seed"), key="admin_reset", disabled=not confirm, width="stretch"):
        state.reset_simulation()
    with st.expander(t("admin.presenter_guide"), expanded=False):
        st.dataframe(pd.DataFrame([{
            t("admin.col_step"): i, t("admin.col_account"): account or tm(_any_account()),
            t("admin.col_action"): tm(action)} for i, (account, action) in enumerate(DEMO_SCRIPT, start=1)]),
            hide_index=True, width="stretch")


def _any_account():
    from laundry.messages import Message
    return Message("demo.any_account")
