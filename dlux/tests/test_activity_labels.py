"""Every action and model name DjangoLux writes to the activity log has a label."""

import ast
import re
from pathlib import Path

from django.apps import apps
from django.test import SimpleTestCase

import dlux
from dlux.discovery import build_log_model_catalog
from dlux.system.defaults import default_log_config
from dlux.translations import get_strings
from dlux.utils.activity_log import translate_activity_log_model_name

WRITERS = {"log_user_action", "log_audit_event", "log_activity", "safe_log", "_log_system_action"}
ACTION = re.compile(r"[A-Z0-9]+(_[A-Z0-9]+)*|email_delivery_failed")


def written_names():
    """``(actions, model names)`` as literals of the calls that write the log."""
    actions, models = set(), set()
    for path in Path(dlux.__file__).parent.rglob("*.py"):
        if {"tests", "migrations", "scaffold"} & set(path.parts):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name not in WRITERS:
                continue
            values = [*node.args, *(word.value for word in node.keywords if word.arg == "action")]
            actions |= {v.value for v in values if isinstance(v, ast.Constant) and ACTION.fullmatch(str(v.value))}
            for word in node.keywords:
                if word.arg == "model_name":
                    models |= {v.value for v in ast.walk(word.value)
                               if isinstance(v, ast.Constant) and len(str(v.value or "")) > 1}
    return actions, models


def untranslated(keys):
    """Keys without an English label, or without an Arabic one: a missing one falls back to English."""
    english, arabic = get_strings("en"), get_strings("ar")
    return [key for key in sorted(keys)
            if not english.get(key) or not re.search("[\u0600-\u06ff]", arabic.get(key) or "")]


class ActivityLabelTests(SimpleTestCase):
    def test_every_written_action_is_translated(self):
        actions, _models = written_names()
        self.assertLessEqual(
            {"LOGIN", "EXPORT", "DLUX_UPDATE_APPLY", "2FA_ENABLE", "RESTORE"}, actions, "the scan missed calls")
        self.assertEqual(untranslated(f"action_{action.lower()}" for action in actions), [])

    def test_every_written_model_name_is_translated(self):
        _actions, names = written_names()
        self.assertLessEqual({"DjangoLux updater", "Dlux System Backup", "session"}, names, "the scan missed calls")
        strings = get_strings("ar")
        labels = {name: translate_activity_log_model_name(name, strings=strings) for name in names}
        self.assertEqual({n: label for n, label in labels.items() if not re.search("[\u0600-\u06ff]", label)}, {})

    def test_a_model_name_reads_in_the_language_of_the_reader(self):
        """The row keeps the name in the language of whoever made the change."""
        english, arabic = get_strings("en"), get_strings("ar")
        for model in apps.get_app_config("dlux").get_models():
            key = f"model_{model._meta.model_name}"
            if key == "model_profile":  # a change to a user is one "User Profile" entry
                continue
            for stored in (model._meta.verbose_name.default_val, english[key], arabic[key]):
                with self.subTest(model=key, stored=stored):
                    self.assertEqual(translate_activity_log_model_name(stored, strings=arabic), arabic[key])
                    self.assertEqual(translate_activity_log_model_name(stored, strings=english), english[key])

    def test_the_logging_step_names_models_instead_of_their_keys(self):
        catalog = build_log_model_catalog("ar")
        raw = [item["key"] for items in catalog.values() for item in items if item["label"] == item["key"]]
        self.assertEqual(raw, [])
        self.assertFalse([item["label"] for item in catalog["system"] if not re.search("[\u0600-\u06ff]", item["label"])])

    def test_the_security_events_of_the_logging_step_are_translated(self):
        events = default_log_config()["audit"]["events"]
        self.assertEqual(untranslated(f"form_sys_log_audit_{event}" for event in events), [])
