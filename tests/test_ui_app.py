"""Automated GUI tests with Streamlit's headless AppTest.

AppTest runs app.py exactly like `streamlit run`, but without a browser:
the tests choose options, click the REAL buttons, and then check the result
by loading a brand-new LaundrySystem from the saved files (so persistence is
tested at the same time). Every test uses its own temporary data folder.
"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import time
from pathlib import Path

from streamlit.testing.v1 import AppTest

from helpers import SEED_DIR, at
from laundry import LaundrySystem

PROJECT_DIR = Path(__file__).resolve().parent.parent
APP_FILE = PROJECT_DIR / "app.py"
sys.path.insert(0, str(PROJECT_DIR))


class AppTestCase(unittest.TestCase):

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.data_dir = self.temp_dir / "data"
        os.environ["LAUNDRY_DATA_DIR"] = str(self.data_dir)

    def tearDown(self):
        os.environ.pop("LAUNDRY_DATA_DIR", None)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # ----- helpers --------------------------------------------------------
    def start(self, prepare=None):
        """Optionally prepare the data with the backend, then open the app."""
        if prepare:
            prepare(LaundrySystem(self.data_dir, seed_dir=SEED_DIR))
        self.app = AppTest.from_file(str(APP_FILE), default_timeout=60)
        self.app.session_state["language"] = "en"   # these tests check the English texts
        self.app.run()
        self.assertNoException()
        return self.app

    def saved(self):
        """A fresh system read from the files = what survives a restart."""
        return LaundrySystem(self.data_dir, seed_dir=SEED_DIR)

    def assertNoException(self):
        self.assertEqual([e.value for e in self.app.exception], [])

    def run_app(self):
        self.app.run()
        self.assertNoException()

    def login(self, user_id):
        self.app.selectbox(key="demo_user").set_value(user_id)
        self.run_app()

    def go(self, page):
        key = "page_admin" if self.app.session_state["demo_user"].startswith("A") else "page_student"
        radio = self.app.radio(key=key)
        radio.set_value(next(option for option in radio.options if page in option))
        self.run_app()

    def click(self, key):
        self.app.button(key=key).click()
        self.run_app()

    def by_label(self, widgets, label):
        return next(w for w in widgets if w.label == label)

    def messages(self, kind):
        return [m.value for m in getattr(self.app, kind)]

    def page_text(self):
        return " ".join(m.value for m in self.app.markdown) + " ".join(c.value for c in self.app.caption)


class TestNavigation(AppTestCase):

    def test_every_page_renders_for_students_and_admin(self):
        self.start()
        for option in self.app.radio(key="page_student").options:
            self.go(option)
        self.login("A001")
        for option in self.app.radio(key="page_admin").options:
            self.go(option)

    def test_roles_see_different_navigation(self):
        self.start()
        student_pages = self.app.radio(key="page_student").options
        self.assertIn("🤖 Smart Recommendations", student_pages)
        self.assertNotIn("🛠️ Machine Management", student_pages)
        self.login("A001")
        self.assertIn("🛠️ Machine Management", self.app.radio(key="page_admin").options)

    def test_switching_users_keeps_state(self):
        self.start()
        self.go("Reservations")
        self.by_label(self.app.selectbox, "Program").set_value("Cotton")
        self.run_app()
        self.click("book_confirm")
        self.login("A001")
        self.assertIn("R0012", str(self.app.dataframe[0].value["ID"].tolist()))  # admin sees it
        self.login("S001")
        self.assertIn("Reservations", self.app.radio(key="page_student").value)   # page remembered
        self.assertIn("R0012", self.page_text())


class TestReservationWorkflow(AppTestCase):

    def test_book_start_and_cancel_through_the_gui(self):
        self.start()
        self.go("Reservations")
        self.by_label(self.app.selectbox, "Program").set_value("Cotton")
        self.run_app()
        start = self.by_label(self.app.selectbox, "Start time")
        self.assertEqual(start.value, at(18, 0))
        self.click("book_confirm")
        self.assertIn("Reservation R0012 confirmed", self.messages("success")[0])
        r = self.saved().reservations.get("R0012")
        self.assertEqual((r.student_id, r.appliance_id, r.program, r.start_time), ("S001", "W1", "Cotton", at(18, 0)))

        self.click("res_start_R0012")
        self.assertTrue(self.saved().get_appliance("W1").is_in_use())

        # a dryer booking via the manual form, then cancel it
        self.app.selectbox(key="manual_machine").set_value("D1")
        self.app.time_input(key="manual_time").set_value(time(20, 0))
        self.run_app()
        self.click("manual_confirm")
        self.assertIn("R0013", self.messages("success")[0])
        self.click("res_cancel_R0013")
        self.assertEqual(self.saved().reservations.get("R0013").cancel_reason, "Cancelled by student")

    def test_backend_rules_are_shown_as_errors(self):
        self.start()
        self.login("S008")                                   # Selin: 3/3 washer uses
        self.go("Reservations")
        self.app.selectbox(key="manual_machine").set_value("W1")
        self.app.time_input(key="manual_time").set_value(time(20, 0))
        self.run_app()
        self.click("manual_confirm")
        self.assertIn("3 of 3", self.messages("error")[0])
        self.login("S001")
        self.app.selectbox(key="manual_program_washer").set_value("Cotton")
        self.app.time_input(key="manual_time").set_value(time(23, 0))
        self.run_app()
        self.click("manual_confirm")
        self.assertIn("allowed start times are 07:00 to 22:50", self.messages("error")[0])
        self.app.selectbox(key="manual_machine").set_value("W4")
        self.app.time_input(key="manual_time").set_value(time(20, 0))
        self.run_app()
        self.click("manual_confirm")
        self.assertIn("maintenance", self.messages("error")[0])
        self.assertEqual(len(self.saved().reservations.all()), 11)       # nothing was booked

    def test_form_never_offers_conflicting_times(self):
        self.start(lambda s: s.make_reservation("S003", "W1", "Cotton", at(18, 0)))
        self.go("Reservations")
        self.by_label(self.app.selectbox, "Program").set_value("Cotton")
        self.run_app()
        options = self.by_label(self.app.selectbox, "Start time").options
        self.assertNotIn("18:00", " ".join(options))         # W1 taken, W2/W3 blocked


class TestRecommendationWorkflow(AppTestCase):

    def test_recommend_and_book(self):
        self.start()
        self.login("S002")
        self.go("Smart Recommendations")
        expected = self.saved().recommend_slots("S002", "washer", "Quick Wash")["recommendations"][0]
        self.click("rec_search")
        self.assertIsNotNone(self.app.button(key="rec_book_1"))
        self.assertTrue(any("Recommended slots" in m.label for m in self.app.metric))
        self.click("rec_book_1")
        self.assertIn("confirmed", self.messages("success")[0])
        booked = [r for r in self.saved().reservations.all() if r.student_id == "S002"][-1]
        self.assertEqual((booked.start_time, booked.appliance_id), (expected["start_time"], expected["appliance_id"]))

    def test_ineligible_student_gets_an_explanation(self):
        self.start()
        self.login("S008")
        self.go("Smart Recommendations")
        self.click("rec_search")
        self.assertIn("3 of 3", self.messages("warning")[0])


class TestQueueWorkflow(AppTestCase):

    @staticmethod
    def busy_washers(system):
        system.make_reservation("S001", "W1", "Cotton", at(18, 0))      # Ayşe will not show up
        zeynep = system.make_reservation("S005", "W2", "Quick Wash", at(18, 0))
        system.start_reservation("S005", zeynep.reservation_id)

    def test_join_wait_get_assigned(self):
        self.start(self.busy_washers)
        self.login("S002")
        self.go("Waiting Queue")
        self.app.selectbox(key="queue_program_washer").set_value("Cotton")
        self.run_app()
        self.click("queue_join_washer")
        self.assertIn("position #1", self.messages("success")[0])
        self.assertTrue(any(m.label == "Your position" and m.value == "#1" for m in self.app.metric))

        self.click("sim_10")                                  # Ayşe's no-show frees W1
        self.assertIn("18:00 → 18:10", self.messages("info")[0])
        saved = self.saved()
        self.assertFalse(saved.queue.is_waiting("S002", "washer"))
        assigned = [r for r in saved.reservations.all() if r.student_id == "S002"][-1]
        self.assertEqual((assigned.appliance_id, assigned.source), ("W1", "queue"))
        self.go("Notifications")
        self.assertIn("Your turn!", self.page_text())

    def test_free_machine_is_assigned_immediately_and_leave_works(self):
        self.start(self.busy_washers)
        self.login("S003")
        self.go("Waiting Queue")
        self.click("queue_join_dryer")                         # dryers are free
        self.assertIn("assigned to you right away", self.messages("success")[0])
        self.click("queue_join_washer")
        self.click("queue_leave_washer")
        self.assertIn("You left the washer queue", self.messages("success")[0])
        self.assertFalse(self.saved().queue.is_waiting("S003", "washer"))


class TestSimulationControls(AppTestCase):

    def test_buttons_advance_time_exactly_once(self):
        self.start()
        self.click("sim_5")
        self.assertEqual(self.saved().now, at(18, 5))
        notifications = len(self.saved().notifications.to_list())
        self.run_app()                                        # plain reruns must not repeat the action
        self.run_app()
        self.assertEqual(self.saved().now, at(18, 5))
        self.assertEqual(len(self.saved().notifications.to_list()), notifications)
        self.click("sim_30")
        self.assertEqual(self.saved().now, at(18, 35))
        self.login("A001")
        self.go("Simulation Controls")
        self.click("admin_sim_10")
        self.assertEqual(self.saved().now, at(18, 45))
        self.assertTrue(self.app.dataframe)                   # event log table

    def test_no_show_is_processed_by_a_time_jump(self):
        self.start(lambda s: s.make_reservation("S001", "W1", "Cotton", at(18, 0)))
        self.click("sim_10")
        r = self.saved().reservations.get("R0012")
        self.assertEqual((r.cancel_reason, r.cancelled_at), ("No-show", at(18, 10)))
        self.assertTrue(self.saved().get_appliance("W1").is_available())

    def test_reset_from_the_sidebar(self):
        self.start(lambda s: s.make_reservation("S001", "W1", "Cotton", at(18, 0)))
        self.click("sim_30")
        self.app.checkbox(key="reset_confirm").check()
        self.run_app()
        self.click("reset_sim")
        self.assertIn("Simulation reset", self.messages("info")[0])
        saved = self.saved()
        self.assertEqual(saved.now, at(18, 0))
        self.assertEqual(len(saved.reservations.all()), 11)

    def test_state_survives_an_app_restart(self):
        self.start(lambda s: s.make_reservation("S001", "W1", "Cotton", at(18, 0)))
        self.click("sim_5")
        from ui import state
        state.forget_system()                                # simulate stopping the server
        self.start()
        self.assertIn("18:05", " ".join(m.value for m in self.app.markdown))
        self.assertIn("R0012", self.page_text())


class TestAdminActions(AppTestCase):

    def test_maintenance_and_limits(self):
        self.start()
        self.login("A001")
        self.go("Machine Management")
        self.click("maint_W1")
        self.assertTrue(self.saved().get_appliance("W1").is_under_maintenance())
        self.click("maint_W4")
        self.assertTrue(self.saved().get_appliance("W4").is_available())
        self.app.number_input(key="limit_washer").set_value(4)
        self.run_app()
        self.click("limits_save")
        self.assertEqual(self.saved().settings["weekly_limits"], {"washer": 4, "dryer": 3})

    def test_admin_cancels_a_reservation(self):
        self.start(lambda s: s.make_reservation("S001", "W1", "Cotton", at(19, 0)))
        self.login("A001")
        self.go("Reservations & Queues")
        self.app.selectbox(key="admin_cancel_select").set_value("R0012")
        self.click("admin_cancel")
        self.assertEqual(self.saved().reservations.get("R0012").cancel_reason, "Cancelled by admin")


if __name__ == "__main__":
    unittest.main()
