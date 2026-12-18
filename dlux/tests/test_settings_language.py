"""The settings form speaks the reader's language: choices, labels and hints."""

import re
from unittest import mock

from django.test import TestCase

from dlux.forms import SystemSettingsForm
from dlux.forms import system_settings
from dlux.models.settings import SystemSettings
from dlux.translations import get_strings

#: Names of fonts, mail providers and request headers, the same in every language, and
#: themes, whose tiles are labelled by the theme picker.
NAMES = {"default_theme", "allowed_themes", "allowed_fonts", "email_config_provider_preset", "client_ip_mode"}


def not_arabic(text):
    return bool(re.search(r"[A-Za-z]", text)) and not re.search(r"[\u0600-\u06ff]", text)


class ArabicSettingsFormTests(TestCase):
    maxDiff = None

    def arabic_form(self):
        record = SystemSettings.load()
        record.default_language = "ar"
        record.save()
        with mock.patch.object(system_settings, "get_strings", lambda *a, **k: get_strings("ar")):
            return SystemSettingsForm(instance=record)

    def test_every_choice_is_in_arabic(self):
        english = []
        for name, field in self.arabic_form().fields.items():
            for value, label in getattr(field, "choices", None) or ():
                if not_arabic(str(label)) and not (name in NAMES and value):
                    english.append(f"{name}: {value} -> {label}")
        self.assertEqual(english, [])

    def test_every_label_and_hint_is_in_arabic(self):
        english = []
        for name, field in self.arabic_form().fields.items():
            # The title bar builder draws its own labels, and a text kept per
            # language is labelled with that language's own name.
            if field.widget.is_hidden or name == "titlebar_config" or name.endswith("_en"):
                continue
            for kind in ("label", "help_text"):
                text = str(getattr(field, kind) or "")
                if not_arabic(text):
                    english.append(f"{name}: {kind} -> {text[:70]}")
        self.assertEqual(english, [])
