"""Step 5 demo: AI prediction, model comparison, recommendations and reports.

Works on a TEMPORARY copy of data/seed/ (the real data/ folder is untouched).
Run from the smart_laundry folder:   python -m scripts.demo_step5
"""
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import pandas as pd

from laundry import LaundryError, LaundrySystem, crowding_level

SEED_DIR = Path(__file__).resolve().parent.parent / "data" / "seed"
sys.stdout.reconfigure(encoding="utf-8")
pd.set_option("display.width", 120)


def title(text):
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def main():
    temp_dir = Path(tempfile.mkdtemp())
    try:
        system = LaundrySystem(temp_dir / "data", seed_dir=SEED_DIR)
        predictor = system.predictor   # trained on first use

        title("1. HISTORICAL DATA (synthetic, separate from the live simulation)")
        start, end = system.usage_history.date_range()
        print(f"{len(system.usage_history)} hourly records, {system.usage_history.number_of_weeks()} weeks: "
              f"{start:%d %b %Y} - {end:%d %b %Y}")

        title("2. MODEL COMPARISON (chronological split: train older weeks, test last 2)")
        evaluation = predictor.evaluation
        tr, te = evaluation["train_period"], evaluation["test_period"]
        print(f"Train: {tr[0]:%d %b} - {tr[1]:%d %b} ({evaluation['train_weeks']} weeks)   "
              f"Test: {te[0]:%d %b} - {te[1]:%d %b} ({evaluation['test_weeks']} weeks)\n")
        print(pd.DataFrame(evaluation["results"]).to_string(index=False))
        print("\nMAE by day of the week (percentage points):")
        print(evaluation["mae_by_day"].to_string())
        print(f"\nSELECTED: {predictor.selected_model_name}\nREASON:   {predictor.selection_reason}")

        title("3. SAMPLE PREDICTIONS (selected model)")
        samples = [("Mon", datetime(2026, 12, 7, 20)), ("Tue", datetime(2026, 12, 8, 10)),
                   ("Wed", datetime(2026, 12, 9, 7)), ("Wed", datetime(2026, 12, 9, 19)),
                   ("Fri", datetime(2026, 12, 11, 20)), ("Sat", datetime(2026, 12, 12, 9)),
                   ("Sun", datetime(2026, 12, 13, 13))]
        print(f"{'When':<12}{'Washers':>16}{'Dryers':>22}")
        for day, moment in samples:
            w = predictor.predict_occupancy("washer", moment)
            d = predictor.predict_occupancy("dryer", moment)
            print(f"{day} {moment:%H:%M}   {w:5.1f} % {crowding_level(w):<9}  {d:5.1f} % {crowding_level(d)}")
        print("\nTop 5 predicted washer peak hours:")
        print(system.reports.predicted_peak_hours(5).query("appliance_type == 'washer'")
              [["day_name", "hour", "predicted_occupancy_pct", "crowding_level"]].to_string(index=False))

        title(f"4. RECOMMENDATIONS for Mehmet (washer, Cotton) at {system.now:%a %d %b %H:%M}")
        result = system.recommend_slots("S002", "washer", "Cotton")
        for i, r in enumerate(result["recommendations"], start=1):
            print(f"  {i}. {r['start_time']:%a %d %b %H:%M}-{r['end_time']:%H:%M}  {r['appliance_name']:<9} "
                  f"predicted {r['predicted_occupancy_pct']:5.1f} %  {r['crowding_level']:<8} "
                  f"({r['free_machines']} washer(s) free)")
        c = result["comparison"]
        print(f"\n  Off-peak vs peak (predicted occupancy during the cycle):")
        print(f"    first free slot     {c['first_available_start']:%a %H:%M}  {c['first_available_pct']:5.1f} %")
        print(f"    busiest free slot   {c['busiest_available_start']:%a %H:%M}  {c['busiest_available_pct']:5.1f} %")
        print(f"    recommended (avg)              {c['recommended_avg_pct']:5.1f} %")
        print(f"    ({c['note']})")

        title("5. FAIRNESS: recommendations follow the same rules as bookings")
        for student_id, appliance_type, program in (("S008", "washer", "Cotton"),
                                                     ("S004", "washer", "Cotton"),
                                                     ("S008", "dryer", "Normal Heat")):
            name = system.get_user(student_id).name
            try:
                recs = system.recommend_slots(student_id, appliance_type, program)["recommendations"]
                print(f"  {name}, {appliance_type}: {len(recs)} slots, first at "
                      f"{recs[0]['start_time']:%a %H:%M} ({recs[0]['crowding_level']})")
            except LaundryError as error:
                print(f"  {name}, {appliance_type}: REFUSED - {error}")

        title("6. BOOK THE TOP RECOMMENDATION through the normal booking process")
        top = result["recommendations"][0]
        reservation = system.make_reservation("S002", top["appliance_id"], "Cotton", top["start_time"])
        print(f"  Booked {reservation.reservation_id}: {top['appliance_name']} {reservation.start_time:%a %H:%M}"
              f"-{reservation.end_time:%H:%M}")
        try:
            system.recommend_slots("S002", "washer", "Cotton")
        except LaundryError as error:
            print(f"  Asking again: REFUSED - {error}")

        title("7. REPORTS (each table says where its data comes from)")
        reports = system.reports
        print(reports.utilization_by_type()[["appliance_type", "busy_minutes", "open_minutes",
                                             "utilization_pct", "data_source"]].to_string(index=False))
        print()
        print(reports.no_show_statistics()[["appliance_type", "reservations_due", "no_shows",
                                            "no_show_rate_pct", "data_source"]].to_string(index=False))
        print()
        print(reports.historical_weekly_distribution().query("appliance_type == 'washer'")
              [["day_name", "avg_machine_hours", "data_source"]].to_string(index=False))
        print()
        print(reports.capacity_by_period(24).to_string(index=False))
        print("\nKPI summary:", reports.summary())
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
