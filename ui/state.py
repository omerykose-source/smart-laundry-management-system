"""Streamlit state handling: ONE LaundrySystem, actions that run exactly once.

How Streamlit works: the whole script runs again ("rerun") after every click.
So we must make sure that
  1. the LaundrySystem is NOT recreated on every rerun, and
  2. a backend action runs only once - on the click itself.

Solutions used here
-------------------
* st.cache_resource keeps ONE LaundrySystem object for the whole server.
  All browser tabs therefore see the same machines, clock, queue and event
  log (just like one real laundry room), and nothing is reset by a rerun.
* A re-entrant lock lets only one browser tab at a time read or change the
  system, so a tab never sees a half-finished clock jump of another tab.
* st.session_state stores per-browser UI data: the selected demo account,
  form choices, messages to show after a rerun, the last recommendation request.
* run_action() calls ONE LaundrySystem method, stores the result message,
  then calls st.rerun(). The next run only DISPLAYS the message; the action
  is not repeated, because Streamlit buttons are True only on their click.
"""
import os
import threading
from pathlib import Path

import streamlit as st

from laundry import LaundryError, LaundrySystem
from ui.i18n import LANGUAGES, error_text, t, tm

PROJECT_DIR = Path(__file__).resolve().parent.parent
SEED_DIR = PROJECT_DIR / "data" / "seed"


def data_dir():
    """data/ by default; tests point LAUNDRY_DATA_DIR at a temporary folder."""
    return os.environ.get("LAUNDRY_DATA_DIR", str(PROJECT_DIR / "data"))


@st.cache_resource(show_spinner="Loading the laundry system ...")
def _shared_system(directory):
    return LaundrySystem(Path(directory), seed_dir=SEED_DIR)


@st.cache_resource
def _shared_lock(directory):
    # RLock = the same tab may take it again (rendering -> clicking an action).
    return threading.RLock()


def get_system():
    return _shared_system(data_dir())


def system_lock():
    """Use as `with state.system_lock():` around everything that touches the system."""
    return _shared_lock(data_dir())


def forget_system():
    """Drop the cached system (used after repairing broken data files)."""
    _shared_system.clear()


# ----------------------------------------------------------------------
# Messages shown after a rerun
# ----------------------------------------------------------------------
def flash(message, level="success"):
    st.session_state.setdefault("flash", []).append((level, message))


def show_flash():
    for level, message in st.session_state.pop("flash", []):
        {"success": st.success, "error": st.error, "warning": st.warning,
         "info": st.info}[level](message)


# ----------------------------------------------------------------------
# Running backend actions
# ----------------------------------------------------------------------
def run_action(action, success_message):
    """Run one backend call. On success show `success_message` (text, or a
    function receiving the result); on a LaundryError show the rule that was
    broken. Then rerun so every part of the page shows the new state."""
    with system_lock():
        try:
            result = action()
        except LaundryError as error:
            flash(error_text(error), "error")        # the broken rule, in the chosen language
        else:
            text = success_message(result) if callable(success_message) else success_message
            if text:
                flash(text, "success")
    st.rerun()


def advance_time(minutes):
    """Simulation button: move the clock and list what happened in the message."""
    system = get_system()
    with system_lock():
        before = system.now
        try:
            system.advance_time(minutes)
        except LaundryError as error:
            flash(error_text(error), "error")
        else:
            events = system.simulation_log[0]["events"]
            lines = [t("sim.jump_summary", minutes=minutes, start=f"{before:%H:%M}",
                       end=f"{system.now:%H:%M}", count=len(events))]
            lines += [f"- `{e['time']:%H:%M}` **{e['to']}**: {tm(e['message'])}" for e in events]
            if not events:
                lines.append(f"- {t('log.nothing_happened')}")
            flash("\n".join(lines), "info")
            st.session_state["just_advanced"] = True
    st.rerun()


def reset_simulation():
    with system_lock():
        get_system().reset_simulation()
    _clear_demo_ui_state()
    flash(t("sim.reset_done"), "info")
    st.rerun()


def load_demo_scenario():
    with system_lock():
        steps = get_system().load_demo_scenario()
    _clear_demo_ui_state()
    flash(t("sim.demo_loaded") + "\n" + "\n".join(f"- {tm(step)}" for step in steps), "info")
    st.rerun()


def _clear_demo_ui_state():
    for key in ("rec_request", "reset_confirm", "demo_confirm", "admin_reset_confirm",
                "admin_demo_confirm"):
        st.session_state.pop(key, None)    # untick confirmation boxes, forget old results


# Widgets whose option labels are translated (selectbox / radio / multiselect / slider).
_RELABEL_KEYS = {"demo_user", "page_student", "page_admin", "book_type", "book_day", "manual_machine",
                 "rec_type", "rec_hours", "ai_type", "ai_day", "admin_status_filter", "admin_cancel_select"}
_RELABEL_PREFIXES = ("book_program_", "book_start_", "book_machine_", "manual_program_", "rec_program_",
                     "queue_program_")


def refresh_translated_widgets():
    """Called when the language changes.

    The browser remembers a dropdown's choice by its DISPLAYED text. After a
    language switch that text is in the old language, so we hand every
    translated widget its (unchanged) value again; Streamlit then redraws
    it with the label in the new language.
    """
    for key in list(st.session_state.keys()):
        if key in _RELABEL_KEYS or key.startswith(_RELABEL_PREFIXES):
            st.session_state[key] = st.session_state[key]


def current_user(system):
    """The demo account chosen in the sidebar (default: the first student)."""
    user_id = st.session_state.get("demo_user")
    try:
        return system.get_user(user_id)
    except LaundryError:
        return system.students()[0]


# ----------------------------------------------------------------------
# Form choices that survive a page change
# ----------------------------------------------------------------------
def kept(widget, label, key, options=None, initial=None, **kwargs):
    """Create a widget whose value is remembered when the user visits another page.

    Streamlit deletes a widget's value when the widget is not drawn (e.g. on
    another page). We copy the value to a second, normal session-state key and
    put it back the next time the widget is drawn - but only if it is still a
    valid option (the list of dates, for example, changes as time passes).
    """
    memory = f"_kept_{key}"
    if key not in st.session_state:
        saved = st.session_state.get(memory, initial)
        if saved is not None and (options is None or _is_valid(saved, options)):
            st.session_state[key] = saved
    if options is None:
        value = widget(label, key=key, **kwargs)
    else:
        value = widget(label, options, key=key, **kwargs)
    st.session_state[memory] = value
    return value


def _is_valid(value, options):
    options = list(options)
    if isinstance(value, list):                 # multiselect
        return all(v in options for v in value)
    return value in options


# ----------------------------------------------------------------------
# Optional deep links, e.g. http://localhost:8501/?user=A001&page=Analytics
# ----------------------------------------------------------------------
def apply_deep_link(system, student_pages, admin_pages):
    """On the FIRST run of a browser session, pre-select account and page from the URL."""
    if st.session_state.get("_deep_link_done"):
        return
    st.session_state["_deep_link_done"] = True
    params = st.query_params
    if params.get("lang") in LANGUAGES and "language" not in st.session_state:
        st.session_state["language"] = params.get("lang")
    user_id = params.get("user")
    if user_id:
        try:
            user = system.get_user(user_id)
        except LaundryError:
            return
        st.session_state["demo_user"] = user.user_id
        page_text = params.get("page", "").lower()
        pages, key = (admin_pages, "page_admin") if user.can_manage_appliances() else (student_pages, "page_student")
        match = next((p for p in pages if page_text and page_text in p.lower()), None)
        if match:
            st.session_state[key] = match
