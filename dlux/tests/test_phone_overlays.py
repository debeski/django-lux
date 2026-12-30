"""Where the script that knows what is open on a phone is loaded. What it does is in
tests-e2e/phone_overlays.test.mjs."""

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from dlux.models import SystemSettings

SCRIPT = 'dlux/base/js/phone_overlays.js'


class PhoneOverlaysScriptTests(TestCase):
    def setUp(self):
        SystemSettings.load()
        SystemSettings.objects.filter(pk=1).update(is_configured=True)

    def test_it_comes_after_the_pages_in_place_and_before_what_registers(self):
        self.client.force_login(get_user_model().objects.create_superuser('phone-admin', 'p@example.com', 'pw'))
        page = self.client.get(reverse('options_view')).content.decode()
        places = [page.index(name) for name in (
            'dlux/base/js/inplace.js', SCRIPT, 'dlux/notifications/js/main.js', 'dlux/titlebar/js/user_hub.js',
            'dlux/titlebar/js/action_rail.js', 'dlux/sidebar/js/main.js')]
        self.assertEqual(places, sorted(places))

    def test_a_light_page_goes_without_it(self):
        self.assertNotIn(SCRIPT, self.client.get(reverse('login')).content.decode())
