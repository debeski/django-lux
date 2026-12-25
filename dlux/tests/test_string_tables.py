"""The viewer's string table is built once per request, and nobody gets to change it for others."""

from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.signed_cookies import SessionStore
from django.test import RequestFactory, SimpleTestCase, TestCase

from dlux.middleware import _thread_locals
from dlux.models import ActivityLog, SystemSettings
from dlux.translations import current_strings, get_strings, lazy_translator, runtime


def counted_builds():
    """Every build of a table merges the discovered catalog once."""
    return mock.patch.object(
        runtime, "_discover_and_merge_translations", wraps=runtime._discover_and_merge_translations)


class OneTablePerRequestTests(TestCase):
    def request(self, lang="en"):
        request = RequestFactory().get("/")
        request.session = SessionStore()
        request.session["lang"] = lang
        _thread_locals.request = request
        self.addCleanup(lambda: hasattr(_thread_locals, "request") and delattr(_thread_locals, "request"))
        return request

    def test_a_request_builds_each_language_once(self):
        self.request()
        label = lazy_translator("cancel", "fallback")
        with counted_builds() as builds:
            for _ in range(20):
                get_strings(), current_strings(), str(label)
            self.assertEqual(builds.call_count, 1)
            for _ in range(20):
                get_strings("ar")
            self.assertEqual(builds.call_count, 2)

    def test_a_caller_cannot_change_the_table_of_another(self):
        self.request()
        mine = get_strings()
        mine["cancel"] = "changed"
        mine.pop("btn_save", None)
        self.assertNotEqual(get_strings()["cancel"], "changed")
        self.assertNotEqual(current_strings()["cancel"], "changed")
        with self.assertRaises(TypeError):
            current_strings()["cancel"] = "changed"

    def test_a_language_switch_inside_the_request_is_followed(self):
        request = self.request("en")
        english = current_strings()["cancel"]
        request.session["lang"] = "ar"
        self.assertEqual(current_strings()["cancel"], get_strings("ar")["cancel"])
        self.assertNotEqual(current_strings()["cancel"], english)
        request.session["lang"] = "en"
        self.assertEqual(current_strings()["cancel"], english)

    def test_a_table_with_other_overrides_stays_with_its_caller(self):
        request = self.request()
        usual = current_strings()["cancel"]
        self.assertEqual(get_strings("en", overrides={"en": {"cancel": "Draft"}})["cancel"], "Draft")
        self.assertEqual(current_strings()["cancel"], usual)
        self.assertEqual(list(request._dlux_string_tables[1]), ["en"])

    def test_a_new_language_config_on_the_request_starts_over(self):
        """A settings preview swaps the config of the request it renders in."""
        request = self.request()
        usual = current_strings()["cancel"]
        kept = request._dlux_language_config
        request._dlux_language_config = {**kept, "translations": {"en": {"cancel": "Preview"}}}
        self.assertEqual(current_strings()["cancel"], "Preview")
        request._dlux_language_config = kept
        self.assertEqual(current_strings()["cancel"], usual)

    def test_the_next_request_sees_an_administrators_edit(self):
        self.request()
        self.assertNotEqual(current_strings()["cancel"], "Never mind")
        settings = SystemSettings.load()
        settings.language_config = {
            **(settings.language_config or {}), "translations_override": {"en": {"cancel": "Never mind"}}}
        settings.save()
        self.request()
        self.assertEqual(current_strings()["cancel"], "Never mind")
        self.assertEqual(get_strings()["cancel"], "Never mind")


class OutsideARequestTests(SimpleTestCase):
    databases = {"default"}

    def test_every_call_builds_its_own_table(self):
        self.assertFalse(hasattr(_thread_locals, "request"))
        with counted_builds() as builds:
            first, second = get_strings("en"), get_strings("en")
        self.assertEqual(builds.call_count, 2)
        self.assertEqual(first, second)
        self.assertIsNot(first, second)


class LongListTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("admin", "admin@example.com", "pass-123-strong")
        settings = SystemSettings.load()
        settings.is_configured = True
        settings.save()
        self.client.force_login(self.admin)

    def builds(self, url):
        self.client.get(url)  # catalogs that fill once per process
        with counted_builds() as builds:
            self.assertEqual(self.client.get(url).status_code, 200)
        return builds.call_count

    def test_more_rows_do_not_build_more_tables(self):
        for url, add in (
            ("/sys/logs/?per_page=100", lambda n: ActivityLog.objects.bulk_create(
                [ActivityLog(created_by=self.admin, action="UPDATE", model_name="User Profile", category="user")
                 for _ in range(n)])),
            ("/sys/users/?per_page=100", lambda n: [
                get_user_model().objects.create_user(f"row{n}x{i}", f"row{n}x{i}@example.com") for i in range(n)]),
        ):
            with self.subTest(url=url):
                add(3)
                few = self.builds(url)
                add(40)
                self.assertEqual(self.builds(url), few)
                self.assertLess(few, 10)
