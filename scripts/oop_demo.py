"""Step 3 demo: shows inheritance, overriding and polymorphism on the real data.

Run from the smart_laundry folder:   python -m scripts.oop_demo
"""
from pathlib import Path

from laundry import DataStorage

PROJECT_DIR = Path(__file__).resolve().parent.parent


def main():
    storage = DataStorage(PROJECT_DIR / "data")
    settings = storage.load_settings()
    clock = storage.load_clock(settings)
    appliances = storage.load_appliances()
    users = storage.load_users()
    reservations = storage.load_reservations()

    print(f"Simulated time: {clock}\n")

    print("APPLIANCES  (same method call -> different subclass behaviour)")
    for appliance in appliances.values():
        # Polymorphism: we never check whether this is a washer or a dryer.
        durations = ", ".join(f"{p} {appliance.calculate_cycle_duration(p)} min"
                              for p in appliance.get_programs())
        print(f"  {type(appliance).__name__:<15} {appliance.name:<9} "
              f"{appliance.status:<18} {appliance.get_description()}")
        print(f"  {'':<15} programs: {durations}")

    print("\nUSERS  (permissions come from overridden can_...() methods)")
    for user in users.values():
        print(f"  {str(user):<40} -> {', '.join(user.get_permissions())}")

    print("\nTHIS WEEK'S USES COUNTED TOWARD THE LIMIT (from reservation records)")
    week_start = clock.week_start()
    for user in users.values():
        if user.get_role() != "Student":
            continue
        counts = {}
        for appliance_type in ("washer", "dryer"):
            counts[appliance_type] = sum(
                1 for r in reservations
                if r.student_id == user.user_id and r.appliance_type == appliance_type
                and r.start_time >= week_start and r.counts_toward_weekly_limit())
        limits = settings["weekly_limits"]
        print(f"  {user.name:<15} washer {counts['washer']}/{limits['washer']}   "
              f"dryer {counts['dryer']}/{limits['dryer']}")


if __name__ == "__main__":
    main()
