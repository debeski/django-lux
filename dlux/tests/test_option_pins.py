"""What a person pins to their Overview (dlux/option_pins.py): who may pin what, what is stored,
and that a pin shows only while its unit is there for the person.
tests-e2e/option_pins.test.mjs pins and orders in a browser."""
from dlux.tests.harness import expect_logs, setup_test_environment

setup_test_environment()

import json
import re
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.db import connection
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from dlux import option_pins, option_units, options
from dlux.models import ActivityLog, Profile, SystemSettings
from dlux.option_units import needs_of
from dlux.tests.test_options_registry import _TEMPLATES
from dlux.translations import get_strings
from dlux.views import options as options_views

PASSWORD = 'pw-for-tests-only'
PINNED = re.compile(r'<div class="dlux-pin[^"]*" data-dlux-sortable-item="([^"]+)"')
UNIT_ID = re.compile(r'data-option-unit="([^"]+)"')
TITLE = re.compile(r'data-dlux-pin="([^"]+)"[^>]* title="([^"]*)"')
TOGGLE = re.compile(r'data-dlux-pin="([^"]+)" aria-pressed="(\w+)" aria-label="([^"]*)"')


@override_settings(TEMPLATES=_TEMPLATES)
class PinTests(TestCase):
    def setUp(self):
        cache.clear()
        options.clear_registry()
        self.addCleanup(options.clear_registry)
        row = SystemSettings.load()
        row.is_configured = True
        row.homepage_config = {**(row.homepage_config or {}), 'allow_user_override': True}
        row.navbar_config = {**(row.navbar_config or {}), 'enabled': True, 'allow_user_mode_override': True}
        row.extra_config = {**(row.extra_config or {}), 'scanlink': {'enabled': True}}
        row.save()
        self.row = row
        cache.clear()
        options.register_app_settings(namespace='shop.extras', title='Extras', fields=[{'name': 'enabled'}])
        options.register_app_settings_group(id='shop', title='Shop')
        options.register_app_settings(namespace='shop.rows', title='Rows', group='shop', fields=[{'name': 'enabled'}])
        self.card('shop.open', title='Open to all')
        self.card('shop.reports', title='For readers', permission='dlux.view_reports')
        self.card('shop.owner', title='For the owner', superuser_only=True)
        create = get_user_model().objects.create_user
        self.people = {
            'admin': get_user_model().objects.create_superuser('admin', 'admin@example.com', PASSWORD),
            'staff': create('staff', password=PASSWORD, is_staff=True),
            'member': create('member', password=PASSWORD),
            'reader': create('reader', password=PASSWORD),
        }
        self.people['reader'].user_permissions.add(
            Permission.objects.get(content_type__app_label='dlux', codename='view_reports'))
        self.sign_in('member')

    def card(self, card_id, **kwargs):
        options.register_card(id=card_id, template_name='options_test_card.html',
                              context_builder=lambda request: {'greeting': 'hello'}, **kwargs)

    def sign_in(self, name):
        self.user = get_user_model().objects.get(username=name)
        self.client.force_login(self.user)

    def request(self):
        request = RequestFactory().get('/')
        request.user, request.session = get_user_model().objects.get(pk=self.user.pk), {}
        return request

    def change(self, change, *ids, status=200):
        answer = self.client.post(reverse('update_pins'), json.dumps({'change': change, 'ids': list(ids)}), content_type='application/json')
        self.assertEqual(answer.status_code, status, answer.content)
        return answer.json()

    def stored(self, pins=None):
        if pins is not None:
            Profile.objects.filter(user=self.user).update(pins=pins)
        return Profile.objects.get(user=self.user).pins

    def page(self, name='account_overview'):
        response = self.client.get(reverse(name))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def shown(self):
        html = self.page()
        pins = PINNED.findall(html)
        self.assertEqual(UNIT_ID.findall(html), pins)
        return pins

    def test_add_remove_and_order(self):
        self.assertEqual(self.change('add', 'option:theme'), {'success': True, 'pins': ['option:theme']})
        self.change('add', 'option:language', 'card:shop.open')
        self.change('add', 'option:theme')
        self.assertEqual(self.stored(), ['option:theme', 'option:language', 'card:shop.open'])
        self.change('order', 'card:shop.open', 'option:theme', 'option:language')
        self.assertEqual(self.shown(), ['card:shop.open', 'option:theme', 'option:language'])
        self.change('remove', 'option:theme')
        self.assertEqual(self.shown(), ['card:shop.open', 'option:language'])
        self.assertEqual(self.change('clear'), {'success': True, 'pins': []})
        self.assertEqual((self.stored(), self.shown()), ([], []))

    def test_an_order_can_neither_add_nor_lose_a_pin(self):
        self.stored(['option:theme', 'option:language', 'option:typography'])
        self.change('order', 'option:typography', 'option:modal-size', 'step:branding', 'option:typography', 'no such')
        self.assertEqual(self.stored(), ['option:typography', 'option:theme', 'option:language'])

    def test_who_may_pin_what(self):
        own, reports = {'option:theme', 'option:accessibility.invert', 'card:shop.open'}, {'card:shop.reports'}
        owner = {'card:shop.owner', 'step:branding', 'action:operations', 'settings:shop.extras', 'settings-group:shop'}
        for name, allowed in (('member', own), ('staff', own), ('reader', own | reports), ('admin', own | reports | owner)):
            self.sign_in(name)
            for unit_id in own | reports | owner:
                with self.subTest(person=name, unit=unit_id):
                    self.change('add', unit_id, status=200 if unit_id in allowed else 400)
            self.assertEqual(set(self.stored()), allowed)
            self.assertEqual(set(self.shown()), allowed)

    def test_what_is_refused(self):
        self.sign_in('admin')
        refused = get_strings()['pins_unknown']
        for unit_id in ('', 'option:nothing', 'option:accessibility', 'card:none', 'step:99', 'action:export-settings', 'system-info', 'updates'):
            with self.subTest(unit=unit_id):
                self.assertEqual(self.change('add', unit_id, status=400), {'success': False, 'message': refused})
        # One that is refused takes the others with it.
        self.change('add', 'option:theme', 'option:nothing', status=400)
        self.change('add', status=400)
        for body in ('', '[]', '{', '{"change": "add", "ids": "option:theme"}', '{"change": "add", "ids": [1]}', '{"change": ["add"], "ids": []}',
                     '{"change": "steal", "ids": []}', json.dumps({'change': 'add', 'ids': ['x'] * 201})):
            with self.subTest(body=body[:40]):
                answer = self.client.post(reverse('update_pins'), body, content_type='application/json')
                self.assertEqual((answer.status_code, answer.json()['message']), (400, get_strings()['pins_not_saved']))
        self.assertIsNone(self.stored())
        self.assertEqual(self.client.get(reverse('update_pins')).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('update_pins')).status_code, 302)

    def test_a_pin_is_gone_with_its_permission_and_back_with_it(self):
        self.sign_in('reader')
        self.change('add', 'option:theme', 'card:shop.reports', 'option:language')
        permission = self.user.user_permissions.get()
        self.user.user_permissions.clear()
        self.assertEqual(self.shown(), ['option:theme', 'option:language'])
        self.assertNotIn('For readers', self.page())
        self.assertEqual(self.change('order', 'option:language', 'option:theme')['pins'], ['option:language', 'option:theme'])
        self.assertEqual(self.stored(), ['option:language', 'card:shop.reports', 'option:theme'])
        self.change('add', 'option:typography')
        self.user.user_permissions.add(permission)
        self.assertEqual(self.shown(), ['option:language', 'card:shop.reports', 'option:theme', 'option:typography'])
        self.user.user_permissions.clear()
        self.change('clear')
        self.assertEqual(self.stored(), [])

    def test_a_pin_is_gone_with_its_app_or_setting(self):
        self.change('add', 'card:shop.open', 'option:theme', 'option:scanlink')
        options.unregister_card('shop.open')
        self.row.extra_config = {**self.row.extra_config, 'scanlink': {'enabled': False}}
        self.row.save()
        cache.clear()
        self.assertEqual(self.shown(), ['option:theme'])
        self.assertEqual(len(self.stored()), 3)

    def test_nothing_that_was_stored_otherwise_breaks_the_page(self):
        for pins in ({'a': 1}, 'option:theme', [None, 3, ['option:theme'], '', 'step:branding', 'option:theme', 'option:theme'], []):
            with self.subTest(pins=pins):
                self.stored(pins)
                self.assertEqual(self.shown(), ['option:theme'] if isinstance(pins, list) and pins else [])
        self.change('add', 'option:language')

    def test_forty_can_be_seen_and_the_unseen_do_not_count(self):
        self.sign_in('admin')
        with patch.object(option_pins, 'SHOWN_LIMIT', 3), patch.object(option_pins, 'KEPT_LIMIT', 5):
            self.stored(['gone:1', 'gone:2', 'option:theme', 'gone:3'])
            self.change('add', 'option:language', 'option:typography')
            self.assertEqual(self.stored(), ['gone:2', 'option:theme', 'gone:3', 'option:language', 'option:typography'])
            answer = self.change('add', 'option:modal-size', status=400)
            self.assertEqual(answer['message'], get_strings()['pins_full'])
            self.change('add', 'option:theme')
        self.assertEqual(option_pins.SHOWN_LIMIT, 40)
        self.assertIn('40', get_strings('en')['pins_full'])
        self.assertIn('40', get_strings('ar')['pins_full'])

    def test_a_change_writes_the_pins_alone_and_no_log_entry(self):
        self.user.profile.preferences = {'theme': 'dark'}
        self.user.profile.save()
        before = ActivityLog.objects.count()
        with CaptureQueriesContext(connection) as captured:
            self.change('add', 'option:theme')
        writes = [query['sql'] for query in captured if query['sql'].startswith('UPDATE "dlux_profile"')]
        self.assertEqual(len(writes), 1)
        self.assertRegex(writes[0], r'^UPDATE "dlux_profile" SET "pins" = [^,]* WHERE')
        self.assertEqual(ActivityLog.objects.count(), before)
        with CaptureQueriesContext(connection) as captured:
            self.change('add', 'option:theme')
        self.assertFalse([query for query in captured if query['sql'].startswith('UPDATE "dlux_profile"')])
        self.client.post(reverse('reset_preferences'), '{}', content_type='application/json')
        self.assertEqual(self.stored(), ['option:theme'])
        self.assertNotIn('pins', self.client.get(reverse('user_profile')).context['user_preferences'])

    def test_each_unit_pinned_alone_brings_what_it_needs(self):
        probes = [patch.object(options_views, f'_get_{name}_service', return_value=None) for name in ('database', 'cache', 'api', 'tasks', 'email')]
        for probe in probes:
            probe.start()
            self.addCleanup(probe.stop)
        for name in ('admin', 'member'):
            self.sign_in(name)
            units = option_pins.pinnable_units(self.request())
            self.assertGreater(len(units), {'admin': 45, 'member': 15}[name])
            for unit_id, unit in units.items():
                with self.subTest(person=name, unit=unit_id):
                    self.stored([unit_id])
                    html = self.page()
                    self.assertEqual((PINNED.findall(html), UNIT_ID.findall(html)), ([unit_id], [unit_id]))
                    needs = needs_of([unit])
                    for file in (*needs.settings_styles, *needs.styles, *needs.scripts, 'dlux/system/js/option_pins.js'):
                        self.assertEqual(len(re.findall(rf'(?:href|src)="[^"]*{re.escape(file)}[?"]', html)), 1, file)
                    ids = re.findall(r'\sid="([^"]+)"', html)
                    self.assertEqual({one for one in ids if ids.count(one) > 1}, set())
                    self.assertEqual([found[:2] for found in TOGGLE.findall(html)], [(unit_id, 'true')])

    def test_all_units_at_once(self):
        self.sign_in('admin')
        every = list(option_pins.pinnable_units(self.request()))
        with patch.object(option_pins, 'SHOWN_LIMIT', 100):
            self.change('add', *every)
            self.assertEqual(self.shown(), every)
            html = self.page()
        self.assertLess(html.rindex('dlux/system/js/data_reset.js'), html.index('dlux/system/js/options.js'))

    @expect_logs(('dlux', 'ERROR'))
    def test_a_project_card_that_fails_is_left_out(self):
        def boom(request):
            raise RuntimeError('broken')

        options.register_card(id='shop.broken', title='Broken', template_name='options_test_card.html', context_builder=boom)
        self.stored(['card:shop.broken', 'option:theme'])
        self.assertEqual(self.shown(), ['option:theme'])
        self.assertEqual(len(self.stored()), 2)
        # Alone, the page is the one without pins.
        for pins, empty in ((['card:shop.broken'], True), (['option:theme'], False)):
            self.stored(pins)
            html = self.page()
            with self.subTest(pins=pins):
                self.assertEqual('<div class="dlux-pins"' in html, not empty)
                self.assertEqual(bool(re.search(r'data-dlux-pins-empty hidden', html)), not empty)
                self.assertEqual(bool(re.search(r'data-dlux-pins-clear [^>]*hidden>', html)), empty)

    def test_the_icon_on_options_in_each_style(self):
        self.sign_in('admin')
        self.stored(['option:theme', 'option:accessibility.invert', 'card:shop.open', 'step:branding'])
        accessibility = ' '.join(unit.id for unit in option_units.PERSONAL_UNITS if unit.card == 'accessibility')
        assist = 'option:autofill.related option:autofill.sticky'
        for style in ('compact', 'cards', 'tabs'):
            self.row.layout_config, self.row.options_style_rev = {**(self.row.layout_config or {}), 'options_style': style}, 1
            self.row.save()
            cache.clear()
            with self.subTest(style=style):
                html = self.page('options_view')
                found = {ids: state for ids, state, _label in TOGGLE.findall(html)}
                self.assertEqual(set(' '.join(found).split()), set(option_pins.pinnable_units(self.request())))
                self.assertEqual(sum(len(ids.split()) for ids in found), len(set(' '.join(found).split())))
                self.assertEqual((accessibility in found, assist in found), (style != 'compact',) * 2)
                self.assertEqual({ids for ids, state in found.items() if state == 'true'}, {
                    'option:theme', 'card:shop.open', 'step:branding', *(['option:accessibility.invert'] if style == 'compact' else [])})
                self.assertEqual({ids for ids, state in found.items() if state == 'mixed'}, set() if style == 'compact' else {accessibility})
                self.assertNotIn('action:export-settings', found)
                # The heading is the name of the tab in the Tabs style.
                self.assertNotRegex(html, r'<h4[^>]*>(?:(?!</h4>).)*data-dlux-pin')

    def test_the_icon_names_what_it_pins(self):
        for lang in ('en', 'ar'):
            self.user.profile.preferences = {'language': lang}
            self.user.profile.save(update_fields=['preferences'])
            strings = get_strings(lang)
            labels = {ids: label for ids, _state, label in TOGGLE.findall(self.page('options_view'))}
            self.assertEqual(labels['option:theme'], f"{strings['pins_pin']}: {strings['themes']}")
            self.assertEqual(labels['card:shop.open'], f"{strings['pins_pin']}: Open to all")
            self.assertIn(strings['pins_empty'], self.page())
            self.stored(['option:theme'])
            for page in ('options_view', 'account_overview'):
                titles = dict(TITLE.findall(self.page(page)))
                self.assertEqual(titles['option:theme'], strings['pins_unpin'])
                self.assertEqual(titles.get('option:language', strings['pins_pin']), strings['pins_pin'])
            self.stored([])

    def test_a_dangerous_command_looks_like_one(self):
        self.sign_in('admin')
        for unit_id, danger in (('action:reset-data', True), ('action:force-passwords', True), ('step:branding', False)):
            self.stored([unit_id])
            with self.subTest(unit=unit_id):
                self.assertEqual('dlux-system-settings-action--danger' in self.page(), danger)


class PinsAtOnceTests(TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update')
    def test_two_pins_pressed_at_the_same_moment_both_land(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        user = get_user_model().objects.create_superuser('admin', 'admin@example.com', PASSWORD)
        names = [f'x:{number}' for number in range(8)]
        together = Barrier(len(names), timeout=60)

        def pin(name):
            try:
                request = RequestFactory().post('/')
                request.user = get_user_model().objects.get(pk=user.pk)
                together.wait()
                option_pins.change_pins(request, 'add', [name])
            finally:
                connection.close()

        with patch('dlux.option_pins.pinnable_units', return_value=dict.fromkeys(names)), ThreadPoolExecutor(len(names)) as pool:
            list(pool.map(pin, names))
        self.assertCountEqual(Profile.all_objects.get(user=user).pins, names)
