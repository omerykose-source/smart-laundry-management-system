"""Step 4 end-to-end demo: reservations, no-shows, FCFS queue and time skipping.

It works on a TEMPORARY copy of data/seed/, so the real data/ folder is untouched.
Run from the smart_laundry folder:   python -m scripts.demo_step4
"""
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from laundry import LaundryError, LaundrySystem

SEED_DIR = Path(__file__).resolve().parent.parent / "data" / "seed"
sys.stdout.reconfigure(encoding="utf-8")  # Turkish names print correctly in any terminal


def at(hour, minute):
    return datetime(2026, 12, 9, hour, minute)


class DemoPrinter:
    """Small helper that prints the system state and every new notification."""

    def __init__(self, system):
        self.system = system
        self.seen = system.notifications.last_number
        self.step_number = 0

    def step(self, title):
        self.step_number += 1
        print(f"\n[{self.system.now:%H:%M}] STEP {self.step_number}: {title}")

    def new_messages(self):
        for n in self.system.notifications.created_after(self.seen):
            name = self.system.get_user(n.user_id).name
            print(f"     {n.created_at:%H:%M}  -> {name:<14} {n.message}")
        self.seen = self.system.notifications.last_number

    def attempt(self, description, action):
        try:
            action()
            print(f"   OK      {description}")
        except LaundryError as error:
            print(f"   REFUSED {description}\n           reason: {error}")
        self.new_messages()

    def board(self):
        print("   Machines:")
        for a in self.system.appliances():
            holder = ""
            if a.current_reservation_id:
                r = self.system.reservations.get(a.current_reservation_id)
                holder = f"{r.reservation_id} {self.system.get_user(r.student_id).name}, " \
                         f"until {r.end_time:%H:%M}"
            print(f"     {a.name:<9} {a.status:<18} {holder}")
        rows = self.system.queue_status("washer")
        queue_text = ", ".join(f"#{r['position']} {r['student_name']} (~{r['estimated_wait_minutes']} min)"
                               for r in rows) or "empty"
        print(f"   Washer queue: {queue_text}")


def main():
    temp_dir = Path(tempfile.mkdtemp())
    try:
        system = LaundrySystem(temp_dir / "data", seed_dir=SEED_DIR)
        show = DemoPrinter(system)

        show.step("Starting situation (Wednesday evening, a busy period)")
        show.board()

        show.step("Zeynep books Washer 2 for a Quick Wash and starts it")
        zeynep = system.make_reservation("S005", "W2", "Quick Wash", at(18, 0))
        show.new_messages()
        show.attempt("Zeynep starts Washer 2",
                     lambda: system.start_reservation("S005", zeynep.reservation_id))

        show.step("Student A (Ayşe) reserves Washer 1 (Cotton, now)")
        ayse = system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        show.new_messages()
        show.board()

        show.step("Invalid operations are refused with clear messages")
        show.attempt("Mehmet books Washer 1 at 18:30 (overlaps Ayşe)",
                     lambda: system.make_reservation("S002", "W1", "Cotton", at(18, 30)))
        show.attempt("Selin books Washer 1 at 20:00 (weekly limit used up)",
                     lambda: system.make_reservation("S008", "W1", "Cotton", at(20, 0)))
        show.attempt("Admin Hakan tries to book a machine",
                     lambda: system.make_reservation("A001", "W1", "Cotton", at(20, 0)))

        show.step("Student B (Mehmet) and Elif join the washer queue (no washer is free)")
        show.attempt("Mehmet joins the washer queue",
                     lambda: system.join_queue("S002", "washer", "Cotton"))
        show.attempt("Elif joins the washer queue",
                     lambda: system.join_queue("S003", "washer", "Cotton"))
        show.attempt("Mehmet joins the washer queue again (duplicate)",
                     lambda: system.join_queue("S002", "washer", "Cotton"))
        show.board()

        show.step("Ayşe does not show up. Advance the clock by 10 minutes")
        system.advance_time(10)
        show.new_messages()
        show.board()

        show.step("Mehmet starts the machine he was given from the queue")
        mehmet = [r for r in system.reservations.all() if r.student_id == "S002"][-1]
        show.attempt("Mehmet starts Washer 1",
                     lambda: system.start_reservation("S002", mehmet.reservation_id))

        show.step("Advance 30 minutes: several events happen inside this one jump")
        system.advance_time(30)
        show.new_messages()
        show.board()

        show.step("Advance 20 minutes: Can arrives for his 19:00 booking on Washer 2")
        system.advance_time(20)
        show.new_messages()
        show.attempt("Can starts Washer 2",
                     lambda: system.start_reservation("S004", "R0009"))

        show.step("Advance 30 minutes: Mehmet's cycle finishes")
        system.advance_time(30)
        show.new_messages()
        show.board()

        show.step("Fairness summary for this week")
        for student_id in ("S001", "S002", "S003", "S008"):
            usage = system.usage_summary(student_id)
            print(f"     {system.get_user(student_id).name:<14} "
                  f"washer {usage['washer']['used']}/{usage['washer']['limit']}   "
                  f"dryer {usage['dryer']['used']}/{usage['dryer']['limit']}")
        print("   Queue history:")
        for row in system.queue.history_rows():
            print(f"     {row['student_id']} {row['outcome']:<10} waited {row['wait_minutes']:>2} min "
                  f"-> {row['reservation_id'] or '-'}")

        show.step("Restart the application: everything is restored from the files")
        restarted = LaundrySystem(temp_dir / "data", seed_dir=SEED_DIR)
        print(f"   Clock after restart: {restarted.clock}")
        print(f"   Repairs needed: {restarted.recovery_log or 'none'}")
        same = ([r.to_dict() for r in restarted.reservations.all()]
                == [r.to_dict() for r in system.reservations.all()])
        print(f"   Reservations identical after restart: {same}")
        DemoPrinter(restarted).board()
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
