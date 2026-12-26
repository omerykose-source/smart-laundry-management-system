"""The 8-step live-demo scenario from the project brief, run automatically.

If this test passes, the live demo scenario works.
"""
import unittest

from helpers import SystemTestCase, at
from laundry import ApplianceStatus, CancelReason, ReservationStatus


class TestDemoScenario(SystemTestCase):

    def test_full_demo(self):
        s = self.system
        # Preparation: Zeynep is using W2, W3 is running, W4 is in maintenance.
        zeynep = s.make_reservation("S005", "W2", "Quick Wash", at(18, 0))
        s.start_reservation("S005", zeynep.reservation_id)

        # 1. Student A (Ayşe) reserves Washing Machine 1.
        ayse = s.make_reservation("S001", "W1", "Cotton", at(18, 0))
        self.assertEqual(s.get_appliance("W1").status, ApplianceStatus.RESERVED)

        # 2. Student B (Mehmet) joins the waiting queue.
        s.join_queue("S002", "washer", "Cotton")
        self.assertEqual(s.queue.position("S002", "washer"), 1)

        # 3.+4. Ayşe does not start; we advance the clock by 10 minutes.
        s.advance_time(10)

        # 5. The missed reservation is cancelled, W1 is offered to Mehmet.
        self.assertEqual(ayse.status, ReservationStatus.CANCELLED)
        self.assertEqual(ayse.cancel_reason, CancelReason.NO_SHOW)
        mehmet = self.queue_reservation_of("S002")
        self.assertEqual(mehmet.appliance_id, "W1")
        self.assertFalse(s.queue.is_waiting("S002", "washer"))

        # 6. Mehmet starts his washing cycle.
        s.start_reservation("S002", mehmet.reservation_id)
        self.assertEqual(s.get_appliance("W1").status, ApplianceStatus.IN_USE)

        # 7. We advance the clock until the cycle finishes (60 min Cotton).
        s.advance_time(30)
        self.assertEqual(s.get_appliance("W1").status, ApplianceStatus.IN_USE)
        s.advance_time(30)

        # 8. The machine becomes available again.
        self.assertEqual(s.now, at(19, 10))
        self.assertEqual(mehmet.status, ReservationStatus.COMPLETED)
        self.assertTrue(s.get_appliance("W1").is_available())
        self.assertEqual(s.usage_summary("S001")["washer"]["used"], 1)   # no-show counted
        self.assertEqual(s.usage_summary("S002")["washer"]["used"], 1)


if __name__ == "__main__":
    unittest.main()
