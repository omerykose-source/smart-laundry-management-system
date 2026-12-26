"""Bilingual interface: Turkish (default) and English.

How it works
------------
* All interface texts live in two JSON files, ui/locales/tr.json and
  ui/locales/en.json, as  "key": "text"  pairs (the same keys in both).
* t("nav.dashboard") returns the text in the language chosen in the sidebar.
  Texts may contain {placeholders}:  t("dash.welcome", name="Ayşe").
* Messages created by the BACKEND (errors, notifications, event log) are
  `Message` objects (see laundry/messages.py). tm(message) shows them in the
  chosen language: English comes from the backend itself, Turkish from the
  "error.*", "notify.*", ... keys in tr.json.
* Only the presentation changes. Status values, program names, IDs and file
  contents stay in English internally, so both languages share one state.
"""
import functools
import json
import re
from pathlib import Path

from laundry.messages import Message, MessageFormatter

LANGUAGES = {"tr": "Türkçe", "en": "English"}
DEFAULT_LANGUAGE = "tr"
LOCALES_DIR = Path(__file__).resolve().parent / "locales"
_fallback_language = DEFAULT_LANGUAGE


@functools.lru_cache(maxsize=None)
def catalog(language):
    with open(LOCALES_DIR / f"{language}.json", encoding="utf-8") as file:
        return json.load(file)


def use_language(language):
    """Choose the language OUTSIDE a Streamlit session (scripts and unit tests)."""
    global _fallback_language
    _fallback_language = language


def current_language():
    """The language selected in the sidebar (stored in st.session_state).

    Outside a running script - e.g. when Streamlit's test runner formats widget
    labels after a run - the language of the most recent script run is used,
    so labels are formatted in the same language they were drawn in.
    """
    global _fallback_language
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        if get_script_run_ctx(suppress_warning=True) is not None:
            import streamlit as st
            language = st.session_state.get("language", DEFAULT_LANGUAGE)
            _fallback_language = language
            return language
    except Exception:   # not inside a running Streamlit app
        pass
    return _fallback_language


def text_for(language, key, **params):
    text = catalog(language).get(key)
    if text is None:                         # missing translation -> English -> the key itself
        text = catalog("en").get(key, key)
    return text.format(**params) if params else text


def t(key, **params):
    """Translate an interface text into the current language."""
    return text_for(current_language(), key, **params)


# ----------------------------------------------------------------------
# Backend messages
# ----------------------------------------------------------------------
class LocalizedFormatter(MessageFormatter):
    """Renders backend Messages in another language.

    It OVERRIDES the English MessageFormatter's methods (templates, dates,
    machine and program names); render() itself is inherited unchanged.
    """

    def __init__(self, language):
        self.language = language

    def _t(self, key, **params):
        return text_for(self.language, key, **params)

    def template(self, key):
        return catalog(self.language).get(key) or super().template(key)

    def datetime(self, moment):
        return f"{self._t(f'day_short.{moment.weekday()}')} {moment:%H:%M}"

    def date(self, moment):
        return f"{moment.day:02d} {self._t(f'month_short.{moment.month}')}"

    def appliance(self, name):
        return machine_name(name, self.language)

    def appliance_type(self, appliance_type):
        return self._t(f"type_noun.{appliance_type}")

    def appliance_types(self, appliance_type):
        return self._t(f"type_plural.{appliance_type}")

    def program(self, program):
        return self._t(f"program.{program}") if f"program.{program}" in catalog(self.language) else program

    def status(self, status):
        return self._t(f"status.{status}") if f"status.{status}" in catalog(self.language) else status

    def model(self, model_name):
        return self._t(f"model.{model_name}") if f"model.{model_name}" in catalog(self.language) else model_name


def tm(message):
    """Show a backend message (a Message, or older plain text) in the current language."""
    if message is None:
        return ""
    language = current_language()
    if isinstance(message, Message) and language != "en":
        return LocalizedFormatter(language).render(message)
    return str(message)


def error_text(error):
    """The text of a LaundryError in the current language."""
    return tm(error.message)


# ----------------------------------------------------------------------
# Names, dates and numbers
# ----------------------------------------------------------------------
_MACHINE_NAME = re.compile(r"^(Washer|Dryer) (\d+)$")


def machine_name(name, language=None):
    """'Washer 1' -> 'Çamaşır Makinesi 1' (the stored name stays English)."""
    language = language or current_language()
    match = _MACHINE_NAME.match(str(name))
    if not match:
        return str(name)
    kind = "washer" if match.group(1) == "Washer" else "dryer"
    return text_for(language, f"machine.{kind}", number=match.group(2))


def type_label(appliance_type):
    return t(f"type.{appliance_type}")


def program_label(program):
    return t(f"program.{program}") if f"program.{program}" in catalog(current_language()) else program


def status_label(status):
    return t(f"status.{status}") if f"status.{status}" in catalog(current_language()) else status


def level_label(level):
    return t(f"level.{level}")


def source_label(source):
    return t(f"source.{source}") if f"source.{source}" in catalog(current_language()) else source


def model_label(model_name):
    return t(f"model.{model_name}") if f"model.{model_name}" in catalog(current_language()) else model_name


def day_name(index):
    return t(f"day.{index}")


def day_short(index):
    return t(f"day_short.{index}")


def fmt_dt(moment):
    """'Wed 18:00' / 'Çar 18:00'"""
    return f"{day_short(moment.weekday())} {moment:%H:%M}"


def fmt_day_date(moment):
    """'Wed 09 Dec' / 'Çar 09 Ara'"""
    return f"{day_short(moment.weekday())} {moment.day:02d} {t(f'month_short.{moment.month}')}"


def fmt_long_date(moment):
    """'Wednesday 09 Dec 2026' / 'Çarşamba 09 Ara 2026'"""
    return f"{day_name(moment.weekday())} {moment.day:02d} {t(f'month_short.{moment.month}')} {moment.year}"


def format_minutes(minutes):
    if minutes is None:
        return "-"
    minutes = int(minutes)
    if minutes < 60:
        return t("unit.minutes", n=minutes)
    hours, rest = divmod(minutes, 60)
    return t("unit.hours_minutes", h=hours, m=rest) if rest else t("unit.hours", h=hours)
