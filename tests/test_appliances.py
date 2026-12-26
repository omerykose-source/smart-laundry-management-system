"""Tests for the appliance hierarchy (inheritance, overriding, polymorphism)."""
import unittest

from laundry import (ApplianceStatus, DryerMachine, LaundryAppliance, LaundryError,
                     WashingMachine, appliance_from_dict)


class TestInheritanceAndOverriding(unittest.TestCase):

    def setUp(self):
        self.washer = WashingMachine("W1", "Washer 1")
        self.dryer = DryerMachine("D1", "Dryer 1", sensor_dry=True)
        self.timer_dryer = DryerMachine("D3", "Dryer 3", sensor_dry=False)

    def test_subclasses_inherit_from_base(self):
        self.assertIsInstance(self.washer, LaundryAppliance)
        self.assertIsInstance(self.dryer, LaundryAppliance)
        self.assertEqual(self.washer.appliance_type, "washer")
        self.assertEqual(self.dryer.appliance_type, "dryer")

    def test_base_class_cannot_calculate_duration(self):
        generic = LaundryAppliance("X1", "Generic", capacity_kg=5)
        with self.assertRaises(NotImplementedError):
            generic.calculate_cycle_duration("Anything")

    def test_washer_duration_is_additive(self):
        self.assertEqual(self.washer.calculate_cycle_duration("Cotton"), 60)
        self.assertEqual(self.washer.calculate_cycle_duration("Cotton", heavy_load=True), 70)
        self.assertEqual(self.washer.calculate_cycle_duration("Quick Wash"), 30)

    def test_dryer_duration_is_multiplicative_and_rounded_up(self):
        # 55 * 0.9 = 49.5  -> 50
        self.assertEqual(self.dryer.calculate_cycle_duration("Normal Heat"), 50)
        # 55 * 1.25 * 0.9 = 61.875 -> 65
        self.assertEqual(self.dryer.calculate_cycle_duration("Normal Heat", heavy_load=True), 65)
        # no sensor: 55 -> 55, heavy 68.75 -> 70
        self.assertEqual(self.timer_dryer.calculate_cycle_duration("Normal Heat"), 55)
        self.assertEqual(self.timer_dryer.calculate_cycle_duration("Normal Heat", heavy_load=True), 70)

    def test_polymorphism_same_call_different_behaviour(self):
        """One loop, no type checks - each object uses its own overridden method."""
        machines = [self.washer, self.dryer]
        durations = [m.calculate_cycle_duration(m.get_programs()[0]) for m in machines]
        self.assertEqual(durations, [30, 45])  # Quick Wash / High Heat (45*0.9=40.5 -> 45)

    def test_programs_differ_per_subclass(self):
        self.assertIn("Cotton", self.washer.get_programs())
        self.assertIn("Low Heat", self.dryer.get_programs())
        self.assertNotIn("Cotton", self.dryer.get_programs())

    def test_invalid_program_is_rejected(self):
        with self.assertRaises(LaundryError):
            self.washer.calculate_cycle_duration("High Heat")

    def test_description_extends_parent_text(self):
        self.assertEqual(self.washer.get_description(), "Washing Machine · 8 kg · 1200 rpm")
        self.assertEqual(self.dryer.get_description(), "Dryer · 7 kg · sensor dry")


class TestStatusTransitions(unittest.TestCase):

    def setUp(self):
        self.washer = WashingMachine("W1", "Washer 1")

    def test_normal_life_cycle(self):
        self.assertTrue(self.washer.is_available())
        self.washer.mark_reserved("R1")
        self.assertEqual(self.washer.status, ApplianceStatus.RESERVED)
        self.washer.start_cycle("R1")
        self.assertTrue(self.washer.is_in_use())
        self.assertEqual(self.washer.current_reservation_id, "R1")
        self.washer.finish_cycle()
        self.assertTrue(self.washer.is_available())
        self.assertIsNone(self.washer.current_reservation_id)

    def test_release_after_no_show(self):
        self.washer.mark_reserved("R1")
        self.washer.release()
        self.assertTrue(self.washer.is_available())

    def test_cannot_start_machine_reserved_for_someone_else(self):
        self.washer.mark_reserved("R1")
        with self.assertRaises(LaundryError):
            self.washer.start_cycle("R2")

    def test_cannot_start_twice_or_finish_idle_machine(self):
        self.washer.start_cycle("R1")
        with self.assertRaises(LaundryError):
            self.washer.start_cycle("R2")
        self.washer.finish_cycle()
        with self.assertRaises(LaundryError):
            self.washer.finish_cycle()

    def test_maintenance_rules(self):
        self.washer.set_maintenance(True)
        self.assertTrue(self.washer.is_under_maintenance())
        with self.assertRaises(LaundryError):
            self.washer.start_cycle("R1")
        with self.assertRaises(LaundryError):
            self.washer.mark_reserved("R1")
        self.washer.set_maintenance(False)
        self.assertTrue(self.washer.is_available())

    def test_cannot_set_maintenance_while_running(self):
        self.washer.start_cycle("R1")
        with self.assertRaises(LaundryError):
            self.washer.set_maintenance(True)

    def test_status_cannot_be_assigned_directly(self):
        with self.assertRaises(AttributeError):
            self.washer.status = ApplianceStatus.IN_USE  # read-only property

    def test_invalid_constructor_values(self):
        with self.assertRaises(LaundryError):
            WashingMachine("", "No ID")
        with self.assertRaises(LaundryError):
            WashingMachine("W9", "Bad", capacity_kg=0)
        with self.assertRaises(LaundryError):
            WashingMachine("W9", "Bad", status="Broken")


class TestSaveLoad(unittest.TestCase):

    def test_factory_rebuilds_correct_subclass(self):
        originals = [WashingMachine("W1", "Washer 1", spin_speed_rpm=1400),
                     DryerMachine("D1", "Dryer 1", sensor_dry=False)]
        for original in originals:
            copy = appliance_from_dict(original.to_dict())
            self.assertIs(type(copy), type(original))
            self.assertEqual(copy.to_dict(), original.to_dict())

    def test_unknown_type_rejected(self):
        with self.assertRaises(LaundryError):
            appliance_from_dict({"type": "ironing_board", "appliance_id": "I1"})


if __name__ == "__main__":
    unittest.main()
