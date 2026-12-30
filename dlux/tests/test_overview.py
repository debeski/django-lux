"""The Overview (dlux/views/overview.py): what needs attention, sign-ins, the state of the site and
the person's own activity. Its pins: test_option_pins.py."""

import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from dlux.links import profile_address
from dlux.models import ActivityLog, PublicRegistration, SystemSettings
from dlux.system.constants import REGISTRATION_STATUS_PENDING_APPROVAL
from dlux.translations import get_strings
from dlux.updater.service import get_ui_state
from dlux.views import options as options_views
from dlux.views import overview
from dlux.views.profile import user_profile

PASSWORD = 'pw-for-tests-only'
SERVICES = ('database', 'cache', 'api', 'tasks', 'email')
MATTER = re.compile(r'<li><a href="([^"]+)"><i class="[^"]+" aria-hidden="true"></i><span>([^<]+)</span>')
CHROME, FIREFOX = 'Mozilla/5.0 (Macintosh) Chrome/120', 'Mozilla/5.0 (Windows NT 10.0) Firefox/130.0'


class OverviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        row = SystemSettings.load()
        row.is_configured = True
        row.save()
        cls.user = get_user_model().objects.create_user('ada', 'ada@example.com', PASSWORD)

    def setUp(self):
        cache.clear()
        self.strings = get_strings()
        self.offered = {'email': False, 'phone': False, 'totp': True}
        for target, answer in (
            ('get_2fa_config', lambda: self.offered), ('email_flow_ready', lambda status: self.mail),
        ):
            patcher = patch.object(overview, target, side_effect=answer)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.mail = True
        self.client.force_login(self.user)

    def page(self):
        response = self.client.get(reverse('account_overview'))
        self.assertEqual(response.status_code, 200)
        self.html = response.content.decode()
        return response

    def matters(self):
        self.page()
        return MATTER.findall(self.html)

    def profile(self, **values):
        type(self.user.profile).objects.filter(user=self.user).update(**values)

    def configure(self, **values):
        row = SystemSettings.load()
        row.profile_config = {**(row.profile_config or {}), **values}
        row.save()
        cache.clear()
        self.client.force_login(self.user)

    def promote(self, **fields):
        get_user_model().objects.filter(pk=self.user.pk).update(**fields)

    def test_it_has_an_address_of_its_own_for_signed_in_people(self):
        self.assertEqual(reverse('account_overview'), '/accounts/overview/')
        self.assertEqual(reverse('options_view'), '/sys/options/')
        self.page()
        self.client.logout()
        self.assertEqual(self.client.get(reverse('account_overview')).status_code, 302)

    def test_two_factor_is_a_matter_only_where_the_site_offers_it(self):
        no_2fa = (profile_address('security'), self.strings['overview_no_2fa'])
        self.assertEqual(self.matters(), [no_2fa])
        self.assertNotIn(self.strings['overview_all_good'], self.html)
        self.offered = {'email': False, 'phone': False, 'totp': False}
        self.assertEqual(self.matters(), [])
        self.assertIn(self.strings['overview_all_good'], self.html)

    def test_backup_codes_and_email(self):
        security = profile_address('security')
        self.profile(is_totp_2fa_enabled=True, backup_codes=[])
        self.assertEqual(self.matters(), [(security, self.strings['overview_no_backup_codes'])])
        self.profile(backup_codes=['hash'])
        self.assertEqual(self.matters(), [])
        self.promote(email='')
        self.assertEqual(self.matters(), [(profile_address(), self.strings['overview_no_email'])])
        self.mail = False
        self.assertEqual(self.matters(), [])

    def test_the_setting_hides_the_matters_of_the_account_only(self):
        self.promote(is_superuser=True, is_staff=True)
        PublicRegistration.objects.create(
            user=get_user_model().objects.create_user('new', 'new@example.com'), email='new@example.com',
            token_hash='x', expires_at=timezone.now() + timedelta(days=1), status=REGISTRATION_STATUS_PENDING_APPROVAL)
        waiting = (reverse('pending_registrations'), f"{self.strings['pending_registrations']}: 1")
        self.assertEqual([text for _url, text in self.matters()], [self.strings['overview_no_2fa'], waiting[1]])
        self.configure(security_nudges='off')
        self.assertEqual(self.matters(), [waiting])

    def test_a_waiting_update_is_for_superusers(self):
        ready = {**get_ui_state(), 'enabled': True, 'latest_compatible': True, 'latest_version': '99.0.0'}
        image = {'available': True, 'local_build': False}
        panel = f"{reverse('options_view')}#dlux-option-admin-panel"
        self.profile(is_totp_2fa_enabled=True, backup_codes=['hash'])
        with patch('dlux.updater.service.get_ui_state', return_value=ready) as asked, \
                patch('dlux.updater.image_update.image_update_metadata', return_value=image):
            self.assertEqual(self.matters(), [])
            asked.assert_not_called()
            self.promote(is_superuser=True, is_staff=True)
            self.assertEqual(self.matters(), [
                (panel, self.strings['overview_dlux_update'].replace('{version}', '99.0.0')), (panel, self.strings['dlux_update_image'])])
            image['local_build'] = True
            ready['latest_version'] = ready['active_version']
            self.assertEqual(self.matters(), [])

    def test_the_state_of_the_site_is_for_those_who_see_system_info(self):
        probes = {name: patch.object(options_views, f'_get_{name}_service', wraps=getattr(options_views, f'_get_{name}_service')).start()
                  for name in SERVICES}
        self.addCleanup(patch.stopall)
        for fields, permissions, sees in (
            ({}, (), False), ({}, ('view_reports',), False), ({'is_staff': True}, (), False),
            ({'is_staff': True}, ('manage_scopes',), True), ({'is_staff': True, 'is_superuser': True}, (), True),
        ):
            self.promote(**{'is_staff': False, 'is_superuser': False, **fields})
            self.user.user_permissions.set(Permission.objects.filter(content_type__app_label='dlux', codename__in=permissions))
            for probe in probes.values():
                probe.reset_mock()
            with self.subTest(fields=fields, permissions=permissions):
                self.page()
                self.assertEqual('data-overview-part="site"' in self.html, sees)
                self.assertEqual({probe.called for probe in probes.values()}, {sees})
                self.assertEqual('dlux-admin-tile--status' in self.client.get(reverse('options_view')).content.decode(), sees)
        self.page()
        self.assertIn(f"<dt>{self.strings['database']}</dt>", self.html)

    def sign_in(self, agent):
        self.client.logout()
        answer = self.client.post(reverse('login'), {'username': 'ada', 'password': PASSWORD}, HTTP_USER_AGENT=agent)
        self.assertEqual(answer.status_code, 302)
        return ActivityLog.objects.filter(created_by=self.user, action='LOGIN').latest('pk')

    def test_this_and_the_latest_other_sign_in(self):
        first = self.sign_in(FIREFOX)
        ActivityLog.objects.filter(pk=first.pk).update(created_at=timezone.now() - timedelta(days=3))
        self.sign_in(CHROME)
        response = self.client.get(reverse('account_overview'), HTTP_USER_AGENT=CHROME)
        this, other = response.context['this_sign_in'], response.context['other_sign_in']
        self.assertEqual((this['device'], other['device']), ('Chrome on macOS', 'Firefox on Windows'))
        self.assertLess(timezone.now() - this['at'], timedelta(minutes=1))
        self.assertGreater(timezone.now() - other['at'], timedelta(days=2))
        # One in another browser after this one is the latest.
        ActivityLog.objects.create(created_by=self.user, action='LOGIN', model_name='auth', user_agent=CHROME.replace('Macintosh', 'Android'))
        ActivityLog.objects.filter(action='LOGIN', user_agent__contains='Android').update(created_at=timezone.now() + timedelta(minutes=5))
        response = self.client.get(reverse('account_overview'), HTTP_USER_AGENT=CHROME)
        self.assertEqual(response.context['other_sign_in']['device'], 'Chrome on Android')
        # Somebody else's never shows.
        ActivityLog.objects.filter(action='LOGIN').update(created_by=get_user_model().objects.create_user('eve', password=PASSWORD))
        self.assertIsNone(self.page().context['other_sign_in'])
        self.assertIn(self.strings['overview_no_other_sign_in'], self.html)

    def test_another_sign_in_of_the_same_minute_shows(self):
        theirs = self.sign_in(FIREFOX)
        log, now = ActivityLog.objects.filter(action='LOGIN'), timezone.now()
        log.filter(pk=theirs.pk).update(created_at=now - timedelta(seconds=30), ip_address='203.0.113.9')
        ours = self.sign_in(CHROME)
        other = self.page().context['other_sign_in']
        self.assertEqual((other['device'], other['ip_address']), ('Firefox on Windows', '203.0.113.9'))
        self.assertIn('203.0.113.9', self.html)
        # The same browser and address a moment later, too.
        log.filter(pk=theirs.pk).update(created_at=now + timedelta(seconds=5), user_agent=ours.user_agent, ip_address=ours.ip_address)
        self.assertEqual(self.page().context['other_sign_in']['at'], now + timedelta(seconds=5))
        # A session that does not know its entry leaves out the one nearest to its beginning.
        session = self.client.session
        del session['dlux_sign_in_entry']
        session.save()
        self.assertEqual(self.page().context['other_sign_in']['at'], now + timedelta(seconds=5))
        log.filter(pk=theirs.pk).delete()
        self.assertIsNone(self.page().context['other_sign_in'])

    def test_a_sign_in_that_was_not_logged_hides_no_other(self):
        theirs = self.sign_in(FIREFOX)
        with patch('dlux.signals.log_audit_event', return_value=None):
            self.client.logout()
            self.client.post(reverse('login'), {'username': 'ada', 'password': PASSWORD}, HTTP_USER_AGENT=CHROME)
        self.assertEqual(ActivityLog.objects.filter(action='LOGIN').latest('pk').pk, theirs.pk)
        self.assertEqual(self.page().context['other_sign_in']['device'], 'Firefox on Windows')

    def test_a_session_from_before_the_mark(self):
        session = self.client.session
        session.pop('dlux_signed_in', None)
        now = timezone.now()
        session['dlux_device'] = {
            'first_seen': (now - timedelta(hours=2)).isoformat(), 'last_seen': now.isoformat(), 'ip_address': '192.0.2.7'}
        session.save()
        this = self.page().context['this_sign_in']
        self.assertGreater(timezone.now() - this['at'], timedelta(hours=1))
        self.assertIn('192.0.2.7', self.html)

    def test_the_activity_follows_its_setting_and_the_totals_stay(self):
        ActivityLog.objects.create(created_by=self.user, action='CREATE', model_name='Mounted App Entry')
        self.page()
        self.assertIn('activity-timeline', self.html)
        self.configure(show_activity_feed=False)
        self.assertEqual(self.page().context['stats'], {'total_actions': 1, 'docs_created': 1, 'total_edits': 0, 'total_downloads': 0})
        self.assertNotIn('activity-timeline', self.html)

    def test_it_reads_little(self):
        for index in range(30):
            ActivityLog.objects.create(created_by=self.user, action='CREATE', model_name=f'Entry {index % 3}')
        self.page()
        with CaptureQueriesContext(connection) as captured, \
                patch('dlux.views.profile._profile_sessions_for_user') as sessions:
            self.page()
        sessions.assert_not_called()
        self.assertLessEqual(len(captured), 25, '\n'.join(query['sql'][:160] for query in captured))

    def test_closed_while_a_password_is_due(self):
        self.profile(preferences={'force_password_change': True})
        self.assertRedirects(
            self.client.get(reverse('account_overview')), f"{reverse('user_profile')}?force_password_change=1")

    def test_both_languages(self):
        for lang in ('en', 'ar'):
            self.profile(preferences={'language': lang})
            strings = get_strings(lang)
            with self.subTest(lang=lang):
                self.page()
                for key in ('options_tab_overview', 'overview_attention', 'pins_title', 'overview_sign_ins', 'overview_this_sign_in',
                            'overview_other_sign_in', 'stats_recent_activity'):
                    self.assertIn(strings[key], self.html)

    def test_the_preview_of_the_profile_step_shows_it_above_the_sections(self):
        self.promote(is_superuser=True, is_staff=True)
        request = RequestFactory().get(reverse('user_profile'))
        request.user, request.session = get_user_model().objects.get(pk=self.user.pk), self.client.session
        request.dlux_preview = {'token': 'x'}
        html = user_profile(request).content.decode()
        for part in ('data-overview-part="attention"', 'data-overview-part="activity"', 'completeness-container', 'profile-session-list'):
            self.assertIn(part, html)
        self.assertNotIn('data-overview-part="pins"', html)
