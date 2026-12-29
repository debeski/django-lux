"""The manifest and the icons a phone puts on its home screen (`dlux.home_screen`)."""
from dlux.tests.harness import setup_test_environment

setup_test_environment()

import io
import json
import re
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.templatetags.static import static
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from dlux import home_screen
from dlux.models import ManagedAsset, SystemSettings
from dlux.utils import get_system_config


def picture(size=(600, 200), colour=(20, 90, 160, 255), margin=0, format_name='PNG'):
    image = Image.new('RGBA', size, (0, 0, 0, 0))
    image.paste(colour, (margin, margin, size[0] - margin, size[1] - margin))
    output = io.BytesIO()
    (image if format_name != 'JPEG' else image.convert('RGB')).save(output, format=format_name)
    return output.getvalue()


class HomeScreenTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        media = override_settings(MEDIA_ROOT=folder.name)
        media.enable()
        self.addCleanup(media.disable)
        self.row = SystemSettings.load()
        self.row.is_configured = True
        self.row.system_names = {'en': 'Citizen Services', 'ar': 'خدمات المواطنين'}
        self.row.save()
        cache.clear()
        self.addCleanup(cache.clear)

    def store(self, field, data, name='logo.png'):
        asset = ManagedAsset(kind='image', title=name)
        asset.file.save(name, ContentFile(data), save=False)
        asset.save()
        setattr(self.row, f'{field}_asset', asset)
        self.row.save()
        cache.clear()

    def head(self, path=None):
        page = self.client.get(path or reverse('login'))
        self.assertEqual(page.status_code, 200)
        return page.content.decode().split('</head>')[0]

    def manifest(self, head=None):
        address = re.search(r'<link rel="manifest" href="([^"]+)">', head or self.head())[1]
        answer = self.client.get(address)
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer['Content-Type'], 'application/manifest+json')
        self.assertIn('immutable', answer['Cache-Control'])
        return json.loads(answer.content)

    def icon(self, address):
        answer = self.client.get(address)
        self.assertEqual((answer.status_code, answer['Content-Type']), (200, 'image/png'))
        return Image.open(io.BytesIO(answer.content))

    def test_the_sign_in_page_names_the_site_and_its_icons_to_anybody(self):
        head = self.head()
        manifest = self.manifest(head)
        self.assertEqual((manifest['name'], manifest['lang'], manifest['dir']), ('Citizen Services', 'en', 'ltr'))
        self.assertEqual((manifest['display'], manifest['start_url'], manifest['scope']), ('standalone', '/', '/'))
        for icon in manifest['icons']:
            width, height = map(int, icon['sizes'].split('x'))
            self.assertEqual(self.icon(icon['src']).size, (width, height))
        self.assertEqual([icon['purpose'] for icon in manifest['icons']], ['any', 'any', 'maskable'])
        touch = self.icon(re.search(r'<link rel="apple-touch-icon" href="([^"]+)">', head)[1])
        self.assertEqual((touch.size, touch.mode), ((180, 180), 'RGB'))
        self.assertRegex(head, r'<meta name="theme-color" content="#[0-9a-f]{6}"')

    @override_settings(STORAGES={
        **settings.STORAGES, 'staticfiles': {'BACKEND': 'dlux.static_storage.VersionedStaticFilesStorage'},
    })
    def test_a_site_without_a_logo_gets_drawn_icons_where_static_addresses_carry_the_release(self):
        self.assertIn('?v=', static('img/base_logo.svg'))
        config = get_system_config()
        self.assertTrue(config['logo_url'].endswith('/base_logo.svg'))
        self.assertTrue(home_screen.is_drawn(config))
        self.assertRegex(self.head(), r'rel="apple-touch-icon" href="[^"]+180[^"]*"')
        self.assertEqual({icon['type'] for icon in home_screen.manifest(config, 'en')['icons']}, {'image/png'})
        # Beside a picture of the project, the default address of the other counts for nothing.
        self.store('logo', picture())
        self.assertEqual(len(home_screen._drawing(get_system_config())[0].split('|')), 1)

    def test_the_name_follows_the_language(self):
        manifest = home_screen.manifest(get_system_config(), 'ar')
        self.assertEqual((manifest['name'], manifest['dir']), ('خدمات المواطنين', 'rtl'))

    def test_a_logo_is_drawn_whole_in_the_middle(self):
        self.store('logo', picture(size=(600, 200), margin=20))
        icon = self.icon(self.manifest()['icons'][2]['src']).convert('RGB')
        blue = [(x, y) for x in range(0, 512, 4) for y in range(0, 512, 4) if icon.getpixel((x, y))[2] > 140 and icon.getpixel((x, y))[0] < 60]
        self.assertAlmostEqual(min(x for x, _y in blue), (1 - 0.66) / 2 * 512, delta=5)
        self.assertAlmostEqual((min(y for _x, y in blue) + max(y for _x, y in blue)) / 2, 256, delta=5)
        self.assertEqual(icon.getpixel((1, 1)), (255, 255, 255))

    def test_a_small_icon_gives_way_to_a_large_logo(self):
        self.store('logo', picture(size=(500, 500), colour=(200, 0, 0, 255)))
        self.store('favicon', picture(size=(32, 32), colour=(0, 200, 0, 255)), 'icon.png')
        config = get_system_config()
        self.assertEqual(home_screen._best_picture(config).size, (500, 500))
        self.store('favicon', picture(size=(192, 192), colour=(0, 200, 0, 255)), 'icon.png')
        self.assertEqual(home_screen._best_picture(get_system_config()).size, (192, 192))

    def test_a_white_logo_gets_a_dark_ground(self):
        self.store('logo', self.ring())
        ground = self.icon(self.manifest()['icons'][2]['src']).getpixel((2, 2))
        self.assertLess(sum(ground[:3]), 3 * 160)

    @staticmethod
    def ring():
        from PIL import ImageDraw

        image = Image.new('RGBA', (400, 400), (0, 0, 0, 0))
        ImageDraw.Draw(image).ellipse((40, 40, 360, 360), outline=(255, 255, 255, 255), width=60)
        output = io.BytesIO()
        image.save(output, format='PNG')
        return output.getvalue()

    def test_a_lost_or_damaged_file_falls_back_to_the_own_logo(self):
        self.store('logo', picture())
        Path(self.row.logo_asset.file.path).write_bytes(b'not a picture')
        self.assertEqual(home_screen._best_picture(get_system_config()).size, (512, 512))

    def test_a_change_gives_new_addresses_and_the_old_ones_end(self):
        first = self.manifest()['icons'][0]['src']
        self.row.system_names = {'en': 'Another name'}
        self.row.save()
        cache.clear()
        self.assertNotEqual(self.manifest()['icons'][0]['src'], first)
        with mock.patch.object(home_screen, 'draw_icon', side_effect=AssertionError('drawn')):
            self.assertEqual(self.client.get(first).status_code, 404)
        self.assertEqual(self.client.get(first.replace('192.png', 'en.webmanifest')).status_code, 404)

    def test_each_icon_is_drawn_once(self):
        address = self.manifest()['icons'][0]['src']
        self.icon(address)
        with mock.patch.object(home_screen, 'draw_icon', side_effect=AssertionError('drawn again')):
            self.icon(address)
        self.assertEqual(self.client.get(address.replace('192.png', '64.png')).status_code, 404)

    def test_a_vector_logo_of_the_project_is_linked_as_it_is(self):
        config = {**get_system_config(), 'logo_url': '/static/brand.svg', 'favicon_url': '/static/brand.svg?v=1'}
        self.assertEqual(home_screen.manifest(config, 'en')['icons'], [
            {'src': '/static/brand.svg?v=1', 'sizes': 'any', 'type': 'image/svg+xml'}])
        self.assertEqual(home_screen.links(config, 'en')['touch_icon'], '')

    def test_what_the_project_adds_itself_is_not_added_twice(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'dlux/includes/custom_head.html'
            target.parent.mkdir(parents=True)
            target.write_text('<link rel="manifest" href="/own.webmanifest"><meta name="theme-color" content="#123456">')
            with override_settings(TEMPLATES=[{**settings.TEMPLATES[0], 'DIRS': [folder]}]):
                head = self.head()
        self.assertEqual(re.findall(r'<link rel="manifest" href="([^"]+)"', head), ['/own.webmanifest'])
        self.assertEqual(re.findall(r'<meta name="theme-color" content="([^"]+)"', head), ['#123456'])
        self.assertIn('apple-touch-icon', head)

    def test_the_addresses_answer_before_the_first_setup(self):
        address = self.manifest()['icons'][0]['src']
        SystemSettings.objects.filter(pk=1).update(is_configured=False)
        cache.clear()
        self.assertEqual(self.client.get(address).status_code, 200)

    def test_a_signed_in_page_has_them_and_the_public_shell_on_request(self):
        user = get_user_model().objects.create_superuser('boss', password='x')
        self.client.force_login(user)
        self.assertIn('rel="manifest"', self.head(reverse('user_profile')))
        from django.template import engines
        from django.test import RequestFactory

        request = RequestFactory().get('/')
        request.user, request.session = user, {}
        def public(block=''):
            return engines['django'].from_string("{% extends 'dlux/public_base.html' %}{% load dlux_tags %}" + block).render({}, request)

        # Strangers may not reach /sys/ through the project's proxy.
        html = public()
        self.assertNotIn('/sys/', html.split('</head>')[0])
        self.assertNotIn('rel="manifest"', html)
        self.assertNotIn('apple-touch-icon', html)
        self.assertNotIn('data-dlux', html.split('</head>')[0])
        self.assertEqual(html.count('name="theme-color"'), 1)
        html = public('{% block home_screen %}{% dlux_home_screen colour=dlux_public.theme.color %}{% endblock %}')
        self.assertEqual(html.count('rel="manifest"'), 1)
        self.assertEqual(html.count('name="theme-color"'), 1)
