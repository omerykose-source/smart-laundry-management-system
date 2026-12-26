"""User class hierarchy.

    User            (base class: identity + "deny everything" permissions)
    ├── Student     (may reserve machines and join queues)
    └── DormAdmin   (may manage machines, settings and all reservations)

How permissions work
--------------------
The base class defines permission methods such as can_reserve() that all
return False. Each subclass OVERRIDES only the methods for things it is
allowed to do. The rest of the program simply asks `user.can_reserve()`,
which is polymorphism: no `if role == "Student"` checks are needed anywhere.

Design note: weekly usage counts and no-show counts are NOT stored inside the
Student object. They are calculated from the reservation records, so there is
only one "source of truth" and the numbers can never get out of sync.
"""
from .exceptions import LaundryError


class User:
    """Base class for everyone who can log in."""

    def __init__(self, user_id, name, email):
        user_id, name, email = str(user_id).strip(), str(name).strip(), str(email).strip()
        if not user_id:
            raise LaundryError("User ID cannot be empty.")
        if not name:
            raise LaundryError("Name cannot be empty.")
        if "@" not in email or "." not in email.split("@")[-1]:
            raise LaundryError(f"Invalid email address: {email!r}.")
        self._user_id = user_id
        self._name = name
        self._email = email

    @property
    def user_id(self):
        return self._user_id

    @property
    def name(self):
        return self._name

    @property
    def email(self):
        return self._email

    # ----- methods that subclasses override -----------------------------
    def get_role(self):
        return "User"

    def can_reserve(self):
        return False

    def can_join_queue(self):
        return False

    def can_manage_appliances(self):
        return False

    def can_change_settings(self):
        return False

    def can_cancel_any_reservation(self):
        return False

    def get_display_name(self):
        return self._name

    # ----- methods shared by everyone -------------------------------------
    def get_permissions(self):
        """Human-readable permission list.

        This method is written ONCE, in the base class, but gives different
        results for Students and Admins because it calls the overridden
        can_...() methods (polymorphism through `self`).
        """
        checks = [
            ("Reserve appliances", self.can_reserve()),
            ("Join waiting queues", self.can_join_queue()),
            ("Manage appliances / maintenance", self.can_manage_appliances()),
            ("Change fairness settings", self.can_change_settings()),
            ("Cancel any reservation", self.can_cancel_any_reservation()),
        ]
        return [label for label, allowed in checks if allowed]

    def to_dict(self):
        return {"user_id": self._user_id, "role": self.get_role(),
                "name": self._name, "email": self._email}

    def __str__(self):
        return f"{self.get_display_name()} [{self.get_role()}]"

    def __repr__(self):
        return f"{type(self).__name__}(id={self._user_id!r})"


class Student(User):
    """A dormitory resident who uses the laundry room."""

    def __init__(self, user_id, name, email, room_number):
        super().__init__(user_id, name, email)
        room_number = str(room_number).strip()
        if not room_number:
            raise LaundryError("Room number cannot be empty.")
        self._room_number = room_number

    @property
    def room_number(self):
        return self._room_number

    # ----- overrides -----
    def get_role(self):
        return "Student"

    def can_reserve(self):
        return True

    def can_join_queue(self):
        return True

    def get_display_name(self):
        return f"{self._name} (Room {self._room_number})"

    def to_dict(self):
        data = super().to_dict()
        data["room_number"] = self._room_number
        return data

    @classmethod
    def from_dict(cls, data):
        return cls(data["user_id"], data["name"], data["email"], data["room_number"])


class DormAdmin(User):
    """Dormitory staff member who supervises the laundry room.

    Admins do not reserve machines themselves (can_reserve stays False,
    inherited from User); they manage the system instead.
    """

    def __init__(self, user_id, name, email, office="Dormitory Office"):
        super().__init__(user_id, name, email)
        self._office = str(office).strip() or "Dormitory Office"

    @property
    def office(self):
        return self._office

    # ----- overrides -----
    def get_role(self):
        return "Admin"

    def can_manage_appliances(self):
        return True

    def can_change_settings(self):
        return True

    def can_cancel_any_reservation(self):
        return True

    def to_dict(self):
        data = super().to_dict()
        data["office"] = self._office
        return data

    @classmethod
    def from_dict(cls, data):
        return cls(data["user_id"], data["name"], data["email"], data.get("office", "Dormitory Office"))


# Maps the "role" text stored in users.json to the right Python class.
USER_CLASSES = {"Student": Student, "Admin": DormAdmin}


def user_from_dict(data):
    """Factory function: build the correct subclass object from saved JSON data."""
    user_class = USER_CLASSES.get(data.get("role"))
    if user_class is None:
        raise LaundryError(f"Unknown user role: {data.get('role')!r}.")
    return user_class.from_dict(data)
