"""One-click demo scenario for the live presentation ("Wednesday evening rush").

The scenario is built ONLY with normal LaundrySystem actions (book, start,
join queue) on top of the seed data, so every rule is checked while it is
being built - nothing is hard-coded into the files.

Situation after loading (Wednesday 09 Dec 2026, 18:00):
    Washer 1  Reserved    Emre (Cotton 18:00) - will be a NO-SHOW at 18:10
    Washer 2  In Use      Zeynep (Quick Wash, ready 18:30); Can booked it for 19:00
    Washer 3  In Use      Deniz (Cotton, ready 18:22)              [seed data]
    Washer 4  Maintenance                                          [seed data]
    Dryer 1   In Use      Selin (Normal Heat, ready 18:50)
    Dryer 2   Available
    Dryer 3   Available
    Washer queue: #1 Elif (Quick Wash)
    Weekly washer uses: Selin 3/3, Emre 2/3, Zeynep 2/3, Elif 1/3, Ayşe 0/3 ...

All texts are catalogue Messages (see messages.py), so the interface can
show them in Turkish or English.
"""
from .messages import Message

# The live demonstration, step by step (also shown inside the app):
# (demo account, what to do and what the audience sees)
DEMO_SCRIPT = [
    ("Ayşe Demir", Message("demo.step_1")),
    ("Ayşe Demir", Message("demo.step_2")),
    ("Selin Koç", Message("demo.step_3")),
    ("Mehmet Kaya", Message("demo.step_4")),
    (None, Message("demo.step_5")),          # None = any account
    ("Elif Şahin", Message("demo.step_6")),
    (None, Message("demo.step_7")),
    ("Deniz Aydın", Message("demo.step_8")),
    ("Hakan Polat", Message("demo.step_9")),
]


class DemoScenario:
    """Prepares the presentation's starting state through the real system."""

    TITLE = Message("scenario.title")

    def apply(self, system):
        """Reset to the seed data, then perform the scenario actions. Returns the steps (Messages)."""
        system.reset_simulation()
        now = system.now
        name = lambda user_id: system.get_user(user_id).name  # noqa: E731
        machine = lambda appliance_id: system.get_appliance(appliance_id).name  # noqa: E731
        steps = []

        zeynep = system.make_reservation("S005", "W2", "Quick Wash", now)
        system.start_reservation("S005", zeynep.reservation_id)
        steps.append(Message("scenario.started", name=name("S005"), appliance=machine("W2"),
                             program=zeynep.program, end_time=f"{zeynep.end_time:%H:%M}"))

        selin = system.make_reservation("S008", "D1", "Normal Heat", now)
        system.start_reservation("S008", selin.reservation_id)
        steps.append(Message("scenario.started", name=name("S008"), appliance=machine("D1"),
                             program=selin.program, end_time=f"{selin.end_time:%H:%M}"))

        emre = system.make_reservation("S006", "W1", "Cotton", now)
        deadline = emre.no_show_deadline(system.settings["no_show_grace_minutes"])
        steps.append(Message("scenario.no_show_pending", name=name("S006"), appliance=machine("W1"),
                             start_time=f"{emre.start_time:%H:%M}", deadline_time=f"{deadline:%H:%M}"))

        system.join_queue("S003", "washer", "Quick Wash")
        steps.append(Message("scenario.queue_waiting", name=name("S003")))

        deniz = system.reservations.get("R0008")
        steps.append(Message("scenario.seed_running", name=name("S007"), appliance=machine("W3"),
                             end_time=f"{deniz.end_time:%H:%M}", maintenance_appliance=machine("W4")))
        can = system.reservations.get("R0009")
        steps.append(Message("scenario.seed_booked", name=name("S004"), appliance=machine("W2"),
                             start_time=f"{can.start_time:%H:%M}", other_name=name("S008"),
                             limit=system.settings["weekly_limits"]["washer"]))
        return steps
