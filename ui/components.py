"""Reusable visual building blocks (cards, badges, headers, the sidebar clock)."""
import html

import streamlit as st

from ui import state
from ui.i18n import fmt_day_date, fmt_dt, level_label, machine_name, program_label, source_label, status_label, t, tm
from ui.view_models import (LEVEL_STYLES, SOURCE_STYLES, STATUS_STYLES, appliance_card,
                            notification_rows, reservation_actions)

CSS = """
<style>
.block-container {padding-top: 2rem;}
.page-title {font-size: 1.9rem; font-weight: 800; margin-bottom: .1rem; color: #0f172a;}
.page-subtitle {color: #64748b; margin-bottom: 1.2rem;}
.machine-card {background: #ffffff; border-radius: 14px; padding: 14px 16px; margin-bottom: 14px;
               border: 1px solid #e2e8f0; border-left: 7px solid var(--accent);
               box-shadow: 0 1px 3px rgba(15, 23, 42, .06); min-height: 150px;}
.machine-card.mine {box-shadow: 0 0 0 2px var(--accent);}
.machine-card .top {display: flex; justify-content: space-between; align-items: center;
                     flex-wrap: wrap; gap: 4px 8px;}
.machine-card .name {font-weight: 750; font-size: 1.08rem; color: #0f172a; white-space: nowrap;}
.machine-card .id {color: #94a3b8; font-size: .8rem; font-weight: 600;}
.machine-card .desc {color: #64748b; font-size: .82rem; margin: 2px 0 8px 0;}
.machine-card .detail {font-size: .9rem; color: #1e293b;}
.machine-card .next {font-size: .78rem; color: #94a3b8; margin-top: 6px;}
.pill {display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: .76rem;
       font-weight: 700; color: var(--fg); background: var(--bg); white-space: nowrap;}
.source-tag {display: inline-block; padding: 3px 10px; border-radius: 8px; font-size: .78rem;
             font-weight: 600; color: var(--fg); background: var(--bg); margin-bottom: 8px;}
.clock {background: #0f172a; color: #f8fafc; border-radius: 12px; padding: 6px 12px;
        text-align: center; margin-bottom: 6px;}
.clock .time {font-size: 1.7rem; font-weight: 800; letter-spacing: 1px; line-height: 1.2;}
.clock .date {font-size: .8rem; color: #cbd5e1;}
.demo-note {font-size: .72rem; color: #64748b; margin-top: -8px;}
[data-testid="stSidebarUserContent"] {padding-top: .5rem;}

</style>
"""


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


def page_header(title, subtitle=""):
    st.markdown(f'<div class="page-title">{html.escape(title)}</div>', unsafe_allow_html=True)
    if subtitle:
        st.markdown(f'<div class="page-subtitle">{html.escape(subtitle)}</div>', unsafe_allow_html=True)


def pill(text, color, background):
    return (f'<span class="pill" style="--fg:{color};--bg:{background}">'
            f'{html.escape(text)}</span>')


def level_pill(level):
    style = LEVEL_STYLES.get(level, LEVEL_STYLES["Unknown"])
    return pill(level_label(level), style["color"], style["background"])


def source_tag(source):
    """Label that says where the data on screen comes from."""
    style = SOURCE_STYLES[source]
    text = t("common.data_source", source=source_label(source))
    st.markdown(f'<span class="source-tag" style="--fg:{style["color"]};--bg:{style["background"]}">'
                f'{style["icon"]} {html.escape(text)}</span>', unsafe_allow_html=True)


# ----------------------------------------------------------------------
# Machine cards
# ----------------------------------------------------------------------
def machine_card(card):
    mine = " mine" if card["is_mine"] else ""
    st.markdown(f"""
<div class="machine-card{mine}" style="--accent:{card['color']}">
  <div class="top">
    <span class="name">{html.escape(card['name'])}</span>
    {pill(card['status'], card['color'], card['background'])}
  </div>
  <div class="id">{html.escape(card['appliance_id'])} · {html.escape(card['type_label'])}</div>
  <div class="desc">{html.escape(card['description'])}</div>
  <div class="detail">{html.escape(card['detail'])}</div>
  <div class="next">{html.escape(card['next_booking'])}</div>
</div>""", unsafe_allow_html=True)


def machine_grid(system, viewer, appliance_type=None, columns=4):
    appliances = system.appliances(appliance_type)
    cols = st.columns(columns)
    for index, appliance in enumerate(appliances):
        with cols[index % columns]:
            machine_card(appliance_card(system, appliance, viewer))


def status_legend():
    st.markdown(" ".join(pill(status_label(status), s["color"], s["background"])
                         for status, s in STATUS_STYLES.items()), unsafe_allow_html=True)


# ----------------------------------------------------------------------
# A student's own reservations, with Start / Cancel buttons
# ----------------------------------------------------------------------
def my_reservation_list(system, student, key_prefix):
    from ui.view_models import my_open_reservations
    reservations = my_open_reservations(system, student.user_id)
    if not reservations:
        st.info(t("res.none_open"))
        return
    for r in reservations:
        info = reservation_actions(system, r)
        name = machine_name(system.get_appliance(r.appliance_id).name)
        with st.container(border=True):
            left, middle, right = st.columns([5, 1.3, 1.3])
            with left:
                st.markdown(f"**{name}** · {program_label(r.program)} · "
                            f"{fmt_day_date(r.start_time)}, {r.start_time:%H:%M}-{r.end_time:%H:%M} "
                            f"&nbsp; `{r.reservation_id}`"
                            + (f"  · *{t('res.from_queue')}*" if r.source == "queue" else ""))
                st.caption(info["hint"])
                if info["progress"] is not None:
                    st.progress(info["progress"])
            with middle:
                if st.button(t("res.start_button"), key=f"{key_prefix}_start_{r.reservation_id}",
                             disabled=not info["can_start"], width="stretch"):
                    state.run_action(lambda: system.start_reservation(student.user_id, r.reservation_id),
                                     lambda res: t("res.started_ok", machine=name, end=f"{res.end_time:%H:%M}"))
            with right:
                if st.button(t("res.cancel_button"), key=f"{key_prefix}_cancel_{r.reservation_id}",
                             disabled=not info["can_cancel"], width="stretch"):
                    state.run_action(lambda: system.cancel_reservation(student.user_id, r.reservation_id),
                                     lambda res: t("res.cancelled_ok", id=res.reservation_id))


def notification_list(system, user_id, limit=None):
    rows = notification_rows(system, user_id, limit)
    if not rows:
        st.caption(t("notif.none"))
        return
    for row in rows:
        weight = "" if row["read"] else "**"
        st.markdown(f"{row['icon']} `{fmt_dt(row['time'])}` {weight}{row['message']}{weight}")


def event_lines(entry):
    """The events of one simulation-log entry as caption lines (translated)."""
    if not entry["events"]:
        st.caption(t("log.nothing_happened"))
    for e in entry["events"]:
        recipient = t("log.system") if e["to"] == "System" else e["to"]
        st.caption(f"**{e['time']:%H:%M}** → {recipient}: {tm(e['message'])}")


def log_entry_title(entry):
    return t("log.entry_title", title=tm(entry["title"]), start=f"{entry['from']:%H:%M}",
             end=f"{entry['to']:%H:%M}", count=len(entry["events"]))


# ----------------------------------------------------------------------
# Sidebar: simulated clock and controls (used by both roles)
# ----------------------------------------------------------------------
def clock_controls(system):
    """Simulated clock + time buttons: near the top of the sidebar, always visible."""
    now = system.now
    st.markdown(f'<div class="clock"><div class="date">⏱️ {t("sim.live")} · {fmt_day_date(now)} {now.year}</div>'
                f'<div class="time">{now:%H:%M}</div></div>', unsafe_allow_html=True)
    st.caption(t("sim.advance_caption"))
    c5, c10, c30 = st.columns(3)
    if c5.button("+5", key="sim_5", width="stretch", help=t("sim.advance_help", n=5)):
        state.advance_time(5)
    if c10.button("+10", key="sim_10", width="stretch", help=t("sim.advance_help", n=10)):
        state.advance_time(10)
    if c30.button("+30", key="sim_30", width="stretch", help=t("sim.advance_help", n=30)):
        state.advance_time(30)


def simulation_sidebar(system):
    """Event log of the last jump + demo scenario / reset (lower in the sidebar)."""
    log = system.simulation_log          # shared by all tabs, saved to simulation_log.json
    if log:
        last = log[0]
        expanded = st.session_state.pop("just_advanced", False)   # open right after a jump
        with st.expander(f"📜 {log_entry_title(last)}", expanded=expanded):
            event_lines(last)
    with st.expander(t("sim.demo_reset_title")):
        st.caption(t("sim.replace_note"))
        confirm = st.checkbox(t("sim.replace_confirm"), key="reset_confirm")
        if st.button(t("sim.load_demo"), key="load_demo", disabled=not confirm, width="stretch",
                     type="primary"):
            state.load_demo_scenario()
        if st.button(t("sim.reset_seed"), key="reset_sim", disabled=not confirm, width="stretch"):
            state.reset_simulation()
