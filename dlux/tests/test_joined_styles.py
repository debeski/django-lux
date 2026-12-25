"""The stylesheets of a page as one file (dlux/joined_styles.py)."""
import re
from pathlib import Path
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.templatetags.static import static
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from dlux import joined_styles
from dlux.joined_styles import digest, join_links, joined_css, signature, split_tokens, stylesheets
from dlux.models import SystemSettings

STATIC = Path(__file__).resolve().parents[1] / 'static'
JOINED = re.compile(r'<link rel="stylesheet" href="(/sys/api/styles/([0-9a-f]+)\.[0-9a-f]{16}\.[0-9a-f]{16}\.css)">')


def _links(*paths):
    return ''.join(f'  <link rel="stylesheet" href="{static(path)}?v=1">\n' for path in paths)


class JoinTests(SimpleTestCase):
    PATHS = ('dlux/base/css/main.css', 'dlux/tables/css/main.css', 'dlux/language/css/main.css')

    def test_a_token_names_one_file(self):
        shipped = {path.relative_to(STATIC).as_posix() for path in (STATIC / 'dlux').rglob('*.css')}
        left_out = shipped - set(stylesheets().values())
        self.assertEqual(left_out, {f'dlux/main/css/{name}.css' for name in ('main', 'buttons', 'index_cards')})

    def test_a_run_of_links_becomes_one_in_the_same_order(self):
        match = JOINED.fullmatch(join_links(_links(*self.PATHS)).strip())
        self.assertEqual([stylesheets()[token] for token in split_tokens(match.group(2))], list(self.PATHS))
        css = joined_css(split_tokens(match.group(2)))
        places = [css.index((STATIC / path).read_text(encoding='utf-8')[:200]) for path in self.PATHS]
        self.assertEqual(places, sorted(places))
        self.assertIn(digest(css), match.group(1))

    def test_addresses_inside_a_file_still_point_where_they_did(self):
        css = joined_css(split_tokens(JOINED.search(join_links(_links(*self.PATHS))).group(2)))
        self.assertIn(f'url("{static("dlux/fonts/TwemojiCountryFlags.woff2")}")', css)
        self.assertIn('url("data:image/svg+xml', css)
        self.assertNotRegex(css, r'url\(\s*[\'"]?\.')

    def test_a_run_with_anything_else_stays_as_it_is(self):
        for html in (
            _links(self.PATHS[0]), _links(*self.PATHS) + '<script src="/x.js"></script>',
            _links(*self.PATHS) + '<link rel="stylesheet" href="/static/project/own.css">',
            _links(*self.PATHS).replace('stylesheet"', 'stylesheet" media="print"', 1), '',
        ):
            with self.subTest(html=html[-60:]):
                self.assertEqual(join_links(html), html)

    def test_every_file_ends_what_it_opens(self):
        """Or it would swallow the rules of the next one."""
        for path in stylesheets().values():
            css = re.sub(r'/\*.*?\*/', '', (STATIC / path).read_text(encoding='utf-8'), flags=re.S)
            css = re.sub(r'"[^"]*"|\'[^\']*\'', '', css)
            with self.subTest(path=path):
                self.assertNotIn('/*', css)
                self.assertEqual(css.count('{'), css.count('}'))
                self.assertNotRegex(css, r'@(?:import|charset|namespace)')

    def test_it_is_off_while_developing(self):
        with self.settings(DEBUG=True):
            del settings.DLUX_JOIN_STYLES
            self.assertFalse(joined_styles.is_enabled())
        with self.settings(DLUX_JOIN_STYLES=False):
            self.assertFalse(joined_styles.is_enabled())
        with self.settings(DLUX_JOIN_STYLES=True):
            self.assertTrue(joined_styles.is_enabled())


class JoinedPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser('joined', 'joined@example.com', 'joined-pass-1')

    def setUp(self):
        cache.clear()

    def configure(self):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        cache.clear()

    def files(self, name, joined):
        with override_settings(DLUX_JOIN_STYLES=joined):
            html = self.client.get(reverse(name)).content.decode()
        html = re.sub(r'<template.*?</template>', '', html, flags=re.S)
        files = []
        for address in re.findall(r'<link rel="stylesheet" href="([^"]+)"', html):
            match = JOINED.match(f'<link rel="stylesheet" href="{address}">')
            files += [static(stylesheets()[token]) for token in split_tokens(match.group(2))] if match else [address.split('?')[0]]
        return files, html

    def test_a_page_gets_the_same_files_in_the_same_order(self):
        self.configure()
        for signed_in, name in ((False, 'login'), (True, 'manage_users'), (True, 'options_view'), (True, 'user_profile')):
            if signed_in:
                self.client.force_login(self.user)
            with self.subTest(page=name):
                apart, _ = self.files(name, False)
                joined, html = self.files(name, True)
                self.assertEqual(joined, apart)
                self.assertEqual(len(JOINED.findall(html)), 2)

    def test_the_file_is_for_everyone_and_kept(self):
        """Before the first setup too: the wizard needs its styles."""
        self.client.force_login(self.user)
        _, html = self.files('system_setup', True)
        self.client.logout()
        addresses = [address for address, _ in JOINED.findall(html)]
        self.assertEqual(len(addresses), 2)
        for address in addresses:
            response = self.client.get(address)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], 'text/css; charset=utf-8')
            self.assertEqual(response['Cache-Control'], 'public, max-age=31536000, immutable')
            self.assertNotIn('Set-Cookie', response)

    def test_the_sign_in_page_keeps_its_files_where_everything_needs_a_login(self):
        """Django's LoginRequiredMiddleware lets the page through; its files come from views of their own."""
        self.configure()
        _, html = self.files('login', True)
        addresses = re.findall(r'(?:src|href)="(/sys/api/(?:styles|strings)/[^"]+)"', html)
        self.assertGreaterEqual(len(addresses), 3)
        with override_settings(MIDDLEWARE=[*settings.MIDDLEWARE, 'django.contrib.auth.middleware.LoginRequiredMiddleware']):
            visitor = self.client_class()  # one that loads this middleware
            self.assertEqual(visitor.get(reverse('password_reset')).status_code, 302)
            for address in addresses:
                with self.subTest(address=address):
                    self.assertEqual(visitor.get(address).status_code, 200)

    def test_an_older_address_is_answered_but_not_kept(self):
        files = (next(iter(stylesheets())), 'ffffff')
        address = f'/sys/api/styles/{"".join(files)}.{signature(files)}.{"0" * 16}.css'
        response = self.client.get(address)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-cache')
        self.assertEqual(self.client.post(address).status_code, 405)

    def test_a_stranger_cannot_have_runs_of_their_own_joined(self):
        token = next(iter(stylesheets()))
        self.configure()
        held = joined_styles._joined_once.cache_info().currsize
        for files in ((token,), (token,) * 59, tuple(stylesheets())[:9]):
            response = self.client.get(f'/sys/api/styles/{"".join(files)}.{"0" * 16}.{"0" * 16}.css')
            self.assertEqual(response.status_code, 404)
        self.assertEqual(joined_styles._joined_once.cache_info().currsize, held)

    def test_a_file_of_the_project_keeps_the_run_apart(self):
        links = _links(*JoinTests.PATHS)
        joined_styles._tokens_by_url.cache_clear()
        self.addCleanup(joined_styles._tokens_by_url.cache_clear)
        with mock.patch.object(joined_styles.finders, 'find', return_value='/project/static/dlux/base/css/main.css'):
            self.assertEqual(join_links(links), links)
        joined_styles._tokens_by_url.cache_clear()
        with mock.patch.object(joined_styles, 'static', side_effect=ValueError('not in the manifest')):
            self.assertEqual(join_links(links), links)
