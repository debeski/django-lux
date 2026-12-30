"""The units of the Options page (dlux/option_units.py): who sees which, that a page pays for a
unit only when it draws it, and that it gets every file and window the unit needs once.
tests-e2e/option_units.test.mjs uses each one alone in a browser."""
from dlux.tests.harness import setup_test_environment, expect_logs

setup_test_environment()

import re
from html.parser import HTMLParser
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.staticfiles import finders
from django.core.cache import cache
from django.template import Context, Template
from django.template.loader import get_template
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from dlux import option_units, options
from dlux.models import SystemSettings
from dlux.option_units import Needs, needs_of, visible_units
from dlux.system.constants import SETUP_STEPS
from dlux.tests.test_options_registry import _TEMPLATES
from dlux.translations import get_strings
from dlux.views import options as options_views

User = get_user_model()
BUILT_IN = (*option_units.PERSONAL_UNITS, *option_units.COMMAND_UNITS, *option_units.STEP_UNITS, *option_units.FILE_UNITS)
UNIT_ID = re.compile(r'data-option-unit="([^"]+)"')


class CatalogueTests(SimpleTestCase):
    def test_every_unit_has_its_own_id_and_real_texts_files_and_windows(self):
        ids = [unit.id for unit in BUILT_IN]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual([unit_id for unit_id in ids if unit_id.startswith('option:accessibility.')], [
            f'option:accessibility.{mode}' for mode in ('high-contrast', 'grayscale', 'invert', 'large-text', 'no-animations')])
        texts = {lang: get_strings(lang) for lang in ('en', 'ar')}
        for unit in BUILT_IN:
            with self.subTest(unit=unit.id):
                for lang, strings in texts.items():
                    self.assertTrue(strings.get(unit.title_key), f'{lang}: {unit.title_key}')
                    if unit.description_key:
                        self.assertTrue(strings.get(unit.description_key), f'{lang}: {unit.description_key}')
                for template in (unit.template, *unit.needs.windows):
                    get_template(template)
                for file in (*unit.needs.settings_styles, *unit.needs.styles, *unit.needs.scripts):
                    self.assertIsNotNone(finders.find(file), file)

    def test_every_card_holds_a_unit_and_every_personal_unit_has_a_card(self):
        cards = [card.slug for card in option_units.OPTION_CARDS]
        self.assertEqual(len(cards), len(set(cards)))
        self.assertEqual(set(cards), {unit.card for unit in option_units.PERSONAL_UNITS})

    def test_needs_hold_each_name_once_in_order(self):
        first, second = Needs(styles=('a',), scripts=('x', 'y')), Needs(scripts=('y', 'z'), windows=('w',))
        self.assertEqual(first + second, Needs(styles=('a',), scripts=('x', 'y', 'z'), windows=('w',)))
        self.assertEqual((first + second) - Needs(scripts=('x', 'z')), Needs(styles=('a',), scripts=('y',), windows=('w',)))
        self.assertEqual(needs_of([]), Needs())


class _Alone(HTMLParser):
    """The elements that stand directly in a tile's or chip's wrapper, and any button in a button."""

    def __init__(self, html):
        super().__init__()
        self.open, self.beside, self.nested = [], [], []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if self.open and self.open[-1] == 'dlux-option-action':
            self.beside.append(tag)
        if tag in ('button', 'a') and {'button', 'a'} & set(self.open):
            self.nested.append(tag)
        classes = dict(attrs).get('class') or ''
        self.open.append('dlux-option-action' if 'dlux-option-action' in classes.split() else tag)

    def handle_endtag(self, tag):
        self.open.pop()


@override_settings(TEMPLATES=_TEMPLATES)
class PageTests(TestCase):
    def setUp(self):
        cache.clear()
        options.clear_registry()
        self.addCleanup(options.clear_registry)
        self.row = SystemSettings.load()
        self.row.is_configured = True
        self.row.save()
        cache.clear()
        self.people = {
            'admin': User.objects.create_superuser('admin', 'admin@example.com', 'pw-12345678'),
            'staff': User.objects.create_user('staff', password='pw-12345678', is_staff=True),
            'member': User.objects.create_user('member', password='pw-12345678'),
        }

    def _configure(self, **groups):
        for name, values in groups.items():
            stored = getattr(self.row, name)
            setattr(self.row, name, {**(stored or {}), **values} if isinstance(values, dict) else values)
        self.row.save()
        cache.clear()

    def _request(self, user):
        request = RequestFactory().get('/sys/options/')
        request.user, request.session = user, {}
        return request

    def _page(self, person):
        self.client.force_login(self.people[person])
        return self.client.get(reverse('options_view'))

    def _draw(self, unit, user, **context):
        request = self._request(user)
        context = Context({'request': request, 'DLUX_STRINGS': get_strings('en'), 'unit': unit, **context})
        return Template('{% load dlux_tags %}{% dlux_option_unit unit %}').render(context)

    def test_who_sees_which(self):
        personal = {unit.id for unit in option_units.PERSONAL_UNITS} - {
            'option:landing-page', 'option:scanlink', 'option:navbar-mode', 'option:autofill.second_label'}
        for person in ('member', 'staff'):
            self.assertLessEqual(personal - {'option:theme'}, set(visible_units(self._request(self.people[person]))))
            self.assertEqual({key.partition(':')[0] for key in visible_units(self._request(self.people[person]))}, {'option'})
        admin = visible_units(self._request(self.people['admin']))
        self.assertLessEqual({unit.id for unit in (*option_units.COMMAND_UNITS, *option_units.FILE_UNITS)}, set(admin))
        self.assertEqual([key for key in admin if key.startswith('step:')], [f'step:{slug}' for slug, *_rest in SETUP_STEPS])
        self.assertEqual(visible_units(self._request(AnonymousUser())), {})

    def test_options_draws_the_units_the_person_may_see_and_no_other(self):
        options.register_app_settings(namespace='shop.extras', title='Extras', fields=[{'name': 'enabled'}])
        options.register_app_settings_group(id='shop', title='Shop')
        options.register_app_settings(namespace='shop.rows', title='Rows', group='shop', fields=[{'name': 'enabled'}])
        allowed = {'homepage_config': {'allow_user_override': True}, 'navbar_config': {'enabled': True, 'allow_user_mode_override': True},
                   'extra_config': {'scanlink': {'enabled': True}}, 'theme_picker_location': 'disabled',
                   'tables_config': {'second_labels': {'document_files_app.ware': {'name': 'suggest'}}}}
        refused = {'homepage_config': {'allow_user_override': False}, 'navbar_config': {'enabled': False},
                   'extra_config': {'scanlink': {'enabled': False}}, 'allow_user_theme_override': False,
                   'allow_user_language_override': False, 'allow_user_font_override': False,
                   'sidebar_config': {'allow_user_density': False}, 'tables_config': {'second_labels': {}}}
        two_themes = {'allow_user_theme_override': True, 'allowed_themes': ['light', 'dark'], 'theme_picker_location': 'sidebar_toolbar'}
        staff_sidebar = {'sidebar_config': {'allow_user_density': True, 'audience': 'staff'}}
        gone = {}
        for name, settings in (('allowed', allowed), ('refused', refused), ('two themes', two_themes), ('staff sidebar', staff_sidebar)):
            self._configure(**settings)
            for person, user in self.people.items():
                with self.subTest(settings=name, person=person):
                    drawn = UNIT_ID.findall(self._page(person).content.decode())
                    self.assertEqual(len(drawn), len(set(drawn)))
                    self.assertEqual(set(drawn), set(visible_units(self._request(user))))
                    gone[name, person] = {unit.id for unit in option_units.PERSONAL_UNITS} - set(drawn)
        self.assertEqual(gone['allowed', 'member'], set())
        self.assertEqual(gone['refused', 'admin'], {f'option:{slug}' for slug in (
            'landing-page', 'theme', 'language', 'typography', 'navbar-mode', 'sidebar-density', 'scanlink', 'autofill.second_label')})
        self.assertIn('option:theme', gone['two themes', 'member'])
        # A sidebar only staff see leaves the member without its density and the theme switch in it.
        self.assertIn('option:sidebar-density', gone['staff sidebar', 'member'])
        self.assertNotIn('option:sidebar-density', gone['staff sidebar', 'staff'])
        self.assertNotIn('option:theme', gone['staff sidebar', 'member'])

    def test_every_file_and_window_is_on_the_page_once(self):
        self._configure(extra_config={'scanlink': {'enabled': True}})
        for person, user in self.people.items():
            response = self._page(person)
            html = response.content.decode()
            needs = needs_of(visible_units(self._request(user)).values())
            with self.subTest(person=person):
                for file in (*needs.settings_styles, *needs.styles, *needs.scripts):
                    self.assertEqual(len(re.findall(rf'(?:href|src)="[^"]*{re.escape(file)}[?"]', html)), 1, file)
                for window in ('dluxReleaseNotesModal', *(['dluxDataResetModal'] if person == 'admin' else [])):
                    self.assertContains(response, f'id="{window}"', count=1)
        self.assertNotContains(response, 'id="dluxDataResetModal"')

    def test_options_says_it_is_ready_after_its_units_started(self):
        html = self._page('admin').content.decode()
        self.assertLess(html.rindex('dlux/system/js/data_reset.js'), html.index('dlux/system/js/options.js'))
        self.assertLess(html.index('dlux/system/js/option_units.js'), html.index('dlux/system/js/options.js'))

    def test_a_context_is_built_only_when_the_unit_is_drawn(self):
        self._configure(homepage_config={'allow_user_override': True})
        built = []
        options.register_card(id='shop.layout', title='Layout', template_name='options_test_card.html',
                              context_builder=lambda request: built.append(1) or {'greeting': 'hello'})
        member = self.people['member']
        with patch('dlux.discovery.build_user_home_url_options', return_value=[]) as pages:
            units = visible_units(self._request(member))
            needs_of(units.values())
            pages.assert_not_called()
            self.assertEqual(built, [])
            self.assertIn('data-user-home-url-group', self._draw(units['option:landing-page'], member))
            self.assertEqual(pages.call_count, 1)
            self.assertIn('hello', self._draw(units['card:shop.layout'], member))
            self.assertEqual(built, [1])

    def test_a_tile_asks_no_service(self):
        admin = self.people['admin']
        options.register_app_settings(namespace='shop.extras', title='Extras <b>', fields=[{'name': 'enabled'}])
        probes = [patch.object(options_views, f'_get_{name}_service') for name in ('database', 'cache', 'api', 'tasks', 'email', 'drf')]
        spies = [probe.start() for probe in probes]
        self.addCleanup(patch.stopall)
        units = visible_units(self._request(admin))
        self.assertIn('data-dynamic-modal="/sys/settings/step/branding/"', self._draw(units['step:branding'], admin))
        tile = self._draw(units['settings:shop.extras'], admin)
        self.assertIn('data-dynamic-modal="/sys/options/app-settings/shop.extras/"', tile)
        self.assertIn('data-modal-title="Extras &lt;b&gt;"', tile)
        self.assertNotIn('<b>', tile)
        self.assertIn(get_strings('en')['app_settings_default_desc'], tile)
        self.assertFalse(any(spy.called for spy in spies))

    def test_the_action_stands_alone_in_its_wrapper(self):
        admin = self.people['admin']
        units = visible_units(self._request(admin))
        actions = [unit for unit in units.values() if not unit.id.startswith('option:')]
        self.assertEqual(len(actions), len(SETUP_STEPS) + 7)
        for unit in actions:
            for look in ('chip', None):
                with self.subTest(unit=unit.id, look=look):
                    html = Template('{% load dlux_tags %}{% dlux_option_unit unit look=look %}').render(Context({
                        'request': self._request(admin), 'DLUX_STRINGS': get_strings('ar'), 'unit': unit, 'look': look}))
                    found = _Alone(html)
                    self.assertEqual((len(found.beside), found.nested), (1, []))
        html = self._page('admin').content.decode()
        for grid in ('dlux-admin-command-rail" data-admin-command-rail>', 'dlux-admin-settings-grid" data-dlux-reveal-group>'):
            self.assertRegex(html, re.escape(grid) + r'\s*<div class="dlux-option-action[ "]')

    @expect_logs(('dlux', 'ERROR'))
    def test_a_project_card_that_fails_takes_nothing_with_it(self):
        def boom(request):
            raise RuntimeError('broken')

        options.register_card(id='shop.body', title='Body', template_name='options_test_card.html', context_builder=boom)
        options.register_card(id='shop.title', title=boom, template_name='options_test_card.html')
        member = self.people['member']
        units = visible_units(self._request(member))
        self.assertNotIn('card:shop.title', units)
        self.assertEqual(self._draw(units['card:shop.body'], member).strip(), '')

    def test_a_card_only_some_may_see_is_no_unit_for_others(self):
        options.register_card(id='shop.owner', title='Owner', template_name='options_test_card.html', superuser_only=True)
        self.assertIn('card:shop.owner', visible_units(self._request(self.people['admin'])))
        self.assertNotIn('card:shop.owner', visible_units(self._request(self.people['staff'])))
