"""Step 7 GUI tests (headless AppTest): one-click demo, the complete live demo
through the real buttons, two tabs sharing one system, remembered form choices,
deep links and the event log."""
import unittest

from streamlit.testing.v1 import AppTest

from helpers import at
from test_ui_app import APP_FILE, AppTestCase


class TestDemoScenarioButton(AppTestCase):

    def test_needs_confirmation_then_loads(self):
        self.start()
        self.assertTrue(self.app.button(key="load_demo").disabled)
        self.app.checkbox(key="reset_confirm").check()
        self.run_app()
        self.assertFalse(self.app.button(key="load_demo").disabled)
        self.click("load_demo")
        self.assertIn("Demo scenario loaded", self.messages("info")[0])
        saved = self.saved()
        self.assertEqual(saved.get_appliance("W1").status, "Reserved")
        self.assertTrue(saved.queue.is_waiting("S003", "washer"))
        self.assertFalse(self.app.checkbox(key="reset_confirm").value)   # box unticked again


class TestCompleteLiveDemo(AppTestCase):
    """The presentation, click by click (see laundry/demo_scenario.py DEMO_SCRIPT)."""

    def metric(self, label):
        return next(m.value for m in self.app.metric if m.label == label)

    def test_live_demo(self):
        self.start(lambda s: s.load_demo_scenario())

        # 1-2. Ayşe logs in: no free washer, two free dryers
        self.assertEqual(self.metric("Free washers"), "0 / 4")
        self.assertEqual(self.metric("Free dryers"), "2 / 3")

        # 3. successful reservation: Cotton, today 18:45, Washer 3
        self.go("Reservations")
        self.app.selectbox(key="book_program_washer").set_value("Cotton")
        self.run_app()
        self.by_label(self.app.selectbox, "Start time").set_value(at(18, 45))
        self.run_app()
        self.assertEqual(self.by_label(self.app.selectbox, "Machine").value, "W3")
        self.click("book_confirm")
        self.assertIn("Washer 3", self.messages("success")[0])

        # 4. Selin is refused by the weekly limit
        self.login("S008")
        self.click("book_confirm")
        self.assertIn("3 of 3", self.messages("error")[0])

        # 5. Mehmet joins the washer queue
        self.login("S002")
        self.go("Waiting Queue")
        self.click("queue_join_washer")
        self.assertIn("position #2", self.messages("success")[0])

        # 6-8. +10 min: Emre's no-show, Washer 1 assigned to Elif
        self.click("sim_10")
        info = self.messages("info")[0]
        self.assertIn("18:00 → 18:10", info)
        self.assertIn("No-show", info)
        self.assertIn("Your turn!", info)
        elif_res = [r for r in self.saved().reservations.all() if r.student_id == "S003"][-1]
        self.assertEqual((elif_res.appliance_id, elif_res.source), ("W1", "queue"))

        # 9. Elif starts the cycle, +30 min completes it
        self.login("S003")
        self.go("Dashboard")
        self.click(f"dash_start_{elif_res.reservation_id}")
        self.assertTrue(self.saved().get_appliance("W1").is_in_use())
        self.click("sim_30")
        saved = self.saved()
        self.assertEqual(saved.reservations.get(elif_res.reservation_id).status, "Completed")
        self.assertEqual(saved.now, at(18, 40))

        # 10. Deniz asks for quiet times
        self.login("S007")
        self.go("Smart Recommendations")
        self.app.selectbox(key="rec_program_washer").set_value("Cotton")
        self.run_app()
        self.click("rec_search")
        self.assertIsNotNone(self.app.button(key="rec_book_1"))
        self.assertTrue(any(m.label == "Recommended slots (average)" for m in self.app.metric))

        # 11. the administrator
        self.login("A001")
        self.go("Overview")
        self.assertEqual(self.metric("No-shows this week"), "2")
        self.go("Analytics")
        self.assertEqual(len(self.app.tabs), 4)


class TestTwoTabs(AppTestCase):

    def test_tabs_share_one_system_and_stale_clicks_are_safe(self):
        self.start(lambda s: s.make_reservation("S001", "W1", "Cotton", at(19, 0)))
        tab_a = self.app
        tab_b = AppTest.from_file(str(APP_FILE), default_timeout=60)
        tab_b.session_state["language"] = "en"
        tab_b.run()

        tab_a.button(key="dash_cancel_R0012").click().run()          # tab A cancels ...
        self.assertIn("cancelled", tab_a.success[0].value)
        tab_b.button(key="dash_cancel_R0012").click().run()          # ... tab B still shows the button
        # The rerun no longer draws that button, so the stale click is simply ignored:
        self.assertEqual([e.value for e in tab_b.exception], [])
        self.assertEqual(len(tab_b.success), 0)                      # nothing happened twice
        self.assertIn("no upcoming or running reservations", " ".join(i.value for i in tab_b.info))
        cancelled = [r for r in self.saved().reservations.all() if r.reservation_id == "R0012"]
        self.assertEqual([r.cancel_reason for r in cancelled], ["Cancelled by student"])

        tab_a.button(key="sim_5").click().run()                       # time is shared too
        tab_b.run()
        self.assertIn("18:05", " ".join(m.value for m in tab_b.markdown))


class TestRememberedChoicesAndDeepLinks(AppTestCase):

    def test_form_choices_survive_a_page_change(self):
        self.start()
        self.go("Reservations")
        self.app.selectbox(key="book_program_washer").set_value("Eco")
        self.app.checkbox(key="book_heavy").check()
        self.run_app()
        self.go("Dashboard")
        self.go("Reservations")
        self.assertEqual(self.app.selectbox(key="book_program_washer").value, "Eco")
        self.assertTrue(self.app.checkbox(key="book_heavy").value)
        self.go("Smart Recommendations")
        self.app.select_slider(key="rec_hours").set_value(48)
        self.run_app()
        self.go("Dashboard")
        self.go("Smart Recommendations")
        self.assertEqual(self.app.select_slider(key="rec_hours").value, 48)

    def test_deep_link_selects_account_and_page(self):
        self.app = AppTest.from_file(str(APP_FILE), default_timeout=60)
        self.app.query_params["user"] = "A001"
        self.app.query_params["page"] = "analytics"
        self.run_app()
        self.assertIn("Analytics", self.app.radio(key="page_admin").value)


class TestEventLogInTheGui(AppTestCase):

    def test_jump_is_listed_in_message_sidebar_and_admin_page(self):
        self.start(lambda s: s.make_reservation("S001", "W1", "Cotton", at(18, 0)))
        self.click("sim_10")
        self.assertIn("Clock advanced 10 min", self.messages("info")[0])
        self.assertTrue(any("Clock advanced 10 min" in e.label for e in self.app.expander))
        self.login("A001")
        self.go("Simulation Controls")
        self.assertTrue(any("Clock advanced 10 min" in e.label for e in self.app.expander))

    def test_event_log_survives_a_restart(self):
        self.start()
        self.click("sim_5")
        from ui import state
        state.forget_system()
        self.start()
        self.assertTrue(any("Clock advanced 5 min" in e.label for e in self.app.expander))


if __name__ == "__main__":
    unittest.main()
