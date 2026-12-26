"""Custom exception used across the whole project."""


class LaundryError(Exception):
    """Raised when an operation would break a business rule.

    Examples: reserving a machine that is under maintenance, choosing a
    program that does not exist, or starting a reservation too late.

    The Streamlit interface catches this ONE exception type and shows its
    message to the user. That way every rule violation becomes a friendly
    error message instead of a crash.

    The message is usually a `Message` (see messages.py): str(error) is the
    English text, and the interface can translate error.message.
    """

    @property
    def message(self):
        return self.args[0] if self.args else ""


def error(key, **params):
    """Shortcut: `raise error("error.unknown_user", user_id="S999")`."""
    from .messages import Message
    return LaundryError(Message(key, **params))
