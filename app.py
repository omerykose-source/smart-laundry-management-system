"""AI-Powered Smart Laundry Machine Management System - Streamlit entry point.

"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # make `laundry` and `ui` importable

import streamlit as st  # noqa: E402

st.set_page_config(page_title="Smart Laundry", page_icon="🧺", layout="wide")

from laundry import DataStorage, LaundryError  # noqa: E402
from ui import admin_view, components, state, student_view  # noqa: E402
from ui.i18n import LANGUAGES, error_text, t  # noqa: E402

# Page id (language-neutral, also used in deep links) -> (icon, text key, page function).
# The radio button stores the ID, so switching the language never changes the page.
STUDENT_PAGES = {
    "Dashboard": ("🏠", "nav.dashboard", student_view.dashboard_page),
    "Reservations": ("📅", "nav.reservations", student_view.reservations_page),
    "Smart Recommendations": ("🤖", "nav.recommendations", student_view.recommendations_page),
    "Waiting Queue": ("⏳", "nav.queue", student_view.queue_page),
    "Notifications": ("🔔", "nav.notifications", student_view.notifications_page),
}
ADMIN_PAGES = {
    "Overview": ("📊", "nav.overview", admin_view.overview_page),
    "Machine Management": ("🛠️", "nav.machines", admin_view.machines_page),
    "Reservations & Queues": ("📋", "nav.reservations_queues", admin_view.reservations_queues_page),
    "Analytics & Reports": ("📈", "nav.analytics", admin_view.analytics_page),
    "Simulation Controls": ("⏱️", "nav.simulation", admin_view.simulation_page),
}


def page_label(pages, page_id):
    if page_id not in pages:
        return str(page_id)
    icon, key, _ = pages[page_id]
    return f"{icon} {t(key)}"


def account_label(system, user_id):
    user = system.get_user(user_id)
    if user.can_manage_appliances():
        return t("account.admin", name=user.name)
    return t("account.student", name=user.name, room=user.room_number)


def show_data_error(error):
    st.error(t("app.data_error", error=error_text(error)))
    if st.button(t("app.restore_demo"), key="repair_data", type="primary"):
        DataStorage(state.data_dir(), seed_dir=state.SEED_DIR).reset_to_seed()
        state.forget_system()
        st.rerun()


def main():
    components.inject_css()
    try:
        system = state.get_system()
    except LaundryError as error:
        show_data_error(error)
        return
    # One browser tab at a time reads/changes the shared system (see ui/state.py).
    # Never wait forever: if another tab is busy for too long, say so.
    lock = state.system_lock()
    if not lock.acquire(timeout=15):
        st.warning(t("app.busy"))
        return
    try:
        render(system)
    finally:
        lock.release()


def render(system):
    state.apply_deep_link(system, STUDENT_PAGES, ADMIN_PAGES)
    with st.sidebar:
        st.markdown("### 🧺 Smart Laundry")
        # Language: stored in st.session_state["language"], kept across pages,
        # accounts and reruns. Changing it only changes the texts on screen.
        st.radio("🌐 Dil / Language", list(LANGUAGES), key="language", horizontal=True,
                 format_func=LANGUAGES.get, on_change=state.refresh_translated_widgets)
        accounts = [u.user_id for u in system.students() + system.admins()]
        st.selectbox(t("app.demo_account"), accounts, key="demo_user",
                     format_func=lambda uid: account_label(system, uid))
        st.markdown(f'<div class="demo-note">{t("app.demo_note")}</div>', unsafe_allow_html=True)
        user = state.current_user(system)
        components.clock_controls(system)

        # Polymorphism: the user object decides which pages it may see.
        is_admin = user.can_manage_appliances()
        pages = ADMIN_PAGES if is_admin else STUDENT_PAGES
        # Streamlit forgets a widget's value while it is not shown, so each role's
        # page choice is also remembered separately and restored on switching back.
        widget_key = "page_admin" if is_admin else "page_student"
        memory_key = f"{widget_key}_memory"
        if widget_key not in st.session_state and memory_key in st.session_state:
            st.session_state[widget_key] = st.session_state[memory_key]
        page = st.radio(t("app.navigation"), list(pages), key=widget_key,
                        format_func=lambda page_id: page_label(pages, page_id))
        st.session_state[memory_key] = page
        unread = system.notifications.unread_count(user.user_id)
        st.caption(t("app.unread", count=unread))
        st.divider()
        components.simulation_sidebar(system)

    state.show_flash()
    pages[page][2](system, user)


main()
