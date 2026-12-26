"""Shared helpers for the Step 4 tests.

Every test gets a fresh LaundrySystem working in a TEMPORARY folder,
created from data/seed/, so tests never touch the real data/ folder.

Seed situation at the start (Wednesday 09 Dec 2026, 18:00):
    W1  Available
    W2  Available   (Can / S004 has R0009 at 19:00, Delicate 40 min)
    W3  In Use      (Deniz / S007, R0008, finishes at 18:22)
    W4  Under Maintenance
    D1, D2, D3  Available
    Selin (S008) has already used 3/3 washer uses this week.
"""
import functools
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from laundry import LaundrySystem, PeakHourPredictor, UsageHistory

SEED_DIR = Path(__file__).resolve().parent.parent / "data" / "seed"


@functools.lru_cache(maxsize=1)
def trained_predictor():
    """Train ONE predictor on the seed history and reuse it (training takes ~1 s).

    Sharing is safe: the historical data never changes during the tests.
    """
    return PeakHourPredictor(UsageHistory.load(SEED_DIR / "usage_history.csv")).train()


def at(hour, minute, day=9):
    """A moment in the demo week, e.g. at(18, 30) = Wed 09 Dec 2026 18:30."""
    return datetime(2026, 12, day, hour, minute)


class SystemTestCase(unittest.TestCase):

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.data_dir = self.temp_dir / "data"
        self.system = LaundrySystem(self.data_dir, seed_dir=SEED_DIR)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def use_shared_predictor(self):
        """Give the system the already-trained predictor (keeps the tests fast)."""
        self.system._predictor = trained_predictor()

    def restart(self):
        """Simulate closing and reopening the application."""
        return LaundrySystem(self.data_dir, seed_dir=SEED_DIR)

    def occupy_free_washers(self):
        """Ayşe holds W1 (does not start) and Zeynep runs W2 until 18:30.

        Afterwards no washer is free until W3 finishes at 18:22.
        """
        self.ayse_res = self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        self.zeynep_res = self.system.make_reservation("S005", "W2", "Quick Wash", at(18, 0))
        self.system.start_reservation("S005", self.zeynep_res.reservation_id)

    def messages_for(self, user_id):
        return [n.message for n in self.system.notifications.for_user(user_id)]

    def queue_reservation_of(self, student_id):
        found = [r for r in self.system.reservations.all()
                 if r.student_id == student_id and r.source == "queue"]
        return found[-1] if found else None
