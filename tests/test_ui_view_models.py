"""Tests for the GUI helper layer (ui/view_models.py and ui/charts.py) - no browser needed."""
import sys
import unittest
from datetime import timedelta
from pathlib import Path

import plotly.graph_objects as go

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # make `ui` importable

from helpers import SystemTestCase, at  # noqa: E402
from ui import charts, i18n  # noqa: E402

i18n.use_language("en")   # outside Streamlit: these tests check the English texts
from ui.view_models import (appliance_card, event_log_entry, format_minutes,  # noqa: E402
                            my_queue_status, program_options, reservation_actions,
                            reservation_rows, start_time_options, status_counts)


class TestCards(SystemTestCase):

    def test_status_colours_and_privacy(self):
        student, admin = self.system.get_user("S001"), self.system.get_user("A001")
        w3 = self.system.get_appliance("W3")
        card = appliance_card(self.system, w3, student)
        self.assertEqual((card["status"], card["color"]), ("In Use", "#c2410c"))           # orange
        self.assertEqual(card["detail"], "Another student · Cotton · ready at 18:22 (22 min left)")
        self.assertIn("Deniz Aydın", appliance_card(self.system, w3, admin)["detail"])   # admin sees names
        w4 = appliance_card(self.system, self.system.get_appliance("W4"), student)
        self.assertEqual((w4["status"], w4["color"], w4["detail"]), ("Under Maintenance", "#b91c1c", "Out of service"))
        w2 = appliance_card(self.system, self.system.get_appliance("W2"), student)
        self.assertEqual((w2["color"], w2["next_booking"]), ("#15803d", "Next booking: Today 19:00"))

    def test_own_reservation_is_highlighted(self):
        self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        card = appliance_card(self.system, self.system.get_appliance("W1"), self.system.get_user("S001"))
        self.assertEqual((card["status"], card["color"]), ("Reserved", "#1d4ed8"))          # blue
        self.assertTrue(card["is_mine"])
        self.assertTrue(card["detail"].startswith("You · starts 18:00 · must start by 18:10"))

    def test_status_counts(self):
        self.assertEqual(status_counts(self.system),
                         {"Available": 5, "Reserved": 0, "In Use": 1, "Under Maintenance": 1})


class TestBookingOptions(SystemTestCase):

    def test_program_options(self):
        washer = dict(program_options(self.system, "washer"))
        self.assertEqual(washer["Cotton"], "Cotton · 60 min")
        self.assertEqual(dict(program_options(self.system, "washer", heavy_load=True))["Cotton"], "Cotton · 70 min")
        self.assertEqual(dict(program_options(self.system, "dryer"))["Normal Heat"], "Normal Heat · 50-55 min")

    def test_start_times_today(self):
        options = start_time_options(self.system, "washer", "Cotton", False, at(0, 0).date())
        by_start = {o["start_time"]: [m["appliance_id"] for m in o["machines"]] for o in options}
        self.assertEqual(by_start[at(18, 0)], ["W1"])            # W2 blocked by R0009, W3 running
        self.assertEqual(by_start[at(18, 30)], ["W1", "W3"])
        self.assertFalse(any("W4" in ids for ids in by_start.values()))
        self.assertEqual(max(by_start), at(22, 45))               # 22:45 + 60 + 10 <= 24:00
        for start in by_start:
            self.assertGreaterEqual(start, self.system.now)

    def test_start_times_tomorrow_begin_at_opening(self):
        options = start_time_options(self.system, "washer", "Cotton", False, at(0, 0, day=10).date())
        self.assertEqual(options[0]["start_time"], at(7, 0, day=10))

    def test_no_options_for_a_past_day(self):
        self.assertEqual(start_time_options(self.system, "washer", "Cotton", False, at(0, 0, day=8).date()), [])


class TestReservationHelpers(SystemTestCase):

    def test_actions_follow_the_life_cycle(self):
        r = self.system.make_reservation("S001", "W1", "Cotton", at(18, 30))
        info = reservation_actions(self.system, r)
        self.assertEqual((info["can_start"], info["can_cancel"]), (False, True))
        self.assertEqual(info["hint"], "Start window: 18:30-18:40")
        self.system.advance_time(30)
        self.assertTrue(reservation_actions(self.system, r)["can_start"])
        self.system.start_reservation("S001", r.reservation_id)
        self.system.advance_time(15)
        info = reservation_actions(self.system, r)
        self.assertEqual((info["can_start"], info["can_cancel"]), (False, False))
        self.assertAlmostEqual(info["progress"], 0.25)

    def test_rows_and_queue_status(self):
        rows = reservation_rows(self.system, self.system.reservations.all(), include_student=True)
        self.assertEqual(len(rows), 11)
        self.assertIn("Cancelled (No-show)", {row["Status"] for row in rows})
        self.occupy_free_washers()
        self.system.join_queue("S002", "washer", "Cotton")
        self.assertEqual(my_queue_status(self.system, "S002", "washer")["position"], 1)
        self.assertIsNone(my_queue_status(self.system, "S003", "washer"))

    def test_event_log_entry(self):
        self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        before = self.system.now
        entry = event_log_entry(self.system, before, 10, self.system.advance_time(10))
        self.assertEqual((entry["from"], entry["to"], entry["minutes"]), (at(18, 0), at(18, 10), 10))
        self.assertEqual({e["to"] for e in entry["events"]}, {"Ayşe Demir", "Hakan Polat"})

    def test_format_minutes(self):
        self.assertEqual([format_minutes(m) for m in (0, 45, 60, 75, None)],
                         ["0 min", "45 min", "1 h", "1 h 15 min", "-"])


class TestCharts(SystemTestCase):
    """Every chart builder works on the real report tables."""

    def test_all_charts_build(self):
        self.use_shared_predictor()
        reports, predictor = self.system.reports, self.system.predictor
        forecast = predictor.forecast_table()
        figures = [
            charts.utilization_by_machine(reports.machine_utilization()),
            charts.waiting_times(reports.waiting_time_statistics()),
            charts.no_shows(reports.no_show_statistics()),
            charts.student_usage(reports.weekly_usage_by_student(), {"washer": 3, "dryer": 3}),
            charts.simulation_hourly_usage(reports.simulation_hourly_usage()),
            charts.historical_hourly_demand(reports.historical_hourly_profile()),
            charts.weekday_distribution(reports.historical_weekly_distribution()),
            charts.demand_heatmap(forecast, "washer"),
            charts.predicted_day_profile(forecast, "dryer", "Sunday"),
            charts.capacity_outlook(reports.available_capacity(24), "washer"),
            charts.model_mae(predictor.evaluation["results"], predictor.selected_model_name),
            charts.mae_by_day(predictor.evaluation["mae_by_day"]),
        ]
        recs = self.system.recommend_slots("S002", "washer", "Cotton")["recommendations"]
        figures.append(charts.recommendation_timeline(reports.available_capacity(24), "washer", recs))
        for figure in figures:
            self.assertIsInstance(figure, go.Figure)
            self.assertTrue(figure.data)

    def test_heatmap_shape(self):
        self.use_shared_predictor()
        figure = charts.demand_heatmap(self.system.predictor.forecast_table(), "washer")
        self.assertEqual(len(figure.data[0].z), 7)          # weekdays
        self.assertEqual(len(figure.data[0].z[0]), 17)      # opening hours


if __name__ == "__main__":
    unittest.main()
