"""Tests for the bilingual interface: catalogue coverage, message rendering, persistence."""
import json
import re
import string
import sys
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from helpers import SystemTestCase, at  # noqa: E402
from laundry import (ApplianceStatus, CancelReason, DryerMachine, LaundryError, RandomForestModel,  # noqa: E402
                     ReservationStatus, WashingMachine, WeightedAverageModel)
from laundry.messages import MESSAGES, Message, message_from_json, message_to_json  # noqa: E402
from laundry.queue_manager import QueueOutcome  # noqa: E402
from laundry.reports import SOURCE_HISTORY, SOURCE_PREDICTION, SOURCE_SIMULATION  # noqa: E402
from ui import i18n  # noqa: E402

EN, TR = i18n.catalog("en"), i18n.catalog("tr")


def placeholders(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def used_literal_keys():
    keys = set()
    for path in [*(PROJECT_DIR / "ui").glob("*.py"), PROJECT_DIR / "app.py"]:
        source = path.read_text(encoding="utf-8")
        keys |= set(re.findall(r"""\bt\(\s*["']([a-z_]+\.[A-Za-z0-9_.]+)["']""", source))
        keys |= set(re.findall(r"""\(\s*["'][^"']+["'],\s*["'](nav\.[a-z_]+)["']""", source))
    return keys


class TestCatalogues(unittest.TestCase):

    def test_same_interface_keys_in_both_languages(self):
        interface_tr = {k for k in TR if k not in MESSAGES}
        self.assertEqual(set(EN) - interface_tr, set(), "missing in tr.json")
        self.assertEqual(interface_tr - set(EN), set(), "missing in en.json")

    def test_every_backend_message_has_a_turkish_template(self):
        self.assertEqual(set(MESSAGES) - set(TR), set())

    def test_placeholders_match(self):
        for key, text in EN.items():
            self.assertEqual(placeholders(text), placeholders(TR[key]), key)
        for key, text in MESSAGES.items():
            self.assertEqual(placeholders(text), placeholders(TR[key]), key)

    def test_every_key_used_in_the_code_exists(self):
        keys = used_literal_keys()
        self.assertGreater(len(keys), 250)
        self.assertEqual(keys - set(EN), set())

    def test_dynamic_key_families_are_complete(self):
        families = {
            "status": [*ApplianceStatus.ALL, *ReservationStatus.ALL],
            "reason": CancelReason.ALL,
            "program": [*WashingMachine.PROGRAMS, *DryerMachine.PROGRAMS],
            "level": ["Quiet", "Moderate", "Busy", "Unknown"],
            "source": [SOURCE_HISTORY, SOURCE_SIMULATION, SOURCE_PREDICTION],
            "period": ["Morning (07-12)", "Afternoon (12-17)", "Evening (17-24)"],
            "model": [WeightedAverageModel.name, RandomForestModel.name],
            "model_explain": [WeightedAverageModel.name, RandomForestModel.name],
            "outcome": [QueueOutcome.ASSIGNED, QueueOutcome.LEFT, QueueOutcome.REMOVED],
            "type": ["washer", "dryer"], "type_noun": ["washer", "dryer"], "type_plural": ["washer", "dryer"],
            "machine": ["washer", "dryer"], "day": range(7), "day_short": range(7), "month_short": range(1, 13),
            "queue.panel_title": ["washer", "dryer"], "queue.join_button": ["washer", "dryer"],
            "chart.limit_line": ["washer", "dryer"], "chart.heatmap_title": ["washer", "dryer"],
        }
        for family, values in families.items():
            for value in values:
                self.assertIn(f"{family}.{value}", EN)
                self.assertIn(f"{family}.{value}", TR)

    def test_turkish_is_really_translated_and_uses_turkish_letters(self):
        same = [k for k in EN if EN[k] == TR[k] and not re.fullmatch(r"[\W\d{}a-z_ ]*", EN[k])]
        allowed = {"form.program", "col.program", "admin.col_model", "account.student", "res.manual_machine_option",
                   "machine.washer", "machine.dryer",
                   "month_short.3", "month_short.5"}          # "Mar" and "May" are the same in Turkish
        self.assertLessEqual(set(same) - allowed, set(), f"untranslated: {sorted(set(same) - allowed)}")
        joined = "".join(TR.values())
        for letter in "çğıöşüİÇÖŞ":                  # (no Turkish word starts with ğ)
            self.assertIn(letter, joined)
        self.assertEqual(TR["nav.simulation"], "Simülasyon Kontrolleri")

    def test_locale_files_are_utf8_json(self):
        for name in ("en", "tr"):
            raw = (PROJECT_DIR / "ui" / "locales" / f"{name}.json").read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))      # no BOM
            json.loads(raw.decode("utf-8"))


class TestMessages(unittest.TestCase):

    def setUp(self):
        self.tr = i18n.LocalizedFormatter("tr")

    def test_message_is_the_english_string(self):
        m = Message("notify.laundry_ready", appliance="Washer 1")
        self.assertIsInstance(m, str)
        self.assertEqual(m, "Your laundry in Washer 1 is ready! Please collect it so the next student "
                            "can use the machine.")
        self.assertEqual(m.key, "notify.laundry_ready")

    def test_turkish_rendering_of_names_programs_dates_and_nested_messages(self):
        confirmed = Message("notify.reservation_confirmed", reservation_id="R0012", appliance="Washer 1",
                            program="Cotton", start_dt=at(18, 0), end_time="19:00", deadline_time="18:10")
        self.assertEqual(self.tr.render(confirmed),
                         "R0012 numaralı rezervasyonunuz onaylandı: Çamaşır Makinesi 1, Pamuklu, Çar 18:00-19:00. "
                         "Lütfen 18:10 saatinden önce başlatın.")
        limit = Message("error.weekly_limit", name="Selin Koç", used=3, limit=3, appliance_type="washer",
                        week_date=at(0, 0, day=7))
        self.assertIn("07 Ara haftasındaki 3 çamaşır makinesi kullanım hakkının 3 tanesini", self.tr.render(limit))
        removed = Message("notify.queue_removed", appliance_type="dryer", problem=limit)
        self.assertIn("Bekleme sırasından çıkarıldınız (kurutma makinesi): Selin Koç,", self.tr.render(removed))

    def test_json_round_trip_keeps_the_translation(self):
        original = Message("notify.cancelled_by_student", reservation_id="R0012", appliance="Dryer 2",
                           note=Message("note.cancel_does_not_count"))
        restored = message_from_json(json.loads(json.dumps(message_to_json(original))))
        self.assertEqual(restored, original)
        self.assertEqual(self.tr.render(restored), self.tr.render(original))
        self.assertIn("Kurutma Makinesi 2", self.tr.render(restored))
        self.assertEqual(message_from_json("plain old text"), "plain old text")

    def test_tm_and_errors_follow_the_chosen_language(self):
        error = LaundryError(Message("error.admins_only"))
        try:
            i18n.use_language("tr")
            self.assertEqual(i18n.error_text(error), "Bu işlemi yalnızca yurt yöneticileri yapabilir.")
            self.assertEqual(i18n.tm("legacy text"), "legacy text")
            i18n.use_language("en")
            self.assertEqual(i18n.error_text(error), "Only dormitory administrators can do this.")
        finally:
            i18n.use_language("en")

    def test_unknown_key_is_rejected(self):
        with self.assertRaises(KeyError):
            Message("error.does_not_exist")


class TestBackendProducesTranslatableMessages(SystemTestCase):

    def test_notifications_errors_and_log_keep_their_keys_after_a_restart(self):
        self.system.make_reservation("S001", "W1", "Cotton", at(18, 0))
        with self.assertRaises(LaundryError) as caught:
            self.system.make_reservation("S008", "W2", "Cotton", at(20, 0))
        self.assertEqual(caught.exception.message.key, "error.weekly_limit")
        self.system.advance_time(10)                                   # Ayşe's no-show

        restarted = self.restart()
        keys = {n.message.key for n in restarted.notifications.for_user("S001")}
        self.assertEqual(keys, {"notify.reservation_confirmed", "notify.no_show_student"})
        event_keys = {e["message"].key for e in restarted.simulation_log[0]["events"]}
        self.assertEqual(event_keys, {"notify.no_show_student", "notify.no_show_admin"})
        self.assertEqual(restarted.simulation_log[0]["title"].key, "log.clock_advanced")

    def test_demo_scenario_steps_are_translatable(self):
        steps = self.system.load_demo_scenario()
        formatter = i18n.LocalizedFormatter("tr")
        self.assertTrue(all(isinstance(step, Message) for step in steps))
        self.assertIn("Zeynep Arslan: Çamaşır Makinesi 2 çalışıyor (Hızlı Yıkama, 18:30 saatinde hazır).",
                      [formatter.render(step) for step in steps])

    def test_model_selection_reason_is_translatable(self):
        self.use_shared_predictor()
        reason = self.system.predictor.selection_reason
        self.assertTrue(reason.key.startswith("model.reason_"))
        self.assertIn("Güncelliğe göre ağırlıklı ortalama", i18n.LocalizedFormatter("tr").render(reason))


if __name__ == "__main__":
    unittest.main()
