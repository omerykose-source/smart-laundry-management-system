"""Create data/seed/usage_history.csv (synthetic, reproducible: seed 42).

Run from the smart_laundry folder:   python -m scripts.generate_sample_data
Running it again produces exactly the same file. Use "Reset simulation" (or
delete data/usage_history.csv) to copy the new file into the live data folder.
"""
from pathlib import Path

from laundry.history_generator import generate_usage_history

SEED_FILE = Path(__file__).resolve().parent.parent / "data" / "seed" / "usage_history.csv"


def main():
    frame = generate_usage_history()
    frame.to_csv(SEED_FILE, index=False)
    print(f"Wrote {len(frame)} rows to {SEED_FILE}")
    print(f"Period: {frame['date'].min()} to {frame['date'].max()}")
    print("\nAverage occupancy % by day (washers):")
    washers = frame[frame["appliance_type"] == "washer"]
    print(washers.groupby("day_of_week", sort=False)["occupancy_pct"].mean().round(1).to_string())


if __name__ == "__main__":
    main()
