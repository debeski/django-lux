"""Sidebar audience: while the sidebar is on, everyone sees it, or only staff and superusers."""

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.test import RequestFactory, TestCase

from dlux.context_processors import dlux_context
from dlux.forms import SystemSettingsForm
from dlux.models import SystemSettings
from dlux.search import search_components
from dlux.system.constants import SETUP_STEP_SIDEBAR
from dlux.system.normalizers import normalize_sidebar_behavior
from dlux.utils.authorization import sidebar_shown_to

User = get_user_model()


def _store_sidebar(**changes):
    settings_obj = SystemSettings.load()
    settings_obj.is_configured = True
    settings_obj.sidebar_config = {**(settings_obj.sidebar_config or {}), **changes}
    settings_obj.save()
    cache.clear()


class SidebarAudienceNormalizerTests(TestCase):
    def test_defaults_to_everyone_and_keeps_only_known_values(self):
        self.assertEqual(normalize_sidebar_behavior({})['audience'], 'everyone')
        self.assertEqual(normalize_sidebar_behavior({'audience': 'staff'})['audience'], 'staff')
        self.assertEqual(normalize_sidebar_behavior({'audience': 'members'})['audience'], 'everyone')


class SidebarShownToTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user('audience-member', password='pw-123456789')
        self.staff = User.objects.create_user('audience-staff', password='pw-123456789', is_staff=True)
        self.root = User.objects.create_superuser('audience-root', password='pw-123456789')
        self.root.is_staff = False
        self.root.save(update_fields=['is_staff'])

    def test_staff_audience_shows_it_to_staff_and_superusers_only(self):
        config = {'enabled': True, 'audience': 'staff'}
        self.assertFalse(sidebar_shown_to(self.member, config))
        self.assertFalse(sidebar_shown_to(AnonymousUser(), config))
        self.assertTrue(sidebar_shown_to(self.staff, config))
        self.assertTrue(sidebar_shown_to(self.root, config))

    def test_everyone_and_switched_off_behave_as_before(self):
        self.assertTrue(sidebar_shown_to(self.member, {'enabled': True, 'audience': 'everyone'}))
        self.assertTrue(sidebar_shown_to(self.member, {'enabled': True}))
        self.assertFalse(sidebar_shown_to(self.staff, {'enabled': False, 'audience': 'staff'}))


class SidebarAudienceContextTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user('ctx-member', password='pw-123456789')
        self.staff = User.objects.create_user('ctx-staff', password='pw-123456789', is_staff=True)

    def _context(self, user):
        request = RequestFactory().get('/somewhere/')
        request.user = user
        request.session = {}
        request.resolver_match = SimpleNamespace(url_name='somewhere')
        return dlux_context(request)

    def test_a_standard_user_gets_no_sidebar_or_its_controls_under_staff_only(self):
        _store_sidebar(enabled=True, audience='staff')
        context = self._context(self.member)
        self.assertFalse(context['sidebar_enabled'])
        self.assertFalse(context['dlux_show_sidebar'])
        self.assertFalse(context['sidebar_density_picker_enabled'])
        staff_context = self._context(self.staff)
        self.assertTrue(staff_context['sidebar_enabled'])
        self.assertTrue(staff_context['dlux_show_sidebar'])

    def test_everyone_keeps_the_sidebar_for_a_standard_user(self):
        _store_sidebar(enabled=True, audience='everyone')
        self.assertTrue(self._context(self.member)['dlux_show_sidebar'])


class SidebarAudienceSearchTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user('search-member', password='pw-123456789')
        self.staff = User.objects.create_user('search-staff', password='pw-123456789', is_staff=True)

    def _offers_density(self, user):
        return any(entry['url'].endswith('#dlux-option-sidebar-density') for entry in search_components(user, 'sidebar'))

    def test_the_sidebar_density_card_is_offered_only_to_who_sees_the_sidebar(self):
        _store_sidebar(enabled=True, audience='staff', allow_user_density=True)
        self.assertFalse(self._offers_density(self.member))
        self.assertTrue(self._offers_density(self.staff))
        _store_sidebar(audience='everyone')
        self.assertTrue(self._offers_density(self.member))


class SidebarAudienceFormTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('form-admin', password='pw-123456789')

    def _save_sidebar_step(self, **data):
        request = RequestFactory().post(f'/?step={SETUP_STEP_SIDEBAR}', data)
        request.user = self.admin
        form = SystemSettingsForm(data=data, instance=SystemSettings.load(), request=request, user=self.admin)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        cache.clear()
        return SystemSettings.load().sidebar_config

    def test_the_sidebar_step_stores_the_audience_and_other_steps_keep_it(self):
        _store_sidebar(enabled=True)
        stored = self._save_sidebar_step(sidebar_enabled='on', sidebar_audience='staff')
        self.assertEqual(stored['audience'], 'staff')
        form = SystemSettingsForm(instance=SystemSettings.load())
        self.assertEqual(form.initial['sidebar_audience'], 'staff')

        from dlux.system.constants import SETUP_STEP_LAYOUT
        request = RequestFactory().post(f'/?step={SETUP_STEP_LAYOUT}', {'zebra_striping': 'on'})
        request.user = self.admin
        other = SystemSettingsForm(data={'zebra_striping': 'on'}, instance=SystemSettings.load(), request=request, user=self.admin)
        self.assertTrue(other.is_valid(), other.errors)
        other.save()
        self.assertEqual(SystemSettings.load().sidebar_config['audience'], 'staff')
