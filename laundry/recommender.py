"""SlotRecommender: suggests the least crowded time slots that can REALLY be booked.

Algorithm
---------
1. Ask ReservationManager.find_free_slots() for every (start time, machine)
   that is free for the chosen program. This already includes the cycle
   duration of THAT machine, existing reservations, the 10-minute start
   buffer, machines under maintenance and the opening hours
   (start >= 07:00, cycle + start window finished by midnight).
2. (merged into step 1)
3. Keep only slots the student may book under the fairness rules
   (FairAccessPolicy - the same check as a real booking).
4. For each start time, compute the AVERAGE predicted occupancy during the
   cycle and its crowding level (Quiet / Moderate / Busy).
5. Rank: crowding level first (Quiet before Moderate before Busy), earlier
   start time second. At most one suggestion per clock hour, so the list
   offers real alternatives instead of 07:00, 07:15, 07:30 ...

The recommender never books anything and never skips a rule: the student
still books through LaundrySystem.make_reservation(), which checks everything
again. Every student gets the same ranking - nobody is given priority.
"""
from datetime import timedelta

from .exceptions import LaundryError, error
from .fairness import APPLIANCE_TYPES
from .predictor import UNKNOWN_LEVEL, crowding_level

LEVEL_RANK = {"Quiet": 0, "Moderate": 1, "Busy": 2, UNKNOWN_LEVEL: 3}


class SlotRecommender:

    def __init__(self, clock, settings, reservation_manager, policy, predictor):
        self._clock = clock
        self._settings = settings
        self._reservations = reservation_manager
        self._policy = policy
        self._predictor = predictor

    def recommend(self, student_id, appliance_type, program, heavy_load=False,
                  hours_ahead=24, top_n=5, step_minutes=15):
        now = self._clock.now
        student = self._reservations.get_student(student_id)
        if appliance_type not in APPLIANCE_TYPES:
            raise error("error.unknown_appliance_type", value=appliance_type)
        if hours_ahead <= 0 or top_n <= 0:
            raise LaundryError("hours_ahead and top_n must be positive.")

        horizon_end = now + timedelta(days=self._settings["booking_horizon_days"])
        end_at = min(now + timedelta(hours=hours_ahead), horizon_end)
        free_slots = self._reservations.find_free_slots(
            appliance_type, program, now, end_at, heavy_load, step_minutes)
        all_reservations = self._reservations.all()
        appliance_names = {a.appliance_id: a.name
                           for a in self._reservations.appliances_of_type(appliance_type)}

        # Steps 2-4: filter and score, grouping the machines per start time.
        by_start = {}
        for slot in free_slots:
            start = slot["start_time"]
            end = start + timedelta(minutes=slot["duration_minutes"])
            if start not in by_start:
                if self._policy.get_violation(student, appliance_type, start,
                                              all_reservations) is not None:
                    continue
                by_start[start] = {
                    "start_time": start, "end_time": end, "appliance_type": appliance_type,
                    "appliance_id": slot["appliance_id"],
                    "appliance_name": appliance_names[slot["appliance_id"]],
                    "program": program, "duration_minutes": slot["duration_minutes"],
                    "free_machines": 0,
                }
            by_start[start]["free_machines"] += 1

        candidates = list(by_start.values())
        if not candidates:
            violation = self._policy.get_violation(student, appliance_type, now, all_reservations)
            if violation:
                raise LaundryError(violation)
        for c in candidates:
            pct = None
            if self._predictor is not None and self._predictor.is_ready:
                pct = self._predictor.predict_window(appliance_type, c["start_time"],
                                                     c["duration_minutes"])
            c["predicted_occupancy_pct"] = pct
            c["crowding_level"] = crowding_level(pct)

        # Step 5: rank and pick at most one slot per clock hour.
        ranked = sorted(candidates, key=lambda c: (LEVEL_RANK[c["crowding_level"]], c["start_time"]))
        chosen, used_hours = [], set()
        for c in ranked:
            hour_key = (c["start_time"].date(), c["start_time"].hour)
            if hour_key in used_hours:
                continue
            used_hours.add(hour_key)
            chosen.append(c)
            if len(chosen) == top_n:
                break

        return {
            "recommendations": chosen,
            "comparison": self._compare(chosen, candidates),
            "model": self._predictor.selected_model_name if self._predictor else None,
            "slots_checked": len(candidates),
            "generated_at": now,
        }

    @staticmethod
    def _compare(chosen, candidates):
        """Recommended slots vs. simply taking the first free slot (or the busiest).

        These are PREDICTED occupancies (estimates from historical patterns),
        not measured waiting times.
        """
        known = [c for c in candidates if c["predicted_occupancy_pct"] is not None]
        chosen_known = [c for c in chosen if c["predicted_occupancy_pct"] is not None]
        if not known or not chosen_known:
            return None
        first = min(known, key=lambda c: c["start_time"])
        busiest = max(known, key=lambda c: (c["predicted_occupancy_pct"], -c["start_time"].timestamp()))
        recommended_avg = sum(c["predicted_occupancy_pct"] for c in chosen_known) / len(chosen_known)
        return {
            "recommended_avg_pct": round(recommended_avg, 1),
            "best_recommendation_pct": chosen_known[0]["predicted_occupancy_pct"],
            "first_available_start": first["start_time"],
            "first_available_pct": first["predicted_occupancy_pct"],
            "busiest_available_start": busiest["start_time"],
            "busiest_available_pct": busiest["predicted_occupancy_pct"],
            "all_available_avg_pct": round(sum(c["predicted_occupancy_pct"] for c in known) / len(known), 1),
            "note": "Predicted occupancy is an AI estimate based on historical usage patterns, "
                    "not a measured waiting time.",
        }
