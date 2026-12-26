"""GUI tests (headless AppTest) for the language selector and the Turkish interface."""
import unittest
from datetime import time

from streamlit.testing.v1 import AppTest

from helpers import at
from test_ui_app import APP_FILE, AppTestCase


class LanguageTestCase(AppTestCase):

    def start_turkish(self, prepare=None):
        """Open the app WITHOUT choosing a language: Turkish must be the default."""
        if prepare:
            from helpers import SEED_DIR
            from laundry import LaundrySystem
            prepare(LaundrySystem(self.data_dir, seed_dir=SEED_DIR))
        self.app = AppTest.from_file(str(APP_FILE), default_timeout=60)
        self.run_app()
        return self.app

    def set_language(self, language):
        self.app.radio(key="language").set_value(language)
        self.run_app()

    def all_text(self):
        parts = [m.value for m in self.app.markdown] + [c.value for c in self.app.caption]
        parts += [h.value for h in self.app.subheader] + [h.value for h in self.app.header]
        parts += [m.label for m in self.app.metric] + [e.label for e in self.app.expander]
        parts += [b.label for b in self.app.button] + [s.label for s in self.app.selectbox]
        for kind in ("success", "error", "warning", "info"):
            parts += [m.value for m in getattr(self.app, kind)]
        return " ".join(parts)


class TestTurkishByDefault(LanguageTestCase):

    def test_default_language_is_turkish(self):
        self.start_turkish()
        self.assertEqual(self.app.radio(key="language").value, "tr")
        self.assertIn("🏠 Panel", self.app.radio(key="page_student").options)
        text = self.all_text()
        for phrase in ("Hoş geldin, Ayşe", "Boş çamaşır makineleri", "Çamaşırhane", "Çamaşır Makinesi 1",
                       "Müsait", "Kullanımda", "Bakımda", "Saati ileri al"):
            self.assertIn(phrase, text)
        self.assertNotIn("Free washers", text)

    def test_every_page_renders_in_turkish_for_both_roles(self):
        self.start_turkish(lambda s: s.load_demo_scenario())
        expected = {"Panel": "Rezervasyonlarım", "Rezervasyonlar": "Yeni rezervasyon",
                    "Akıllı Öneriler": "Akıllı Çamaşır Önerileri", "Bekleme Sırası": "Çamaşır makinesi sırası",
                    "Bildirimler": "okunmamış"}
        for label, phrase in expected.items():
            self.go(label)
            self.assertIn(phrase, self.all_text(), label)
        self.login("A001")
        expected = {"Genel Bakış": "Yönetici paneli", "Makine Yönetimi": "Adil kullanım ayarları",
                    "Rezervasyonlar ve Sıralar": "Rezervasyonu yönetici olarak iptal et",
                    "Analiz ve Raporlar": "Veri kaynağı: Canlı simülasyon",
                    "Simülasyon Kontrolleri": "Demo senaryosu yüklendi: Çarşamba akşamı yoğunluğu"}
        for label, phrase in expected.items():
            self.go(label)
            self.assertIn(phrase, self.all_text(), label)


class TestSwitchingLanguage(LanguageTestCase):

    def test_switching_changes_only_the_texts(self):
        self.start_turkish()
        self.go("Rezervasyonlar")
        self.app.selectbox(key="book_program_washer").set_value("Cotton")
        self.run_app()
        self.click("book_confirm")
        self.assertIn("R0012 numaralı rezervasyon onaylandı: Çamaşır Makinesi 1, Pamuklu", self.messages("success")[0])
        self.click("sim_5")
        before = self.saved()

        self.set_language("en")
        self.assertEqual(self.app.radio(key="page_student").value, "Reservations")     # same page
        self.assertEqual(self.app.selectbox(key="book_program_washer").value, "Cotton")  # same form choice
        text = self.all_text()
        self.assertIn("My upcoming and running reservations", text)
        self.assertIn("R0012", text)
        after = self.saved()
        self.assertEqual(after.now, before.now)                                          # clock untouched
        self.assertEqual([r.to_dict() for r in after.reservations.all()],
                         [r.to_dict() for r in before.reservations.all()])              # data untouched

        self.login("A001")                                                               # survives user switch
        self.assertEqual(self.app.radio(key="language").value, "en")
        self.set_language("tr")
        self.assertIn("Yönetici paneli", self.all_text())

    def test_old_notifications_are_shown_in_the_new_language(self):
        self.start(lambda s: s.make_reservation("S001", "W1", "Cotton", at(18, 0)))      # English session
        self.click("sim_10")
        self.assertIn("No-show", " ".join(self.messages("info")))
        self.set_language("tr")
        self.go("Bildirimler")
        text = self.all_text()
        self.assertIn("R0012 numaralı rezervasyonunuz onaylandı", text)
        self.assertIn("Bu gelmeme durumu haftalık kullanım hakkınızdan düşülür", text)
        self.assertNotIn("confirmed", text)

    def test_deep_link_can_choose_the_language(self):
        self.app = AppTest.from_file(str(APP_FILE), default_timeout=60)
        self.app.query_params["lang"] = "en"
        self.run_app()
        self.assertEqual(self.app.radio(key="language").value, "en")
        self.assertIn("Free washers", self.all_text())


class TestTurkishMessages(LanguageTestCase):

    def test_errors_events_and_success_messages_in_turkish(self):
        self.start_turkish(lambda s: s.load_demo_scenario())
        self.login("S008")                                                 # Selin: 3/3 washes
        self.go("Rezervasyonlar")
        self.app.selectbox(key="manual_machine").set_value("W1")
        self.app.time_input(key="manual_time").set_value(time(20, 0))
        self.run_app()
        self.click("manual_confirm")
        self.assertIn("3 çamaşır makinesi kullanım hakkının 3 tanesini zaten kullandı", self.messages("error")[0])

        self.login("S002")
        self.go("Bekleme Sırası")
        self.click("queue_join_washer")
        self.assertIn("2. sıradasınız", self.messages("success")[0])

        self.click("sim_10")
        info = self.messages("info")[0]
        self.assertIn("Saat 10 dk ileri alındı: 18:00 → 18:10", info)
        self.assertIn("Gelmeme: Emre Yıldız", info)
        self.assertIn("Sıra sizde! Çamaşır Makinesi 1", info)
        self.assertTrue(any("Saat 10 dk ileri alındı" in e.label for e in self.app.expander))

    def test_charts_and_tables_are_turkish(self):
        self.start_turkish(lambda s: s.load_demo_scenario())
        self.login("A001")
        self.go("Genel Bakış")
        columns = list(self.app.dataframe[0].value.columns)
        self.assertEqual(columns[:3], ["No", "Öğrenci", "Makine"])
        self.assertIn("Devam ediyor", self.app.dataframe[0].value["Durum"].tolist())   # reservation status
        self.go("Analiz ve Raporlar")
        import json
        specs = " ".join(json.dumps(json.loads(chart.proto.spec), ensure_ascii=False)
                         for chart in self.app.get("plotly_chart"))
        for phrase in ("Bu haftaki makine kullanım oranı", "Çamaşır makineleri", "Kurutma makineleri",
                       "Pazartesi", "Yoğun", "Seçilen", "Güncelliğe göre ağırlıklı ortalama"):
            self.assertIn(phrase, specs, phrase)


if __name__ == "__main__":
    unittest.main()
