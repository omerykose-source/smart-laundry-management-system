"""Tests for the user hierarchy and role-based permissions."""
import unittest

from laundry import DormAdmin, LaundryError, Student, User, user_from_dict


class TestUsers(unittest.TestCase):

    def setUp(self):
        self.student = Student("S001", "Ayşe Demir", "ayse@dorm.example.edu", "101")
        self.admin = DormAdmin("A001", "Hakan Polat", "hakan@dorm.example.edu")

    def test_inheritance(self):
        self.assertIsInstance(self.student, User)
        self.assertIsInstance(self.admin, User)

    def test_overridden_roles(self):
        self.assertEqual(self.student.get_role(), "Student")
        self.assertEqual(self.admin.get_role(), "Admin")

    def test_student_permissions(self):
        self.assertTrue(self.student.can_reserve())
        self.assertTrue(self.student.can_join_queue())
        self.assertFalse(self.student.can_manage_appliances())
        self.assertFalse(self.student.can_change_settings())

    def test_admin_permissions(self):
        self.assertFalse(self.admin.can_reserve())  # inherited default, not overridden
        self.assertTrue(self.admin.can_manage_appliances())
        self.assertTrue(self.admin.can_cancel_any_reservation())

    def test_get_permissions_is_polymorphic(self):
        """get_permissions() is written once in User but gives different results."""
        self.assertEqual(self.student.get_permissions(),
                         ["Reserve appliances", "Join waiting queues"])
        self.assertIn("Change fairness settings", self.admin.get_permissions())
        self.assertNotIn("Reserve appliances", self.admin.get_permissions())

    def test_display_names(self):
        self.assertEqual(str(self.student), "Ayşe Demir (Room 101) [Student]")
        self.assertEqual(str(self.admin), "Hakan Polat [Admin]")

    def test_validation(self):
        with self.assertRaises(LaundryError):
            Student("S009", "No Email", "not-an-email", "101")
        with self.assertRaises(LaundryError):
            Student("S009", "", "x@dorm.example.edu", "101")
        with self.assertRaises(LaundryError):
            Student("S009", "No Room", "x@dorm.example.edu", "")

    def test_factory_round_trip(self):
        for original in (self.student, self.admin):
            copy = user_from_dict(original.to_dict())
            self.assertIs(type(copy), type(original))
            self.assertEqual(copy.to_dict(), original.to_dict())

    def test_unknown_role_rejected(self):
        with self.assertRaises(LaundryError):
            user_from_dict({"role": "Guest", "user_id": "G1"})


if __name__ == "__main__":
    unittest.main()
