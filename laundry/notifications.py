"""Notifications: short messages shown to students and admins in the GUI.

Examples: "Your laundry in Washer 1 is ready!", "Your turn! Washer 2 has been
assigned to you from the queue", "Reservation R0012 was cancelled (no-show)".
Every message is stamped with the SIMULATED time, never the real time.
"""
from .clock import format_time, parse_time
from .exceptions import LaundryError
from .messages import MESSAGES, Message


class Notification:
    """One message for one user."""

    LEVELS = ("info", "success", "warning", "error")  # the GUI picks a colour per level

    def __init__(self, notification_id, user_id, created_at, message, level="info", read=False):
        if level not in self.LEVELS:
            raise LaundryError(f"Unknown notification level: {level!r}.")
        self._notification_id = notification_id
        self._user_id = user_id
        self._created_at = created_at
        self._message = message
        self._level = level
        self._read = bool(read)

    notification_id = property(lambda self: self._notification_id)
    user_id = property(lambda self: self._user_id)
    created_at = property(lambda self: self._created_at)
    message = property(lambda self: self._message)
    level = property(lambda self: self._level)
    read = property(lambda self: self._read)

    @property
    def number(self):
        """'N00042' -> 42 (used to find messages created after a certain point)."""
        return int(self._notification_id[1:])

    def mark_read(self):
        self._read = True

    def to_dict(self):
        data = {"notification_id": self._notification_id, "user_id": self._user_id,
                "created_at": format_time(self._created_at), "level": self._level,
                "message": str(self._message), "read": self._read}
        if isinstance(self._message, Message):
            # Key + parameters let the interface show the message in Turkish or English.
            data.update(self._message.to_dict())
        return data

    @classmethod
    def from_dict(cls, data):
        message = data["message"]
        if data.get("key") in MESSAGES:
            message = Message.from_dict(data)
        return cls(data["notification_id"], data["user_id"], parse_time(data["created_at"]),
                   message, data.get("level", "info"), data.get("read", False))

    def __repr__(self):
        return f"Notification({self._created_at:%H:%M} -> {self._user_id}: {self._message!r})"


class NotificationCenter:
    """Creates, stores and returns notifications."""

    MAX_STORED = 500  # keep the file small: the oldest messages are dropped

    def __init__(self, clock, users, saved=None):
        self._clock = clock
        self._users = users
        self._notifications = [Notification.from_dict(d) for d in (saved or [])]
        self._last_number = max((n.number for n in self._notifications), default=0)

    @property
    def last_number(self):
        """Number of the newest notification (0 if there are none)."""
        return self._last_number

    def notify(self, user_id, message, level="info"):
        self._last_number += 1
        notification = Notification(f"N{self._last_number:05d}", user_id, self._clock.now,
                                    message, level)
        self._notifications.append(notification)
        if len(self._notifications) > self.MAX_STORED:
            del self._notifications[:len(self._notifications) - self.MAX_STORED]
        return notification

    def notify_admins(self, message, level="info"):
        """Send a message to every user whose class allows managing appliances.

        Polymorphism: we ask each user object, we never check role strings.
        """
        return [self.notify(user.user_id, message, level)
                for user in self._users.values() if user.can_manage_appliances()]

    def for_user(self, user_id, unread_only=False):
        """A user's notifications, newest first."""
        found = [n for n in self._notifications
                 if n.user_id == user_id and not (unread_only and n.read)]
        return list(reversed(found))

    def unread_count(self, user_id):
        return len(self.for_user(user_id, unread_only=True))

    def mark_all_read(self, user_id):
        for notification in self._notifications:
            if notification.user_id == user_id:
                notification.mark_read()

    def created_after(self, number):
        """All notifications newer than `number`, oldest first."""
        return [n for n in self._notifications if n.number > number]

    def to_list(self):
        return [n.to_dict() for n in self._notifications]
