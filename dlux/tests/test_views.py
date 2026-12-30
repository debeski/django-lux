from django import forms
from django.apps import apps

from dlux.tests.harness import setup_test_environment, expect_logs

setup_test_environment()

from django.test import TestCase, Client, RequestFactory, override_settings
from django.test.utils import CaptureQueriesContext
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.contrib.sessions.models import Session
from django.urls import reverse
from django.core.cache import cache
from django.db import connection
from django.contrib.auth.hashers import check_password, identify_hasher, make_password
from django.utils import timezone
from contextlib import ExitStack
from datetime import timedelta
from importlib import import_module
import json
import os
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dlux.links import profile_address
from dlux.models import GroupProfile, Scope, Section, SystemSettings
from dlux.system.constants import (
    SETUP_STEP_BACKUPS,
    SETUP_STEP_COUNT,
    SETUP_STEP_EMAIL,
    SETUP_STEP_SECURITY,
    SETUP_STEP_SLUGS,
)
from django.utils.html import escape

from dlux.translations import get_strings
from dlux.utils import get_user_management_tier_state_for_user
from dlux.views import options as options_views

User = get_user_model()


class GeneralViewsTests(TestCase):
    def setUp(self):
        cache.clear()
        from dlux.models import SystemSettings

        self.user = User.objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='adminpass123'
        )
        self.client = Client()
        self.client.login(username='admin', password='adminpass123')
        settings = SystemSettings.load()
        settings.is_configured = True
        settings.save()

    def test_options_view_requires_login(self):
        """Test that options_view requires authentication."""
        self.client.logout()
        response = self.client.get(reverse('options_view'))
        self.assertEqual(response.status_code, 302)  # Redirect to login

    def test_options_view_accessible_to_authenticated_user(self):
        """Test that options_view is accessible to authenticated users."""
        response = self.client.get(reverse('options_view'))
        self.assertEqual(response.status_code, 200)

    def test_options_cards_render_their_wrapper_chrome(self):
        """The card wrapper must emit the reorder chrome the page's JS binds to."""
        row = SystemSettings.load()
        row.layout_config = {**(row.layout_config or {}), 'options_style': 'cards'}
        row.options_style_rev = 1
        row.save()
        html = self.client.get(reverse('options_view')).content.decode()

        self.assertIn('class="dlux-options-card no-print"', html)
        self.assertIn('data-options-card="accessibility"', html)
        self.assertIn('data-options-card-handle', html)
        self.assertIn('aria-label="Reorder: Accessibility"', html)
        self.assertIn('bi-grip-vertical', html)
        self.assertIn('glass-profile option-section h-100 dlux-options-panel', html)

    def test_options_view_context_data(self):
        """Test that options_view includes required context data."""
        response = self.client.get(reverse('options_view'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('server_time_backend_display', response.context)
        self.assertIn('version', response.context)
        self.assertIn('django_version', response.context)
        self.assertIn('python_version', response.context)

    def test_options_view_renders_admin_command_launcher_for_superuser(self):
        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-admin-command-launcher')
        self.assertContains(response, 'data-dlux-links-open')
        self.assertContains(response, f'data-dynamic-modal="{reverse("manage_links")}"', count=1)
        self.assertContains(response, 'data-force-pass-change-open')
        self.assertContains(response, reverse('dlux_force_pass_change_all'))
        self.assertNotContains(response, 'dlux-admin-tile--control-link')

    def test_force_password_change_all_requires_superuser(self):
        regular = User.objects.create_user(
            username='regular-admin-command',
            email='regular-admin-command@example.com',
            password='regularpass123',
        )
        self.client.logout()
        self.client.login(username='regular-admin-command', password='regularpass123')

        response = self.client.post(
            reverse('dlux_force_pass_change_all'),
            {'current_password': 'regularpass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 403)

    def test_force_password_change_all_requires_current_password(self):
        response = self.client.post(
            reverse('dlux_force_pass_change_all'),
            {'current_password': 'wrongpass'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 400)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'error')

    def test_force_password_change_all_marks_non_superusers_only(self):
        Profile = apps.get_model('dlux', 'Profile')
        first = User.objects.create_user(
            username='bulk-force-one',
            email='bulk-force-one@example.com',
            password='userpass123',
        )
        second = User.objects.create_user(
            username='bulk-force-two',
            email='bulk-force-two@example.com',
            password='userpass123',
        )
        already_marked = User.objects.create_user(
            username='bulk-force-already',
            email='bulk-force-already@example.com',
            password='userpass123',
        )
        other_superuser = User.objects.create_superuser(
            username='bulk-force-root',
            email='bulk-force-root@example.com',
            password='rootpass123',
        )
        already_marked.profile.preferences = {'force_password_change': True, 'theme': 'classic'}
        already_marked.profile.save(update_fields=['preferences'])

        response = self.client.post(
            reverse('dlux_force_pass_change_all'),
            {'current_password': 'adminpass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertTrue(payload['success'])
        self.assertEqual(payload['updated_count'], 2)
        self.assertEqual(payload['total_count'], 3)

        for user in (first, second, already_marked):
            prefs = Profile.all_objects.get(user=user).preferences
            self.assertTrue(prefs.get('force_password_change'))

        self.assertEqual(Profile.all_objects.get(user=already_marked).preferences.get('theme'), 'classic')
        self.assertFalse(Profile.all_objects.get(user=other_superuser).preferences.get('force_password_change'))
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.preferences.get('force_password_change'))

    def test_options_view_shows_navbar_mode_card_only_when_override_is_allowed(self):
        settings_obj = SystemSettings.load()
        settings_obj.navbar_config = {
            'enabled': True,
            'default_mode': 'hierarchy',
            'allow_user_mode_override': True,
            'hierarchy': {'nodes': []},
        }
        settings_obj.save()

        response = self.client.get(reverse('options_view'))

        self.assertContains(response, 'data-options-card="navbar-mode"')
        self.assertContains(response, 'data-dlux-navbar')
        settings_obj.navbar_config['allow_user_mode_override'] = False
        settings_obj.save(update_fields=['navbar_config'])
        response = self.client.get(reverse('options_view'))
        self.assertNotContains(response, 'data-options-card="navbar-mode"')

    def test_options_view_hides_sidebar_density_card_when_sidebar_disabled(self):
        settings_obj = SystemSettings.load()
        settings_obj.sidebar_config = {
            'enabled': False,
            'home_url_name': None,
            'entries': [],
            'enable_reorder': True,
            'show_toolbar': True,
            'show_icons': True,
            'density': 'balanced',
            'allow_user_density': True,
            'collapse_mode': 'icons',
        }
        settings_obj.save(update_fields=['sidebar_config'])

        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['sidebar_enabled'])
        self.assertFalse(response.context['sidebar_density_picker_enabled'])
        self.assertNotContains(response, 'data-options-card="sidebar-density"')

    def test_options_email_diagnostics_always_render(self):
        """The Email row must not be gated on the features it is needed to enable.

        It used to render only while public registration or email 2FA was on — the
        two settings that are themselves locked until email is verified, so the
        indicator was hidden exactly when an operator needed it to set email up.
        """
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), "email_2fa": False}
        settings_obj.public_registration_enabled = False
        settings_obj.save()

        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.context.get('email_service'))
        self.assertContains(response, '<th>Email:</th>', html=True)

    def test_options_email_indicator_reports_the_configuration_posture(self):
        from dlux.system.normalizers import email_config_fingerprint, normalize_email_config

        settings_obj = SystemSettings.load()

        # Off in the Email step.
        settings_obj.email_config = normalize_email_config({'switched_off': True})
        settings_obj.save(update_fields=['email_config'])
        state = self.client.get(reverse('options_view')).context['email_service']['state']
        self.assertEqual(state, 'degraded')

        # Enabled and configured, but never proven by a test send.
        config = normalize_email_config({
            'transport': 'relay', 'secret_storage': 'encrypted_db',
            'host': 'mail.example.com', 'port': 465, 'use_ssl': True,
            'default_from_email': 'sender@example.com', 'enabled': True,
        })
        settings_obj.email_config = config
        settings_obj.save(update_fields=['email_config'])
        self.assertIn(
            self.client.get(reverse('options_view')).context['email_service']['state'],
            {'unknown', 'offline'},
        )

        # Verified by a passed test.
        config['verified'] = True
        config['verified_fingerprint'] = email_config_fingerprint(config)
        settings_obj.email_config = config
        settings_obj.save(update_fields=['email_config'])
        self.assertEqual(
            self.client.get(reverse('options_view')).context['email_service']['state'], 'online',
        )

    def test_email_health_check_requires_privilege_and_sends_nothing(self):
        from unittest.mock import patch

        with patch('dlux.views.options.send_dlux_mail') as send:
            response = self.client.post(reverse('email_health_check'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('state', response.json())
        send.assert_not_called()


    def test_email_send_test_requires_superuser_and_post(self):
        # GET is rejected (POST-only).
        self.assertEqual(self.client.get(reverse('email_send_test')).status_code, 405)

        # Non-superuser is forbidden.
        User.objects.create_user(username='staffer', email='s@example.com', password='pw12345678')
        self.client.logout()
        self.client.login(username='staffer', password='pw12345678')
        response = self.client.post(reverse('email_send_test'), {'recipient': 'to@example.com'})
        self.assertEqual(response.status_code, 403)

    def test_email_send_test_validates_recipient_and_configuration(self):
        # Invalid recipient is rejected before any send attempt.
        response = self.client.post(reverse('email_send_test'), {'recipient': 'not-an-email'})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()['ok'])

        # Valid recipient but email service not configured -> 409, no send.
        with patch('dlux.views.options.get_email_service_status', return_value={'available': False}):
            with patch('dlux.views.options.send_dlux_mail') as mocked:
                response = self.client.post(reverse('email_send_test'), {'recipient': 'to@example.com'})
        self.assertEqual(response.status_code, 409)
        mocked.assert_not_called()

    def test_email_send_test_sends_when_configured(self):
        with patch('dlux.views.options.get_email_service_status', return_value={'available': True}):
            with patch('dlux.views.options.send_dlux_mail', return_value=1) as mocked:
                response = self.client.post(reverse('email_send_test'), {'recipient': 'to@example.com'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ok'])
        mocked.assert_called_once()
        # Test sends must not re-enter the failure-alert path.
        self.assertFalse(mocked.call_args.kwargs.get('alert_on_failure', True))

    def test_options_view_hides_runtime_diagnostics_for_non_staff_users(self):
        regular_user = User.objects.create_user(
            username='viewer',
            email='viewer@example.com',
            password='viewerpass123'
        )
        self.client.logout()
        self.client.login(username='viewer', password='viewerpass123')

        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['show_system_diagnostics'])
        self.assertNotContains(response, 'dlux-admin-tile--status')
        self.assertNotContains(response, '?step=0')
        self.assertNotContains(response, 'dlux-admin-tile--backup')

    def test_only_who_sees_the_admin_panel_pays_for_it(self):
        probes = ('database', 'cache', 'api', 'tasks', 'email', 'drf')

        def open_page():
            with ExitStack() as stack:
                spies = {
                    name: stack.enter_context(patch.object(
                        options_views, f'_get_{name}_service',
                        wraps=getattr(options_views, f'_get_{name}_service'),
                    )) for name in probes
                }
                response = self.client.get(reverse('options_view'))
            self.assertEqual(response.status_code, 200)
            return response, {name: spy.call_count for name, spy in spies.items()}

        response, calls = open_page()
        self.assertTemplateUsed(response, 'dlux/system/_admin_panel.html')
        self.assertContains(response, 'data-options-deeplink="admin-panel"', count=1)
        self.assertEqual(calls, dict.fromkeys(probes, 1))

        self.client.force_login(User.objects.create_user(username='member', password='memberpass123'))
        response, calls = open_page()
        self.assertTemplateNotUsed(response, 'dlux/system/_admin_panel.html')
        self.assertTemplateNotUsed(response, 'dlux/system/update_review_modal.html')
        self.assertNotContains(response, 'data-options-deeplink="admin-panel"')
        self.assertEqual(calls, dict.fromkeys(probes, 0))
        # What nothing on the page opens is not on it.
        self.assertNotContains(response, 'id="dluxReleaseNotesModal"')
        self.assertNotContains(response, 'dlux/system/js/updater.js')

    def test_every_update_row_reports_itself_at_its_end(self):
        """What a row *reports* sits at the row's end; the name group holds the
        controls and the name.

        A version, a digest, a date, "what this would update to" — each used to
        trail the name inside the lead group, and each landed in a different
        place from row to row. They are siblings of that group now, so the flex
        row pins them all to the same edge.
        """
        from html.parser import HTMLParser

        class Rows(HTMLParser):
            """Direct children (by class) of every `.dlux-upd-row`."""

            def __init__(self):
                super().__init__()
                self.rows = []
                self._depth = None
                self._current = None

            def handle_starttag(self, tag, attrs):
                classes = dict(attrs).get("class", "").split()
                if self._depth is not None:
                    self._depth += 1
                    if self._depth == 1 and classes:
                        self._current.append(classes[0])
                elif "dlux-upd-row" in classes:
                    self._depth = 0
                    self._current = []

            def handle_endtag(self, tag):
                if self._depth is None:
                    return
                if self._depth == 0:
                    self.rows.append(self._current)
                    self._depth, self._current = None, None
                else:
                    self._depth -= 1

        response = self.client.get(reverse('options_view'))
        parser = Rows()
        parser.feed(response.content.decode())
        rows = [row for row in parser.rows if row and row[0] == "dlux-upd-lead"]
        self.assertGreaterEqual(len(rows), 4, "the update card's rows should have been found")
        for row in rows:
            self.assertEqual(row[0], "dlux-upd-lead", "the name group comes first")
            for sibling in row[1:]:
                self.assertIn(sibling, {"dlux-upd-end", "dlux-upd-ver", "dlux-upd-target", "dlux-upd-ic", "dlux-upd-digest"},
                              f"unexpected trailing element: {sibling}")
        self.assertTrue(any("dlux-upd-ver" in row[1:] for row in rows),
                        "the backup date is a trailing value, not part of the name group")

    def test_options_view_shows_the_backup_row_for_superuser_only(self):
        SystemBackup = apps.get_model('dlux', 'SystemBackup')
        SystemRestore = apps.get_model('dlux', 'SystemRestore')
        backup = SystemBackup.objects.create(
            requested_by_username='admin',
            status=SystemBackup.STATUS_COMPLETED,
            completed_at=timezone.now(),
            passphrase_required=True,
        )
        SystemRestore.objects.create(
            requested_by_username='admin',
            backup_file_path='dlux_backups/system-example.dlb',
            status=SystemRestore.STATUS_COMPLETED,
            completed_at=timezone.now(),
        )

        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        # Backup is a row in Updates and maintenance, not a card of its own: one
        # date and one button never needed a third of the page.
        self.assertContains(response, reverse('system_backup_page'))
        self.assertEqual(response.context['system_backup_summary']['completed_count'], 1)
        self.assertEqual(response.context['system_backup_summary']['protected_count'], 1)
        # The row shows when the last completed backup finished.
        self.assertContains(
            response,
            f'<span class="dlux-upd-ver">{timezone.localtime(backup.completed_at):%Y-%m-%d %H:%M}</span>',
            html=True,
        )

        regular_user = User.objects.create_user(
            username='backupviewer',
            email='backupviewer@example.com',
            password='viewerpass123'
        )
        self.client.logout()
        self.client.login(username=regular_user.username, password='viewerpass123')
        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        # Addresses of pages that switch in place are named to everybody; a link is not.
        self.assertNotContains(response, f'href="{reverse("system_backup_page")}"')

    def test_options_view_hides_diagnostics_for_central_and_scoped_staff(self):
        central_staff = User.objects.create_user(
            username='central',
            email='central@example.com',
            password='centralpass123',
            is_staff=True,
        )
        scoped_staff = User.objects.create_user(
            username='scoped',
            email='scoped@example.com',
            password='scopedpass123',
            is_staff=True,
        )
        scoped_staff.profile.scope = Scope.objects.create(name='Scoped Office')
        scoped_staff.profile.save(update_fields=['scope'])

        for user, password in ((central_staff, 'centralpass123'), (scoped_staff, 'scopedpass123')):
            self.client.logout()
            self.client.login(username=user.username, password=password)
            response = self.client.get(reverse('options_view'))
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.context['show_system_diagnostics'])
            self.assertNotIn('version', response.context)
            self.assertNotIn('python_version', response.context)

    def test_options_view_shows_diagnostics_for_global_staff(self):
        global_staff = User.objects.create_user(
            username='global',
            email='global@example.com',
            password='globalpass123',
            is_staff=True,
        )
        content_type = ContentType.objects.get(app_label='dlux', model='profile')
        permission = Permission.objects.get(content_type=content_type, codename='manage_scopes')
        global_staff.user_permissions.add(permission)

        self.client.logout()
        self.client.login(username='global', password='globalpass123')
        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['show_system_diagnostics'])
        self.assertIn('version', response.context)
        self.assertIn('python_version', response.context)
        self.assertContains(response, response.context['server_time_backend_display'])

    def test_staff_missing_profile_does_not_get_staff_tier_access(self):
        staff_without_profile = User.objects.create_user(
            username='missingprofile',
            email='missingprofile@example.com',
            password='missingpass123',
            is_staff=True,
        )
        Profile = apps.get_model('dlux', 'Profile')
        Profile.all_objects.filter(user=staff_without_profile).hard_delete()

        self.client.logout()
        self.client.login(username='missingprofile', password='missingpass123')
        response = self.client.get(reverse('manage_users'))

        self.assertEqual(response.status_code, 403)

    def test_options_view_reads_decrypter_version_from_env(self):
        with patch.dict('os.environ', {'DECRYPTER_VERSION': '2.4.1'}, clear=False):
            response = self.client.get(reverse('options_view'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['decrypter_version'], '2.4.1')

    def test_options_view_exposes_split_system_settings_entrypoints(self):
        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        for step in range(SETUP_STEP_COUNT):
            self.assertContains(response, reverse('settings_step', args=[SETUP_STEP_SLUGS[step]]) + '"')
        self.assertContains(response, reverse('system_settings_export'))
        self.assertContains(response, 'dlux-admin-settings-grid')
        self.assertContains(response, 'dlux-system-settings-tile')
        self.assertContains(response, 'data-dlux-tooltip="System names, logo, favicon, and footer identity."')
        # Titles come from the step table, so renaming a step is one edit and
        # not a hunt through hardcoded copies.
        strings = get_strings('en')
        self.assertEqual(strings['system_settings_homepage'], 'Home & Public Pages')
        self.assertEqual(strings['system_settings_navbar'], 'Navbar')
        self.assertEqual(strings['system_settings_appearance'], 'Themes & Fonts')
        for key in ('system_settings_homepage', 'system_settings_search',
                    'system_settings_appearance', 'system_settings_layout',
                    'system_settings_navbar'):
            self.assertContains(response, f'data-modal-title="{escape(strings[key])}"')

    def test_options_view_uses_shared_selector_markup_for_font_picker(self):
        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'dlux-font-picker')
        self.assertContains(response, 'dlux-density-options')
        self.assertContains(response, 'data-font="cairo"')
        self.assertContains(response, 'data-font="alexandria"')
        self.assertContains(response, 'dlux/system/js/options.js?v=')
        self.assertNotContains(response, 'dlux-font-preview-card')

    def test_options_view_uses_real_font_family_for_underscore_slug(self):
        settings_obj = SystemSettings.load()
        settings_obj.allowed_fonts = ['cairo', 'readex_pro']
        settings_obj.save(update_fields=['allowed_fonts'])
        cache.clear()
        profile = self.user.profile
        profile.preferences = {'font': 'readex_pro'}
        profile.save(update_fields=['preferences'])

        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['font_families']['readex_pro'], 'Readex Pro')
        self.assertContains(response, '"readex_pro": "Readex Pro"', html=False)

    def test_system_settings_modal_honors_requested_wizard_step(self):
        settings_obj = SystemSettings.load()
        settings_obj.allowed_themes = ['light', 'dark']
        settings_obj.languages = {
            'en': {'name': 'English', 'dir': 'ltr', 'flag': 'EN'},
            'ar': {'name': 'Arabic', 'dir': 'rtl', 'flag': 'LY'},
        }
        settings_obj.save(update_fields=['allowed_themes', 'languages'])
        cache.clear()

        response = self.client.get(
            reverse('modal_manager', args=['dlux', 'SystemSettings', 1])
            + f'?step={SETUP_STEP_SECURITY}',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertIn(f'data-dlux-wizard-initial-step="{SETUP_STEP_SECURITY}"', payload['html'])
        self.assertIn(f'?step={SETUP_STEP_SECURITY}', payload['html'])
        self.assertIn('dlux-btn-submit', payload['html'])
        self.assertNotIn('dlux-form-action-primary', payload['html'])
        self.assertNotIn('dlux-form-action-neutral', payload['html'])
        self.assertNotIn('dlux-btn-next', payload['html'])
        # `dlux-btn-preview` (the Preview action) shares the prefix, so match the whole class.
        self.assertNotRegex(payload['html'], r'dlux-btn-prev(?![\w-])')
        self.assertNotIn('dlux-system-settings-intro', payload['html'])
        self.assertNotIn('dlux-setup-step-badge', payload['html'])

    def test_system_settings_modal_honors_requested_wizard_step_five(self):
        response = self.client.get(
            reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + '?step=5',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertIn('data-dlux-wizard-initial-step="5"', payload['html'])
        self.assertIn('?step=5', payload['html'])
        self.assertIn('dlux-btn-submit', payload['html'])

    def test_system_settings_modal_shows_the_email_step(self):
        settings_obj = SystemSettings.load()
        settings_obj.email_config = {
            **(settings_obj.email_config or {}),
            'default_from_email': 'Office <info@example.com>',
        }
        settings_obj.save(update_fields=['email_config'])

        response = self.client.get(
            reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + f'?step={SETUP_STEP_EMAIL}',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertIn(f'data-dlux-wizard-initial-step="{SETUP_STEP_EMAIL}"', payload['html'])
        self.assertIn(f'?step={SETUP_STEP_EMAIL}', payload['html'])
        self.assertIn('dlux-btn-submit', payload['html'])
        self.assertIn('novalidate', payload['html'])
        self.assertRegex(
            payload['html'],
            r'<input[^>]+type="text"[^>]+name="email_config_default_from_email"',
        )

    def test_system_settings_modal_honors_final_wizard_step(self):
        response = self.client.get(
            reverse('modal_manager', args=['dlux', 'SystemSettings', 1])
            + f'?step={SETUP_STEP_BACKUPS}',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertIn(
            f'data-dlux-wizard-initial-step="{SETUP_STEP_BACKUPS}"',
            payload['html'],
        )
        self.assertIn('name="backup_config"', payload['html'])
        self.assertNotIn('Step 16: Backups', payload['html'])
        self.assertIn('dlux-btn-submit', payload['html'])

    def test_system_settings_export_downloads_setup_payload_for_superuser(self):
        settings_obj = SystemSettings.load()
        settings_obj.system_names = {'en': 'Exported System'}
        settings_obj.languages = {'fr': {'name': 'Francais', 'dir': 'ltr', 'flag': 'FR'}}
        settings_obj.default_language = 'fr'
        settings_obj.save()

        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir) / 'Client Portal'
            project_root.mkdir()
            with override_settings(BASE_DIR=project_root):
                response = self.client.get(reverse('system_settings_export'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/json; charset=utf-8')
        self.assertRegex(
            response['Content-Disposition'],
            r'^attachment; filename="dlux-client-portal-settings-\d{4}-\d\d-\d\d-\d{4}\.json"$',
        )
        self.assertNotIn('exported-system', response['Content-Disposition'])
        payload = json.loads(response.content)
        self.assertEqual(payload['format'], 'django-lux.system-settings')
        self.assertEqual(payload['settings']['system_names']['en'], 'Exported System')
        self.assertIn('fr', payload['settings']['languages'])

    def test_export_slug_falls_back_to_english_system_name_then_project(self):
        from dlux.views.options import _resolve_project_export_slug

        settings_obj = SystemSettings.load()
        settings_obj.system_names = {'en': 'My Portal', 'ar': 'بوابتي'}
        settings_obj.save()
        # With no usable BASE_DIR, the configured English system name is used.
        with override_settings(BASE_DIR=''):
            self.assertEqual(_resolve_project_export_slug(settings_obj), 'my-portal')

        # With no name set anywhere, the final 'project' fallback applies.
        settings_obj.system_names = {}
        settings_obj.save()
        with override_settings(BASE_DIR=''):
            self.assertEqual(_resolve_project_export_slug(settings_obj), 'project')

        # DLUX_PROJECT_NAME is no longer consulted.
        with override_settings(BASE_DIR='', DLUX_PROJECT_NAME='Should Be Ignored'):
            self.assertEqual(_resolve_project_export_slug(settings_obj), 'project')

    def test_export_slug_skips_generic_container_dir_names(self):
        from dlux.views.options import _resolve_project_export_slug

        settings_obj = SystemSettings.load()
        settings_obj.system_names = {'en': 'Archive System'}
        settings_obj.save()
        with tempfile.TemporaryDirectory() as tmpdir:
            # A generic Docker WORKDIR-style name (e.g. /app) is skipped so the
            # configured system name is used instead.
            generic_root = Path(tmpdir) / 'app'
            generic_root.mkdir()
            with override_settings(BASE_DIR=generic_root):
                self.assertEqual(_resolve_project_export_slug(settings_obj), 'archive-system')

            # A meaningful directory name still wins over the system name.
            named_root = Path(tmpdir) / 'Archive Portal'
            named_root.mkdir()
            with override_settings(BASE_DIR=named_root):
                self.assertEqual(_resolve_project_export_slug(settings_obj), 'archive-portal')

    def test_system_settings_modal_uses_setup_form_class_for_live_behavior(self):
        response = self.client.get(
            reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + '?step=1',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertIn('class="dlux-form dlux-system-setup-form"', payload['html'])

    def test_system_settings_modal_post_preserves_unrelated_section_values(self):
        settings_obj = SystemSettings.load()
        settings_obj.allowed_themes = ['dark', 'neon']
        settings_obj.default_theme = 'dark'
        settings_obj.allowed_fonts = ['cairo']
        settings_obj.default_fonts = {'en': 'cairo', 'ar': 'cairo'}
        settings_obj.default_table_density = 'roomy'
        settings_obj.save()
        original_home_url = settings_obj.home_url

        response = self.client.post(
            reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + '?step=0',
            {
                'system_names': '{"en": "System", "ar": "System"}',
                'home_url': '/dashboard/',
                'default_language': 'en',
                'allow_user_theme_override': 'on',
                'allow_user_font_override': 'on',
                'languages': '{"en": {"name": "English", "dir": "ltr", "flag": "EN"}, "ar": {"name": "Arabic", "dir": "rtl", "flag": "AR"}}',
                'translations_override': '{}',
                'sidebar_config': '{"enabled": true, "home_url_name": null, "entries": [], "enable_reorder": true, "show_toolbar": true, "show_icons": true, "density": "balanced", "allow_user_density": true, "collapse_mode": "icons"}',
                'email_config': '{"transport": "direct", "secret_storage": "env", "host": "", "port": 587, "use_tls": true, "use_ssl": false, "username": "", "default_from_email": "", "password_configured": false}',
                'client_ip_config': '{"mode": "x_forwarded_for", "trusted_proxy_hops": 1, "custom_header": ""}',
                'titlebar_title_align': 'start',
                'titlebar_title_size': 'md',
                'titlebar_home_shape': 'circle',
                'titlebar_height': 'balanced',
                'titlebar_surface': 'default',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertTrue(payload['success'])

        settings_obj.refresh_from_db()
        self.assertEqual(settings_obj.system_names, {'en': 'System', 'ar': 'System'})
        self.assertEqual(settings_obj.home_url, original_home_url)
        self.assertEqual(settings_obj.allowed_themes, ['dark', 'neon'])
        self.assertEqual(settings_obj.default_theme, 'dark')
        self.assertEqual(settings_obj.allowed_fonts, ['cairo'])
        self.assertEqual(settings_obj.default_fonts, {'en': 'cairo', 'ar': 'cairo'})
        self.assertEqual(settings_obj.default_table_density, 'roomy')

    def test_section_manager_modal_table_drops_its_chrome_and_lists_every_record(self):
        from dlux.system.constants import DEFAULT_TABLE_PAGE_SIZE

        Scope.objects.bulk_create([
            Scope(name=f'ModalScope{index}')
            for index in range(DEFAULT_TABLE_PAGE_SIZE + 2)
        ])

        response = self.client.get(
            reverse('modal_manager', args=['dlux', 'Scope', 'new']),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        html = json.loads(response.content)['html']
        self.assertNotIn('dlux-table-footer', html)
        self.assertNotIn('dlux-table-page-size', html)
        self.assertNotIn('card-header', html)
        # The marker that keeps the form's action bar out of the sticky footer.
        self.assertIn('data-dlux-modal-list', html)
        self.assertIn(f'ModalScope{DEFAULT_TABLE_PAGE_SIZE + 1}', html)

    def test_generic_modal_manager_relies_on_signal_logging_for_scope_create(self):
        fake_request = SimpleNamespace(META={})
        with patch('dlux.models.UserActivityLog.safe_log') as safe_log, \
             patch('dlux.signals.get_current_user', return_value=self.user), \
             patch('dlux.signals.get_current_request', return_value=fake_request), \
             patch('dlux.auth.session_history.remember_request_presence'):
            response = self.client.post(
                reverse('modal_manager', args=['dlux', 'Scope', 'new']),
                {'name': 'NoDupScope'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertTrue(payload['success'])
        self.assertFalse(payload['refresh_parent'])
        self.assertEqual(payload['saved_model'], 'dlux.scope')
        self.assertTrue(Scope.objects.filter(name='NoDupScope').exists())
        self.assertEqual(safe_log.call_count, 1)

    def test_form_only_modal_defaults_to_refreshing_its_parent(self):
        from dlux.views import DynamicModalManagerView

        view = DynamicModalManagerView()
        view.request = SimpleNamespace(GET={})
        view.show_table = False

        self.assertTrue(
            view._should_refresh_parent_after_save(Scope, SimpleNamespace())
        )
        self.assertFalse(
            view._should_refresh_parent_after_save(
                Scope, SimpleNamespace(refresh_parent=False)
            )
        )

    def test_a_save_that_changes_more_than_a_table_names_no_model(self):
        from dlux.models import SystemSettings
        from dlux.views import DynamicModalManagerView

        view = DynamicModalManagerView()
        view.request = SimpleNamespace(GET={}, user=self.user)
        plain = SimpleNamespace()
        user_model = get_user_model()
        other = user_model(pk=self.user.pk + 1)

        self.assertEqual(view._saved_model_key(user_model, other, plain), 'auth.user')
        self.assertEqual(view._saved_model_key(user_model, self.user, plain), '')
        self.assertEqual(view._saved_model_key(apps.get_model('dlux', 'Profile'), SimpleNamespace(user=self.user), plain), '')
        self.assertEqual(view._saved_model_key(SystemSettings, SimpleNamespace(), plain), '')
        whole_page = SimpleNamespace(refresh_parent='page')
        self.assertEqual(view._saved_model_key(Scope, SimpleNamespace(), whole_page), '')
        self.assertTrue(view._should_refresh_parent_after_save(Scope, whole_page))

    def test_save_add_more_overrides_form_only_parent_refresh(self):
        from dlux.views import DynamicModalManagerView

        view = DynamicModalManagerView()
        # A real "save and add more" click sets the hidden input to a value.
        view.request = SimpleNamespace(GET={}, POST={'save_add_more': '1'})
        view.show_table = False
        form = SimpleNamespace(refresh_parent=True)

        self.assertTrue(view._should_add_more_after_save(form))
        self.assertFalse(view._should_refresh_parent_after_save(Scope, form))

        view.request.POST = {}
        form.add_more = True
        self.assertTrue(view._should_add_more_after_save(form))
        self.assertFalse(view._should_refresh_parent_after_save(Scope, form))

    def test_a_plain_save_is_not_save_add_more(self):
        """The hidden `save_add_more` input is on every submit, including a plain
        Save — the modal posts `new FormData(form)`, which never carries the
        clicked button's name, and the action bar is moved out of the form anyway.
        Reading presence instead of value made every save reopen the form."""
        from dlux.views import DynamicModalManagerView

        view = DynamicModalManagerView()
        view.show_table = False
        form = SimpleNamespace(refresh_parent=True)

        for empty in ('', '   ', None):
            with self.subTest(value=empty):
                view.request = SimpleNamespace(GET={}, POST={'save_add_more': empty})
                self.assertFalse(
                    view._should_add_more_after_save(form),
                    'a plain save was treated as "save and add more"',
                )
                self.assertTrue(view._should_refresh_parent_after_save(Scope, form))

    def test_generic_modal_response_preserves_save_add_more_action(self):
        response = self.client.post(
            reverse('modal_manager', args=['dlux', 'Scope', 'new']),
            {'name': 'Successive Scope', 'save_add_more': '1'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload['success'])
        self.assertTrue(payload['add_more'])
        self.assertFalse(payload['refresh_parent'])
        self.assertTrue(Scope.objects.filter(name='Successive Scope').exists())

    def test_generic_modal_delete_relies_on_signal_logging_for_scope_delete(self):
        scope = Scope.objects.create(name='DeleteNoDupScope')
        fake_request = SimpleNamespace(META={})
        with patch('dlux.models.UserActivityLog.safe_log') as safe_log, \
             patch('dlux.signals.get_current_user', return_value=self.user), \
             patch('dlux.signals.get_current_request', return_value=fake_request), \
             patch('dlux.auth.session_history.remember_request_presence'):
            response = self.client.post(
                reverse('modal_delete', args=['dlux', 'Scope', scope.pk]),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertTrue(payload['success'])
        self.assertFalse(Scope.objects.filter(pk=scope.pk).exists())
        self.assertEqual(safe_log.call_count, 1)

    def test_a_record_that_refuses_its_delete_says_why(self):
        from django.core.exceptions import ValidationError
        from django.db.models import ProtectedError

        scope = Scope.objects.create(name='Kept')
        address = reverse('modal_delete', args=['dlux', 'Scope', scope.pk])
        for refusal, message in (
            (ValidationError('An issued letter stays.'), 'An issued letter stays.'),
            (ValidationError(['One.', 'Two.']), 'One. Two.'),
            (ProtectedError('in use', {scope}), get_strings()['delete_error_related']),
        ):
            with self.subTest(refusal=message), patch.object(Scope, 'delete', side_effect=refusal):
                response = self.client.post(address, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'success': False, 'error': message})
        self.assertTrue(Scope.objects.filter(pk=scope.pk).exists())

    def test_disabled_sidebar_hides_titlebar_toggle(self):
        settings_obj = SystemSettings.load()
        settings_obj.sidebar_config = {
            'enabled': False,
            'entries': [],
            'show_toolbar': False,
            'enable_reorder': False,
            'allow_user_density': False,
            'collapse_mode': 'hidden',
        }
        settings_obj.save()

        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'id="sidebarToggle"')
        self.assertContains(response, 'titlebar__side--empty')
        self.assertNotContains(response, 'titlebar__side--has-toggle')

    def test_locked_expanded_sidebar_hides_desktop_toggle_without_reserved_space(self):
        settings_obj = SystemSettings.load()
        settings_obj.sidebar_config = {
            'enabled': True,
            'entries': [],
            'show_toolbar': False,
            'enable_reorder': False,
            'allow_user_density': False,
            'collapse_mode': 'locked_expanded',
        }
        settings_obj.save()

        response = self.client.get(reverse('options_view'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="sidebarToggle"')
        self.assertContains(response, 'sidebar-toggle--desktop-disabled')
        self.assertContains(response, 'titlebar__side--mobile-toggle')
        self.assertNotContains(response, 'titlebar__side--has-toggle')

    def test_system_setup_view_requires_superuser(self):
        """Test that system_setup_view requires superuser status."""
        regular_user = User.objects.create_user(
            username='user',
            email='user@example.com',
            password='userpass123'
        )
        self.client.logout()
        self.client.login(username='user', password='userpass123')
        response = self.client.get(reverse('system_setup'))
        self.assertEqual(response.status_code, 403)  # Permission denied

    def test_system_setup_view_accessible_to_superuser(self):
        """Test that system_setup_view starts with the setup language gate."""
        from dlux.models import SystemSettings
        settings = SystemSettings.load()
        settings.is_configured = False
        settings.save()
        
        response = self.client.get(reverse('system_setup'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="setup_language"')
        self.assertContains(response, 'data-setup-language-start="en"')
        self.assertContains(response, 'data-setup-language-start="ar"')
        self.assertNotContains(response, 'data-dlux-wizard-step-nav')

    def test_system_setup_language_choice_unlocks_localized_wizard(self):
        from dlux.models import SystemSettings
        settings = SystemSettings.load()
        settings.is_configured = False
        settings.save()

        response = self.client.post(reverse('system_setup'), {'setup_language': 'ar'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('system_setup'))

        session = self.client.session
        self.assertEqual(session['dlux_initial_setup_language'], 'ar')
        self.assertEqual(session['lang'], 'ar')

        response = self.client.get(reverse('system_setup'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-dlux-wizard-step-nav')
        self.assertContains(response, 'data-dlux-wizard-step-target="0"')
        self.assertContains(response, 'data-dlux-wizard-step-target="6"')
        self.assertContains(response, 'data-dlux-wizard-step-target="12"')
        arabic_strings = get_strings('ar')
        self.assertContains(response, arabic_strings['system_setup_page_desc'])
        self.assertContains(response, 'dlux-setup-step-badge')
        self.assertContains(response, arabic_strings['system_settings_branding'])
        self.assertContains(response, arabic_strings['system_settings_appearance'])
        self.assertContains(response, arabic_strings['system_settings_layout'])
        self.assertContains(response, 'aria-label="التنقل بين خطوات التهيئة"')
        self.assertContains(response, 'dlux-setup-step-nav__bullet')
        self.assertContains(response, 'data-language-default value="en" checked')
        self.assertContains(response, 'data-language-default value="ar"')
        self.assertNotContains(response, 'data-default-language-locked')
        self.assertNotContains(response, 'disabled aria-disabled="true"')

    def test_system_setup_english_language_choice_unlocks_wizard(self):
        from dlux.models import SystemSettings
        settings = SystemSettings.load()
        settings.is_configured = False
        settings.save()

        response = self.client.post(reverse('system_setup'), {'setup_language': 'en'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('system_setup'))

        session = self.client.session
        self.assertEqual(session['dlux_initial_setup_language'], 'en')
        self.assertEqual(session['lang'], 'en')

        response = self.client.get(reverse('system_setup'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-dlux-wizard-step-nav')
        self.assertContains(response, 'class="dlux-system-setup-form dlux-form" novalidate')
        self.assertNotContains(response, 'name="setup_language"')

    def test_system_setup_redirects_if_configured(self):
        """Test that system_setup redirects if system is already configured."""
        from dlux.models import SystemSettings
        settings = SystemSettings.load()
        settings.is_configured = True
        settings.save()
        
        response = self.client.get(reverse('system_setup'))
        self.assertEqual(response.status_code, 302)  # Redirect

    def test_system_setup_auto_loads_base_dir_config_json_when_unconfigured(self):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = False
        settings_obj.save()
        with tempfile.TemporaryDirectory() as tmpdir, override_settings(BASE_DIR=Path(tmpdir)):
            config_path = Path(tmpdir) / 'config.json'
            config_path.write_text(json.dumps({
                'format': 'django-lux.system-settings',
                'version': 1,
                'settings': {
                    'system_names': {'en': 'Imported System'},
                    'home_url': '/sys/profile/',
                    'default_language': 'en',
                    'default_theme': 'light',
                    'allowed_themes': ['light'],
                    'allowed_fonts': ['cairo'],
                    'default_fonts': {'en': 'cairo'},
                    'allow_user_font_override': False,
                    'languages': {'en': {'name': 'English', 'dir': 'ltr', 'flag': 'EN'}},
                    'translations_override': {'en': {'custom_key': 'Custom'}},
                    'sidebar_config': {'enabled': False, 'entries': []},
                    'navbar_config': {'enabled': True, 'default_mode': 'history', 'hierarchy': {'nodes': []}},
                    'titlebar_config': {'show_title': False},
                },
            }), encoding='utf-8')

            response = self.client.get(reverse('system_setup'))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/sys/profile/')
        settings_obj.refresh_from_db()
        self.assertTrue(settings_obj.is_configured)
        self.assertEqual(settings_obj.system_names['en'], 'Imported System')
        self.assertEqual(settings_obj.allowed_fonts, ['cairo'])
        self.assertEqual(settings_obj.default_fonts, {'en': 'cairo'})
        self.assertFalse(settings_obj.allow_user_font_override)
        self.assertTrue(settings_obj.navbar_config['enabled'])
        self.assertFalse(settings_obj.titlebar_config['show_title'])

    def test_system_setup_ignores_invalid_config_json_and_renders_language_gate(self):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = False
        settings_obj.save()
        with tempfile.TemporaryDirectory() as tmpdir, override_settings(BASE_DIR=Path(tmpdir)):
            (Path(tmpdir) / 'config.json').write_text('{not valid json', encoding='utf-8')

            response = self.client.get(reverse('system_setup'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="setup_language"')
        settings_obj.refresh_from_db()
        self.assertFalse(settings_obj.is_configured)

    def test_system_setup_skip_config_keeps_wizard_available_on_repeated_gets(self):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = False
        settings_obj.save()
        with tempfile.TemporaryDirectory() as tmpdir, override_settings(BASE_DIR=Path(tmpdir)), patch.dict(
            os.environ, {'DLUX_SKIP_CONFIG_IMPORT': '1'},
        ):
            config_path = Path(tmpdir) / 'config.json'
            content = json.dumps({'system_names': {'en': 'Must not import'}})
            config_path.write_text(content)
            with patch('dlux.utils.import_export.load_system_settings_config_json') as loader:
                for _ in range(2):
                    response = self.client.get(reverse('system_setup'))
                    self.assertContains(response, 'name="setup_language"')
                loader.assert_not_called()
            self.assertEqual(config_path.read_text(), content)
        settings_obj.refresh_from_db()
        self.assertFalse(settings_obj.is_configured)

    def test_system_setup_ignores_config_json_after_system_is_configured(self):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.system_names = {'en': 'Existing'}
        settings_obj.save()
        with tempfile.TemporaryDirectory() as tmpdir, override_settings(BASE_DIR=Path(tmpdir)):
            (Path(tmpdir) / 'config.json').write_text(json.dumps({
                'system_names': {'en': 'Imported'},
                'home_url': '/sys/profile/',
            }), encoding='utf-8')

            response = self.client.get(reverse('system_setup'))

        self.assertEqual(response.status_code, 302)
        settings_obj.refresh_from_db()
        self.assertEqual(settings_obj.system_names['en'], 'Existing')


class ProfileViewsTests(TestCase):
    def setUp(self):
        cache.clear()
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), "email_2fa": True}
        settings_obj.save()
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123',
            first_name='John',
            last_name='Doe'
        )
        self.client = Client()
        self.client.login(username='testuser', password='testpass123')

    def test_user_profile_requires_login(self):
        """Test that user_profile requires authentication."""
        self.client.logout()
        response = self.client.get(reverse('user_profile'))
        self.assertEqual(response.status_code, 302)  # Redirect to login

    def test_user_profile_accessible_to_authenticated_user(self):
        """Test that user_profile is accessible to authenticated users."""
        response = self.client.get(reverse('user_profile'))
        self.assertEqual(response.status_code, 200)

    def test_user_profile_context_data(self):
        """Test that user_profile includes required context data."""
        response = self.client.get(reverse('user_profile'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('user', response.context)
        self.assertIn('profile', response.context)
        self.assertIn('completeness', response.context)
        self.assertIn('password_form', self.client.get(profile_address('security')).context)

    def test_user_profile_password_change(self):
        """Test password change functionality in profile."""
        response = self.client.post(reverse('user_profile'), {
            'old_password': 'testpass123',
            'new_password1': 'newpass123',
            'new_password2': 'newpass123',
        })
        self.assertEqual(response.status_code, 302)  # Redirect on success

    def test_password_change_shows_other_device_sign_out_toggle_when_multi_session_allowed(self):
        response = self.client.get(profile_address('security'))

        self.assertEqual(response.status_code, 200)
        self.assertIn('sign_out_other_sessions', response.context['password_form'].fields)
        self.assertContains(response, "name='sign_out_other_sessions'")
        self.assertContains(response, 'form-switch')

    def test_password_change_can_sign_out_every_other_session(self):
        other_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        other_client.login(username='testuser', password='testpass123')
        other_session_key = other_client.session.session_key

        response = self.client.post(reverse('user_profile'), {
            'old_password': 'testpass123',
            'new_password1': 'newpass456',
            'new_password2': 'newpass456',
            'sign_out_other_sessions': 'on',
        })

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Session.objects.filter(session_key=other_session_key).exists())
        self.assertTrue(Session.objects.filter(session_key=self.client.session.session_key).exists())
        from dlux.auth.session_history import get_session_revoked_reason
        self.assertEqual(get_session_revoked_reason(other_session_key), 'signed_out_remotely')
        notification = apps.get_model('dlux', 'DluxNotification').objects.get(action='password_changed')
        self.assertEqual(notification.metadata['sessions_ended'], 1)
        self.assertEqual(notification.metadata['message_key'], 'msg_password_changed_sessions_ended')

    @override_settings(SESSION_ENGINE='django.contrib.sessions.backends.cache')
    def test_password_change_can_sign_out_other_cache_backed_sessions(self):
        cache.clear()
        current_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        other_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        current_client.login(username='testuser', password='testpass123')
        other_client.login(username='testuser', password='testpass123')
        current_client.get(reverse('user_profile'))
        other_client.get(reverse('user_profile'))

        response = current_client.post(reverse('user_profile'), {
            'old_password': 'testpass123',
            'new_password1': 'newpass456',
            'new_password2': 'newpass456',
            'sign_out_other_sessions': 'on',
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(current_client.get(reverse('user_profile')).status_code, 200)
        signed_out = other_client.get(reverse('user_profile'))
        self.assertEqual(signed_out.status_code, 302)
        self.assertIn(reverse('session_ended'), signed_out.url)

    def test_password_change_keeps_other_sessions_when_toggle_is_off(self):
        other_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        other_client.login(username='testuser', password='testpass123')
        other_session_key = other_client.session.session_key

        response = self.client.post(reverse('user_profile'), {
            'old_password': 'testpass123',
            'new_password1': 'newpass456',
            'new_password2': 'newpass456',
        })

        self.assertEqual(response.status_code, 302)
        self.assertTrue(Session.objects.filter(session_key=other_session_key).exists())

    def test_password_change_hides_and_ignores_toggle_when_single_session_is_enforced(self):
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {
            **(settings_obj.auth_config or {}),
            'prevent_multiple_active_sessions': True,
        }
        settings_obj.save()
        other_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        other_client.login(username='testuser', password='testpass123')
        other_session_key = other_client.session.session_key

        page = self.client.get(profile_address('security'))
        self.assertNotIn('sign_out_other_sessions', page.context['password_form'].fields)
        self.assertNotContains(page, "name='sign_out_other_sessions'")

        response = self.client.post(reverse('user_profile'), {
            'old_password': 'testpass123',
            'new_password1': 'newpass456',
            'new_password2': 'newpass456',
            'sign_out_other_sessions': 'on',
        })

        self.assertEqual(response.status_code, 302)
        self.assertTrue(Session.objects.filter(session_key=other_session_key).exists())

    def test_user_profile_rejects_password_change_to_current_password(self):
        original_password_hash = self.user.password
        response = self.client.post(reverse('user_profile'), {
            'old_password': 'testpass123',
            'new_password1': 'testpass123',
            'new_password2': 'testpass123',
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['password_form'].errors.as_data()['new_password2'][0].code, 'password_unchanged')
        self.assertContains(response, 'id="resetPasswordModal"')
        self.assertContains(response, 'data-dlux-open-on-load="true"')
        self.assertEqual(response.context.get('dlux_flash_notifications'), [])
        self.user.refresh_from_db()
        self.assertEqual(self.user.password, original_password_hash)
        self.assertTrue(self.user.check_password('testpass123'))

    def test_user_profile_stats_calculation(self):
        """Test that profile stats are calculated correctly."""
        from dlux.models import UserActivityLog
        # Use a model_name that does not collide with any registered model. Report
        # eligibility (filter_report_eligible_activity) falls through to "include"
        # only when the name resolves to no real model; the bare `TestModel`
        # registered by test_signals would otherwise resolve to an ineligible
        # dlux-app model and drop this row to 0 once that module is imported
        # (full-suite ordering), even though the test passes in isolation.
        UserActivityLog.objects.create(
            created_by=self.user,
            action='CREATE',
            model_name='ProfileStatsFixtureModel'
        )

        response = self.client.get(reverse('account_overview'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['stats']['total_actions'], 1)
        self.assertEqual(response.context['stats']['docs_created'], 1)

    def test_user_profile_two_factor_setup_buttons_render_enable_label(self):
        response = self.client.get(profile_address('security'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<span class="btn-label">Enable</span>', html=False)
        self.assertNotContains(response, '<span class="btn-label"></span>', html=False)

    def test_overview_routes_virtual_session_logs_to_system_interactions(self):
        from dlux.models import UserActivityLog

        session_log = UserActivityLog.objects.create(
            created_by=self.user,
            action='DELETE',
            model_name='session',
        )
        recent_log = UserActivityLog.objects.create(
            created_by=self.user,
            action='CREATE',
            model_name='Mounted App Entry',
        )

        response = self.client.get(reverse('account_overview'))

        self.assertEqual(response.status_code, 200)
        self.assertIn(session_log, response.context['system_interactions'])
        self.assertNotIn(session_log, response.context['recent_activity'])
        self.assertIn(recent_log, response.context['recent_activity'])

    def test_overview_routes_operational_labels_to_system_interactions(self):
        from dlux.models import UserActivityLog

        # Operational tracking noise (presence/device churn) must not appear in
        # either feed — it is excluded entirely (see reports.exclude_log_noise).
        presence_log = UserActivityLog.objects.create(
            created_by=self.user,
            action='UPDATE',
            model_name='Presence Session',
        )
        # A kept operational event (login) still routes to System Interactions.
        auth_log = UserActivityLog.objects.create(
            created_by=self.user,
            action='LOGIN',
            model_name='Mounted App Entry',
        )
        project_log = UserActivityLog.objects.create(
            created_by=self.user,
            action='CREATE',
            model_name='Mounted App Entry',
        )

        response = self.client.get(reverse('account_overview'))

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(presence_log, response.context['system_interactions'])
        self.assertNotIn(presence_log, response.context['recent_activity'])
        self.assertIn(auth_log, response.context['system_interactions'])
        self.assertNotIn(auth_log, response.context['recent_activity'])
        self.assertIn(project_log, response.context['recent_activity'])

    def test_overview_keeps_report_eligible_dlux_activity_recent(self):
        from dlux.models import UserActivityLog

        section_log = UserActivityLog.objects.create(
            created_by=self.user,
            action='CREATE',
            model_name='Dlux Section Entry',
        )
        system_log = UserActivityLog.objects.create(
            created_by=self.user,
            action='UPDATE',
            model_name='System Settings',
        )

        def eligible_model_names(model_name):
            return model_name == 'Dlux Section Entry'

        with patch('dlux.views.overview.is_report_eligible_activity_model_name', side_effect=eligible_model_names):
            response = self.client.get(reverse('account_overview'))

        self.assertEqual(response.status_code, 200)
        self.assertIn(section_log, response.context['recent_activity'])
        self.assertNotIn(section_log, response.context['system_interactions'])
        self.assertIn(system_log, response.context['system_interactions'])

    def test_overview_limits_activity_feeds_to_latest_five_each(self):
        from dlux.models import UserActivityLog

        base_time = timezone.now() - timedelta(hours=1)
        recent_logs = []
        system_logs = []
        for index in range(8):
            recent_log = UserActivityLog.objects.create(
                created_by=self.user,
                action='CREATE',
                model_name='Mounted App Entry',
            )
            system_log = UserActivityLog.objects.create(
                created_by=self.user,
                action='LOGIN',
                model_name='Mounted App Entry',
            )
            UserActivityLog.objects.filter(pk=recent_log.pk).update(created_at=base_time + timedelta(minutes=index))
            UserActivityLog.objects.filter(pk=system_log.pk).update(created_at=base_time + timedelta(minutes=index, seconds=30))
            recent_logs.append(recent_log.pk)
            system_logs.append(system_log.pk)

        response = self.client.get(reverse('account_overview'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual([log.pk for log in response.context['recent_activity']], list(reversed(recent_logs[-5:])))
        self.assertEqual([log.pk for log in response.context['system_interactions']], list(reversed(system_logs[-5:])))


class ScopeViewsTests(TestCase):
    def setUp(self):
        cache.clear()
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        self.user = User.objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='adminpass123'
        )
        self.client = Client()
        self.client.login(username='admin', password='adminpass123')

    def test_manage_scopes_requires_superuser(self):
        """Test that manage_scopes requires superuser status."""
        regular_user = User.objects.create_user(
            username='user',
            email='user@example.com',
            password='userpass123'
        )
        self.client.logout()
        self.client.login(username='user', password='userpass123')
        response = self.client.get(reverse('manage_scopes'))
        self.assertEqual(response.status_code, 403)  # Permission denied

    def test_manage_scopes_accessible_to_superuser(self):
        """Test that manage_scopes is accessible to superusers."""
        response = self.client.get(reverse('manage_scopes'))
        self.assertEqual(response.status_code, 200)

    def test_scope_manager_modal_renders_without_a_table_footer(self):
        from dlux.system.constants import DEFAULT_TABLE_PAGE_SIZE

        Scope.objects.bulk_create([
            Scope(name=f'FooterScope{index}')
            for index in range(DEFAULT_TABLE_PAGE_SIZE + 2)
        ])

        html = json.loads(self.client.get(reverse('manage_scopes')).content)['html']

        self.assertNotIn('dlux-table-footer', html)
        self.assertNotIn('dlux-table-page-size', html)
        self.assertIn(f'FooterScope{DEFAULT_TABLE_PAGE_SIZE + 1}', html)

    def test_scope_form_saves_description(self):
        response = self.client.post(
            reverse('save_scope'),
            {'name': 'Public Scope', 'description': 'Default registration landing scope.'},
        )

        self.assertEqual(response.status_code, 200)
        scope = Scope.objects.get(name='Public Scope')
        self.assertEqual(scope.description, 'Default registration landing scope.')

    def test_toggle_public_registration_default_is_single_scope_marker(self):
        first = Scope.objects.create(name='First Public')
        second = Scope.objects.create(name='Second Public')

        first_response = self.client.post(
            reverse('toggle_scope_public_registration_default', args=[first.pk])
        )
        second_response = self.client.post(
            reverse('toggle_scope_public_registration_default', args=[second.pk])
        )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertFalse(first.is_public_registration_default)
        self.assertTrue(second.is_public_registration_default)
        self.assertIn('Public default', second_response.json()['html'])

    def test_delete_scope_removes_scope_without_related_records(self):
        scope = Scope.objects.create(name='Unused Scope')

        response = self.client.post(reverse('delete_scope', args=[scope.pk]))

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload['success'])
        self.assertFalse(Scope.objects.filter(pk=scope.pk).exists())
        self.assertIn('html', payload)

    def test_delete_scope_blocks_and_reports_related_records(self):
        scope = Scope.objects.create(name='Used Scope')
        scoped_user = User.objects.create_user(
            username='scoped-delete-block',
            email='scoped-delete-block@example.com',
            password='pw',
        )
        scoped_user.profile.scope = scope
        scoped_user.profile.save(update_fields=['scope'])

        response = self.client.post(reverse('delete_scope', args=[scope.pk]))

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload['success'])
        self.assertTrue(payload['related'])
        self.assertTrue(Scope.objects.filter(pk=scope.pk).exists())

    def test_scope_detail_returns_users_data_and_activity_counts(self):
        scope = Scope.objects.create(
            name='Detail Scope',
            description='Operational scope.',
            is_public_registration_default=True,
        )
        scoped_user = User.objects.create_user(
            username='scoped-detail',
            email='scoped-detail@example.com',
            password='pw',
        )
        scoped_user.profile.scope = scope
        scoped_user.profile.save(update_fields=['scope'])
        group = Group.objects.create(name='Detail Preset')
        GroupProfile.objects.create(
            group=group,
            scope=scope,
            is_public_registration_default=True,
        )

        response = self.client.get(reverse('scope_detail', args=[scope.pk]))

        self.assertEqual(response.status_code, 200)
        html = response.json()['html']
        self.assertIn('Operational scope.', html)
        self.assertIn('scoped-detail@example.com', html)
        self.assertIn('Detail Preset', html)
        self.assertIn('Public default', html)

    def test_toggle_scopes_requires_superuser(self):
        """Test that toggle_scopes requires superuser status."""
        regular_user = User.objects.create_user(
            username='user',
            email='user@example.com',
            password='userpass123'
        )
        self.client.logout()
        self.client.login(username='user', password='userpass123')
        response = self.client.post(reverse('toggle_scopes'), json.dumps({}), content_type='application/json')
        self.assertEqual(response.status_code, 403)  # Permission denied

    def test_toggle_scopes_works(self):
        """Test that toggle_scopes toggles the scope system."""
        from dlux.models import ScopeSettings
        response = self.client.post(
            reverse('toggle_scopes'),
            json.dumps({'target_enabled': True}),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertTrue(data['success'])
        self.assertTrue(ScopeSettings.load().is_enabled)


class ActivityLogViewsTests(TestCase):
    def setUp(self):
        cache.clear()
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123',
            is_staff=True
        )
        self.client = Client()
        self.client.login(username='testuser', password='testpass123')
        content_type = ContentType.objects.get_for_model(
            apps.get_model('dlux', 'ActivityLog'),
            for_concrete_model=False,
        )
        self.view_activitylog_permission = Permission.objects.get(
            codename='view_activitylog',
            content_type=content_type,
        )
        self.user.user_permissions.add(self.view_activitylog_permission)

    def test_activity_log_view_requires_staff(self):
        """Test that activity log view requires explicit permission."""
        regular_user = User.objects.create_user(
            username='user',
            email='user@example.com',
            password='userpass123'
        )
        self.client.logout()
        self.client.login(username='user', password='userpass123')
        response = self.client.get(reverse('user_activity_log'))
        self.assertEqual(response.status_code, 403)

    def test_activity_log_view_allows_non_staff_user_with_explicit_permission(self):
        regular_user = User.objects.create_user(
            username='logviewer',
            email='logviewer@example.com',
            password='viewerpass123',
        )
        regular_user.user_permissions.add(self.view_activitylog_permission)

        self.client.logout()
        self.client.login(username='logviewer', password='viewerpass123')
        response = self.client.get(reverse('user_activity_log'))

        self.assertEqual(response.status_code, 200)

    def test_activity_log_view_accessible_to_staff(self):
        """Test that activity log view is accessible to staff."""
        response = self.client.get(reverse('user_activity_log'))
        self.assertEqual(response.status_code, 200)

    def test_activity_log_view_context_data(self):
        """Test that activity log view includes required context data."""
        from dlux.models import UserActivityLog
        UserActivityLog.objects.create(
            created_by=self.user,
            action='CREATE',
            model_name='TestModel'
        )
        
        response = self.client.get(reverse('user_activity_log'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('filter', response.context)
        self.assertIn('table', response.context)
        self.assertEqual(response.context['ribbon'].subtitle, get_strings()['activity_log_desc'])
        self.assertEqual(response.context['filter'].form.fields['keyword'].label, '')

    def test_activity_log_view_translates_system_settings_model_name_in_arabic(self):
        from dlux.models import UserActivityLog

        UserActivityLog.objects.create(
            created_by=self.user,
            action='UPDATE',
            model_name='System Settings',
        )
        session = self.client.session
        session['lang'] = 'ar'
        session.save()

        response = self.client.get(reverse('user_activity_log'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'إعدادات النظام')

    def test_activity_log_view_keeps_inline_filter_labels_on_bound_get_requests(self):
        from dlux.models import UserActivityLog

        UserActivityLog.objects.create(
            created_by=self.user,
            action='CREATE',
            model_name='Keyword Match',
        )

        response = self.client.get(reverse('user_activity_log'), {'keyword': 'match', 'page': 1})

        self.assertEqual(response.status_code, 200)
        self.assertIn('filter', response.context)
        self.assertEqual(response.context['filter'].form.fields['keyword'].label, '')
        self.assertTrue(response.context['filter'].form.fields['keyword'].widget.attrs.get('placeholder'))

    def test_activity_log_view_uses_table_pagination_without_double_paginating_page_two(self):
        from dlux.models import UserActivityLog

        initial_count = UserActivityLog.objects.count()
        for index in range(14):
            UserActivityLog.objects.create(
                created_by=self.user,
                action='CREATE',
                model_name=f'Entry {index}',
            )

        response = self.client.get(reverse('user_activity_log'), {'per_page': 10, 'page': 2})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['table'].page.number, 2)
        self.assertEqual(response.context['table'].paginator.num_pages, 2)
        total = response.context['table'].paginator.count
        self.assertEqual(len(response.context['table'].page.object_list), total - 10)

    def test_activity_log_queryset_prefetches_table_accessor_relations(self):
        from dlux.models import UserActivityLog
        from dlux.views.activitylog import UserActivityLogView

        scope = Scope.objects.create(name='Log Scope')
        self.user.profile.scope = scope
        self.user.profile.save(update_fields=['scope'])
        for index in range(8):
            UserActivityLog.objects.create(
                created_by=self.user,
                action='CREATE',
                model_name=f'Entry {index}',
            )

        request = RequestFactory().get(reverse('user_activity_log'))
        request.user = self.user

        def walk():
            """Touch every relation the table's accessors reach.

            A fresh view each time: the ribbon caches its tab strip per instance,
            so reusing one would measure cache warmth rather than the query cost.
            """
            view = UserActivityLogView()
            view.request = request
            view.args = ()
            view.kwargs = {}
            logs = list(view.get_queryset())
            for log in logs:
                if log.created_by and getattr(log.created_by, 'profile', None):
                    scope = getattr(log.created_by.profile, 'scope', None)
                    if scope:
                        _ = scope.name

        walk()  # warm the settings caches, which are process-wide, not per view

        with CaptureQueriesContext(connection) as first:
            walk()

        for index in range(8, 40):
            UserActivityLog.objects.create(
                created_by=self.user,
                action='CREATE',
                model_name=f'Entry {index}',
            )

        with CaptureQueriesContext(connection) as second:
            walk()

        # The number, not a ceiling: what this guards is that reading the table's
        # relations costs the same for 40 rows as for 8. A fixed ceiling had to be
        # raised whenever the page gained a constant query — the ribbon's tab-count
        # aggregate, say — which is exactly the kind of edit that quietly disarms
        # an N+1 guard. Growing with the row count is the failure worth catching.
        self.assertEqual(
            len(second), len(first),
            f'query count grew with row count: {len(first)} -> {len(second)}',
        )

    def test_activity_log_detail_view_renders_structured_changes_and_masks_totp_secret(self):
        from dlux.models import UserActivityLog

        self.user.is_superuser = True
        self.user.save(update_fields=['is_superuser'])

        log = UserActivityLog.objects.create(
            created_by=self.user,
            action='UPDATE',
            model_name='User Profile',
            object_id=self.user.pk,
            details={
                'first_name': {'old': 'Old', 'new': 'New'},
                'totp_secret': {'old': 'RAWOLDSECRET', 'new': 'RAWNEWSECRET'},
            },
        )

        response = self.client.get(reverse('user_activity_log_detail', args=[log.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'dlux-log-detail-panel')
        self.assertContains(response, 'dlux-log-detail-item')
        self.assertContains(response, 'dlux-log-detail-status is-changed')
        self.assertContains(response, '********')
        self.assertNotContains(response, 'RAWOLDSECRET')
        self.assertNotContains(response, 'RAWNEWSECRET')

    def test_activity_log_detail_view_hides_superuser_logs_from_non_superuser_staff(self):
        from dlux.models import UserActivityLog

        superuser = User.objects.create_superuser(
            username='rootlog',
            email='rootlog@example.com',
            password='rootlogpass123'
        )
        log = UserActivityLog.objects.create(
            created_by=superuser,
            action='UPDATE',
            model_name='System Settings',
        )

        response = self.client.get(reverse('user_activity_log_detail', args=[log.pk]))

        self.assertEqual(response.status_code, 404)

    def test_activity_log_detail_requires_explicit_permission(self):
        from dlux.models import UserActivityLog

        self.user.user_permissions.remove(self.view_activitylog_permission)
        log = UserActivityLog.objects.create(
            created_by=self.user,
            action='UPDATE',
            model_name='System Settings',
        )

        response = self.client.get(reverse('user_activity_log_detail', args=[log.pk]))

        self.assertEqual(response.status_code, 403)


class SecurityHardeningViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        self.superuser = User.objects.create_superuser(
            username='root',
            email='root@example.com',
            password='rootpass123'
        )
        self.regular_user = User.objects.create_user(
            username='regular',
            email='regular@example.com',
            password='regularpass123'
        )
        self.other_user = User.objects.create_user(
            username='other',
            email='other@example.com',
            password='otherpass123'
        )
        self.staff_user = User.objects.create_user(
            username='staffer',
            email='staff@example.com',
            password='staffpass123',
            is_staff=True,
        )
        self.scope_a = Scope.objects.create(name='Scope A')
        self.scope_b = Scope.objects.create(name='Scope B')
        self.staff_user.profile.scope = self.scope_a
        self.staff_user.profile.save(update_fields=['scope'])
        self.other_user.profile.scope = self.scope_b
        self.other_user.profile.save(update_fields=['scope'])

    def _grant_section_permission(self, user, codename):
        content_type = ContentType.objects.get_for_model(Section, for_concrete_model=False)
        permission, _ = Permission.objects.get_or_create(
            codename=codename,
            content_type=content_type,
            defaults={'name': codename.replace('_', ' ').title()},
        )
        user.user_permissions.add(permission)
        return permission

    def _grant_user_permission(self, user, codename):
        content_type = ContentType.objects.get_for_model(User)
        permission = Permission.objects.get(codename=codename, content_type=content_type)
        user.user_permissions.add(permission)
        return permission

    def test_generic_modal_manager_requires_model_permissions(self):
        self.client.login(username='regular', password='regularpass123')

        response = self.client.get(
            reverse('modal_manager', args=['auth', 'User', 'new']),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 403)

    def test_generic_modal_delete_requires_model_permissions(self):
        self.client.login(username='regular', password='regularpass123')

        response = self.client.post(
            reverse('modal_delete', args=['auth', 'User', self.other_user.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 403)

    def test_generic_modal_manager_allows_manage_sections_for_section_models(self):
        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        with patch.object(Scope, 'is_section', True, create=True):
            response = self.client.get(
                reverse('modal_manager', args=['dlux', 'Scope', 'new']),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)

    def test_generic_modal_delete_allows_manage_sections_for_section_models(self):
        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')
        scope = Scope.objects.create(name='Unused Section Delete')

        with patch.object(Scope, 'is_section', True, create=True):
            response = self.client.post(
                reverse('modal_delete', args=['dlux', 'Scope', scope.pk]),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
        self.assertFalse(Scope.objects.filter(pk=scope.pk).exists())

    def test_profile_edit_modal_is_self_only(self):
        self.client.login(username='regular', password='regularpass123')

        forbidden = self.client.get(
            reverse('modal_profile_edit', args=[self.other_user.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        allowed = self.client.get(
            reverse('modal_profile_edit', args=[self.regular_user.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(allowed.status_code, 200)

    def test_user_management_modals_require_staff(self):
        self.client.login(username='regular', password='regularpass123')

        create_response = self.client.get(
            reverse('modal_user'),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        edit_response = self.client.get(
            reverse('modal_user_edit', args=[self.other_user.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(create_response.status_code, 403)
        self.assertEqual(edit_response.status_code, 403)

    def test_user_create_modal_renders_wizard_actions_for_cancel_and_step_navigation(self):
        self.client.login(username='root', password='rootpass123')

        response = self.client.get(
            reverse('modal_user'),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertIn('data-bs-dismiss="modal"', payload['html'])
        self.assertIn('dlux-btn-prev d-none', payload['html'])
        self.assertIn('dlux-btn-next', payload['html'])
        self.assertIn('dlux-btn-submit d-none', payload['html'])
        self.assertIn('name="force_password_change"', payload['html'])

    def test_user_create_modal_can_require_first_login_password_change(self):
        self.client.login(username='root', password='rootpass123')

        response = self.client.post(
            reverse('modal_user'),
            {
                'username': 'mustchange',
                'password1': 'Initialpass123!',
                'password2': 'Initialpass123!',
                'first_name': 'Must',
                'last_name': 'Change',
                'email': 'mustchange@example.com',
                'is_active': 'on',
                'force_password_change': 'on',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(json.loads(response.content)['success'])
        user = User.objects.get(username='mustchange')
        self.assertTrue(user.profile.preferences.get('force_password_change'))

    def test_forced_password_change_redirects_until_profile_password_update(self):
        forced_user = User.objects.create_user(
            username='forceduser',
            email='forced@example.com',
            password='Initialpass123!',
        )
        forced_user.profile.preferences = {'force_password_change': True}
        forced_user.profile.save(update_fields=['preferences'])
        self.client.login(username='forceduser', password='Initialpass123!')

        blocked = self.client.get(reverse('manage_users'))
        self.assertEqual(blocked.status_code, 302)
        self.assertTrue(blocked['Location'].endswith(f"{reverse('user_profile')}?force_password_change=1"))

        profile_response = self.client.get(reverse('user_profile'))
        self.assertEqual(profile_response.status_code, 200)
        self.assertTrue(profile_response.context['force_password_change_required'])

        changed = self.client.post(
            reverse('user_profile'),
            {
                'old_password': 'Initialpass123!',
                'new_password1': 'Changedpass123!',
                'new_password2': 'Changedpass123!',
            },
        )

        self.assertEqual(changed.status_code, 302)
        forced_user.profile.refresh_from_db()
        self.assertNotIn('force_password_change', forced_user.profile.preferences)

        after_change = self.client.get(reverse('manage_users'))
        self.assertFalse(
            after_change.status_code == 302
            and after_change['Location'].endswith(f"{reverse('user_profile')}?force_password_change=1")
        )

    def test_forced_password_change_rejects_current_password_reuse(self):
        forced_user = User.objects.create_user(
            username='forcedsame',
            email='forcedsame@example.com',
            password='Initialpass123!',
        )
        original_password_hash = forced_user.password
        forced_user.profile.preferences = {'force_password_change': True}
        forced_user.profile.save(update_fields=['preferences'])
        self.client.login(username='forcedsame', password='Initialpass123!')

        response = self.client.post(
            reverse('user_profile'),
            {
                'old_password': 'Initialpass123!',
                'new_password1': 'Initialpass123!',
                'new_password2': 'Initialpass123!',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['password_form'].errors.as_data()['new_password2'][0].code, 'password_unchanged')
        forced_user.refresh_from_db()
        self.assertEqual(forced_user.password, original_password_hash)
        forced_user.profile.refresh_from_db()
        self.assertTrue(forced_user.profile.preferences.get('force_password_change'))

    def test_manage_users_requires_view_user_permission_for_staff(self):
        self.client.login(username='staffer', password='staffpass123')

        response = self.client.get(reverse('manage_users'))

        self.assertEqual(response.status_code, 403)

    def test_manage_users_allows_staff_with_view_user_permission(self):
        self._grant_user_permission(self.staff_user, 'view_user')
        self.client.login(username='staffer', password='staffpass123')

        response = self.client.get(reverse('manage_users'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['ribbon'].subtitle, get_strings()['manage_users_desc'])

    def test_manage_users_uses_table_pagination_without_double_paginating_page_two(self):
        self._grant_user_permission(self.staff_user, 'view_user')
        self.client.login(username='staffer', password='staffpass123')

        for index in range(12):
            user = User.objects.create_user(
                username=f'scopea{index}',
                email=f'scopea{index}@example.com',
                password='scopepass123',
            )
            user.profile.scope = self.scope_a
            user.profile.save(update_fields=['scope'])

        response = self.client.get(reverse('manage_users'), {'per_page': 10, 'page': 2})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['table'].page.number, 2)
        self.assertEqual(response.context['table'].paginator.num_pages, 2)
        self.assertEqual(len(response.context['table'].page.object_list), 3)

    def test_manage_users_queryset_prefetches_table_accessor_relations(self):
        from dlux.models import PublicRegistration
        from dlux.views.users import UserListView

        self._grant_user_permission(self.staff_user, 'view_user')
        manage_staff = Permission.objects.get(
            content_type=ContentType.objects.get(app_label='dlux', model='profile'),
            codename='manage_staff',
        )
        group = Group.objects.create(name='Scoped Delegators')
        group.permissions.add(manage_staff)

        for index in range(8):
            user = User.objects.create_user(
                username=f'perf-scope-{index}',
                email=f'perf-scope-{index}@example.com',
                password='scopepass123',
                is_staff=index % 2 == 0,
            )
            user.profile.scope = self.scope_a
            user.profile.phone = f'555-010{index}'
            user.profile.save(update_fields=['scope', 'phone'])
            if index % 2 == 0:
                user.groups.add(group)
            if index == 0:
                PublicRegistration.objects.create(
                    user=user,
                    email=user.email,
                    expires_at=timezone.now() + timedelta(days=1),
                )

        request = RequestFactory().get(reverse('manage_users'))
        request.user = self.staff_user
        view = UserListView()
        view.request = request
        view.args = ()
        view.kwargs = {}

        users = list(view.get_queryset())
        with CaptureQueriesContext(connection) as captured:
            for user in users:
                _ = user.profile.phone
                if user.profile.scope:
                    _ = user.profile.scope.name
                try:
                    _ = user.public_registration
                except PublicRegistration.DoesNotExist:
                    pass
                get_user_management_tier_state_for_user(user, strings={'_': '_'})

        self.assertEqual(len(captured), 0)

    def test_manage_users_central_staff_excludes_global_staff_group_members(self):
        central_staff = User.objects.create_user(
            username='centralviewer',
            email='centralviewer@example.com',
            password='centralpass123',
            is_staff=True,
        )
        global_staff = User.objects.create_user(
            username='globaltarget',
            email='globaltarget@example.com',
            password='globalpass123',
            is_staff=True,
        )
        regular_staff = User.objects.create_user(
            username='centraltarget',
            email='centraltarget@example.com',
            password='targetpass123',
            is_staff=True,
        )
        content_type = ContentType.objects.get(app_label='dlux', model='profile')
        manage_scopes = Permission.objects.get(content_type=content_type, codename='manage_scopes')
        group = Group.objects.create(name='Global Staff')
        group.permissions.add(manage_scopes)
        global_staff.groups.add(group)

        self.client.login(username='centralviewer', password='centralpass123')
        response = self.client.get(reverse('manage_users'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, regular_staff.username)
        self.assertNotContains(response, global_staff.username)

    def test_user_management_modal_enforces_scope_rules(self):
        self.client.login(username='staffer', password='staffpass123')

        response = self.client.get(
            reverse('modal_user_edit', args=[self.other_user.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 403)

    def test_user_detail_modal_enforces_scope_rules(self):
        self._grant_user_permission(self.staff_user, 'view_user')
        self.client.login(username='staffer', password='staffpass123')

        response = self.client.get(reverse('user_detail_modal', args=[self.other_user.pk]))

        self.assertEqual(response.status_code, 403)

    def test_user_detail_modal_blocks_superuser_targets_for_non_superuser_staff(self):
        self._grant_user_permission(self.staff_user, 'view_user')
        self.client.login(username='staffer', password='staffpass123')

        response = self.client.get(reverse('user_detail_modal', args=[self.superuser.pk]))

        self.assertEqual(response.status_code, 403)

    def test_user_detail_modal_requires_view_user_permission(self):
        self.client.login(username='staffer', password='staffpass123')

        response = self.client.get(reverse('user_detail_modal', args=[self.staff_user.pk]))

        self.assertEqual(response.status_code, 403)

    def test_user_detail_modal_hides_recent_logs_without_activity_log_permission(self):
        from dlux.models import UserActivityLog

        self._grant_user_permission(self.staff_user, 'view_user')
        UserActivityLog.objects.create(
            created_by=self.staff_user,
            action='CREATE',
            model_name='User',
        )
        self.client.login(username='staffer', password='staffpass123')

        response = self.client.get(reverse('user_detail_modal', args=[self.staff_user.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context['recent_logs']), [])

    def test_user_detail_modal_shows_computed_staff_tier_summary(self):
        self._grant_user_permission(self.staff_user, 'view_user')
        profile_type = ContentType.objects.get(app_label='dlux', model='profile')
        manage_scopes = Permission.objects.get(content_type=profile_type, codename='manage_scopes')
        manage_staff = Permission.objects.get(content_type=profile_type, codename='manage_staff')
        target = User.objects.create_user(
            username='targetglobal',
            email='targetglobal@example.com',
            password='targetglobalpass123',
            is_staff=True,
        )
        target.user_permissions.add(manage_scopes, manage_staff)
        self.client.login(username='root', password='rootpass123')

        response = self.client.get(reverse('user_detail_modal', args=[target.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Global Staff')
        self.assertContains(response, 'Can Assign Staff Roles')
        self.assertContains(response, 'dlux-staff-tier-badge--global_staff')

    def test_reset_password_requires_change_user_permission(self):
        self.client.login(username='staffer', password='staffpass123')

        response = self.client.post(
            reverse('reset_password', args=[self.regular_user.pk]),
            {
                'reset_password-new_password1': 'ResetPass456!',
                'reset_password-new_password2': 'ResetPass456!',
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_reset_password_enforces_scope_rules_even_with_change_permission(self):
        self._grant_user_permission(self.staff_user, 'change_user')
        self.client.login(username='staffer', password='staffpass123')

        response = self.client.post(
            reverse('reset_password', args=[self.other_user.pk]),
            {
                'reset_password-new_password1': 'ResetPass456!',
                'reset_password-new_password2': 'ResetPass456!',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('manage_users'))
        self.other_user.refresh_from_db()
        self.assertFalse(self.other_user.check_password('ResetPass456!'))

    def test_reset_password_rejects_current_password_reuse(self):
        self.client.login(username='root', password='rootpass123')
        original_password_hash = self.regular_user.password

        response = self.client.post(
            reverse('reset_password', args=[self.regular_user.pk]),
            {
                'reset_password-new_password1': 'regularpass123',
                'reset_password-new_password2': 'regularpass123',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.regular_user.refresh_from_db()
        self.assertEqual(self.regular_user.password, original_password_hash)
        self.assertTrue(self.regular_user.check_password('regularpass123'))

    def test_reset_password_success_notifies(self):
        self.client.login(username='root', password='rootpass123')

        response = self.client.post(
            reverse('reset_password', args=[self.regular_user.pk]),
            {
                'reset_password-username': self.regular_user.username,
                'reset_password-new_password1': 'ResetPass456!',
                'reset_password-new_password2': 'ResetPass456!',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.regular_user.refresh_from_db()
        self.assertTrue(self.regular_user.check_password('ResetPass456!'))
        notification = apps.get_model('dlux', 'DluxNotification').objects.get(action='user_password_reset')
        self.assertEqual(notification.metadata['message_key'], 'msg_user_password_reset')

    def test_reset_password_dialog_success_answers_json(self):
        self.client.login(username='root', password='rootpass123')

        response = self.client.post(
            reverse('reset_password', args=[self.regular_user.pk]),
            {
                'reset_password-username': self.regular_user.username,
                'reset_password-new_password1': 'ResetPass456!',
                'reset_password-new_password2': 'ResetPass456!',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'ok': True, 'reload': True})
        self.regular_user.refresh_from_db()
        self.assertTrue(self.regular_user.check_password('ResetPass456!'))
        self.assertTrue(apps.get_model('dlux', 'DluxNotification').objects.filter(action='user_password_reset').exists())

    def _require_strong_passwords(self):
        from django.contrib.auth.password_validation import get_default_password_validators

        validators = override_settings(
            AUTH_PASSWORD_VALIDATORS=[{'NAME': 'dlux.auth.password_validation.DluxStrongPasswordValidator'}],
        )
        validators.enable()
        self.addCleanup(validators.disable)
        get_default_password_validators.cache_clear()
        self.addCleanup(get_default_password_validators.cache_clear)
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {
            **(settings_obj.auth_config or {}),
            'enforce_strong_passwords': True,
            'strong_password_min_length': 12,
        }
        settings_obj.save()
        cache.clear()

    def _post_short_reset(self, **extra):
        return self.client.post(
            reverse('reset_password', args=[self.regular_user.pk]),
            {
                'reset_password-username': self.regular_user.username,
                'reset_password-new_password1': 'Ab1!cdef',
                'reset_password-new_password2': 'Ab1!cdef',
            },
            **extra,
        )

    def test_reset_password_too_short_is_shown_in_the_dialog(self):
        self._require_strong_passwords()
        self.client.login(username='root', password='rootpass123')
        original_password_hash = self.regular_user.password

        response = self._post_short_reset(HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(response.status_code, 400)
        data = response.json()
        self.assertFalse(data['ok'])
        self.assertIn('At least 12 characters', data['html'])
        self.assertIn('is-invalid', data['html'])
        self.assertIn('csrfmiddlewaretoken', data['html'])
        self.assertNotIn('Ab1!cdef', data['html'])
        self.regular_user.refresh_from_db()
        self.assertEqual(self.regular_user.password, original_password_hash)
        self.assertFalse(
            apps.get_model('dlux', 'DluxNotification').objects.filter(action='user_password_reset_invalid').exists()
        )

    def test_reset_password_too_short_without_script_redirects_and_notifies(self):
        self._require_strong_passwords()
        self.client.login(username='root', password='rootpass123')
        original_password_hash = self.regular_user.password

        response = self._post_short_reset()

        self.assertEqual(response.status_code, 302)
        self.regular_user.refresh_from_db()
        self.assertEqual(self.regular_user.password, original_password_hash)
        notification = apps.get_model('dlux', 'DluxNotification').objects.get(action='user_password_reset_invalid')
        self.assertEqual(notification.metadata['message_key'], 'err_user_password_reset_invalid')

    def test_reset_password_dialog_refuses_an_unmanageable_user(self):
        self.client.login(username='regular', password='regularpass123')
        self.regular_user.is_staff = True
        self.regular_user.save()
        root = User.objects.get(username='root')

        response = self.client.post(
            reverse('reset_password', args=[root.pk]),
            {'reset_password-new_password1': 'ResetPass456!', 'reset_password-new_password2': 'ResetPass456!'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 403)
        root.refresh_from_db()
        self.assertFalse(root.check_password('ResetPass456!'))

    def test_manage_sections_requires_sections_view_permission(self):
        self.client.login(username='regular', password='regularpass123')

        response = self.client.get(reverse('manage_sections'))

        self.assertEqual(response.status_code, 403)

    def test_manage_sections_allows_view_only_permission_for_get(self):
        self._grant_section_permission(self.regular_user, 'view_sections')
        self.client.login(username='regular', password='regularpass123')

        response = self.client.get(reverse('manage_sections'))

        self.assertEqual(response.status_code, 200)

    def test_manage_sections_table_is_not_wrapped_in_page_card(self):
        self._grant_section_permission(self.regular_user, 'view_sections')
        self.client.login(username='regular', password='regularpass123')
        Scope.objects.create(name='Section Table Surface')
        mock_section = [{
            'model': Scope,
            'model_name': 'scope',
            'app_label': 'dlux',
            'verbose_name': 'Scope',
            'verbose_name_plural': 'Scopes',
            'form_class': None,
            'table_class': None,
            'filter_class': None,
            'subsections': [],
        }]
        from dlux.utils.crud import _build_generic_table_class
        from dlux.views import sections as section_views

        mock_section[0]['form_class'] = section_views.resolve_form_class_for_model(Scope)
        mock_section[0]['table_class'] = _build_generic_table_class(Scope)

        with patch('dlux.views.sections.discover_section_models', return_value=mock_section):
            response = self.client.get(reverse('manage_sections') + '?model=scope')

        html = response.content.decode()
        self.assertEqual(response.status_code, 200)
        self.assertIn('dlux-table-shell', html)
        self.assertNotIn('card border-0 shadow-sm pt-2', html)
        self.assertNotIn('data-dlux-section-add', html)
        self.assertNotIn('data-dlux-section-form-panel', html)

    def test_sections_own_one_keyword_field_with_or_without_project_filters(self):
        import django_filters
        from dlux.utils.crud import _build_generic_filter_class, _build_generic_table_class
        from dlux.views import sections as section_views

        class ProjectFilter(django_filters.FilterSet):
            name = django_filters.CharFilter(lookup_expr='icontains')

            class Meta:
                model = Scope
                fields = ['name']

            @property
            def qs(self):
                return super().qs.exclude(name='Hidden Needle')

        self._grant_section_permission(self.regular_user, 'view_sections')
        self.client.login(username='regular', password='regularpass123')
        match = Scope.objects.create(name='Different name', description='Unique Needle')
        Scope.objects.create(name='Not matching', description='Unrelated')
        hidden = Scope.objects.create(name='Hidden Needle')
        for filter_class in (None, ProjectFilter, _build_generic_filter_class(Scope)):
            with self.subTest(filter_class=filter_class):
                section = [{
                    'model': Scope, 'model_name': 'scope', 'app_label': 'dlux',
                    'verbose_name': 'Scope', 'verbose_name_plural': 'Scopes',
                    'form_class': section_views.resolve_form_class_for_model(Scope),
                    'table_class': _build_generic_table_class(Scope),
                    'filter_class': filter_class, 'subsections': [],
                }]
                with patch('dlux.views.sections.discover_section_models', return_value=section):
                    response = self.client.get(reverse('manage_sections'), {
                        'model': 'scope', 'keyword': 'Needle', 'name': 'Not matching',
                    })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(list(response.context['filter'].form.fields), ['keyword'])
                self.assertEqual([slot.names for slot in response.context['ribbon'].primary], [('keyword',)])
                self.assertFalse(response.context['ribbon'].advanced)
                records = {row.pk for row in response.context['table'].data}
                self.assertIn(match.pk, records)
                if filter_class is ProjectFilter:
                    self.assertNotIn(hidden.pk, records, 'project base restrictions remain enforced')
                self.assertNotIn('data-bs-target="#dlux-ribbon-advanced"', response.content.decode())

    def test_section_data_reaches_the_page_through_json_script(self):
        import json

        self._grant_section_permission(self.regular_user, 'view_sections')
        self.client.login(username='regular', password='regularpass123')
        from dlux.utils.crud import _build_generic_table_class
        from dlux.views import sections as section_views

        mock_section = [{
            'model': Scope, 'model_name': 'scope', 'app_label': 'dlux',
            'verbose_name': 'Scope', 'verbose_name_plural': 'Scopes',
            'form_class': section_views.resolve_form_class_for_model(Scope),
            'table_class': _build_generic_table_class(Scope),
            'filter_class': None, 'subsections': [],
        }]
        with patch('dlux.views.sections.discover_section_models', return_value=mock_section):
            response = self.client.get(reverse('manage_sections') + '?model=scope')

        html = response.content.decode()
        match = re.search(r'<script id="sectionData" type="application/json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(match)
        data = json.loads(match.group(1))
        self.assertEqual(data['model'], 'scope')
        self.assertEqual(data['deleteUrl'], reverse('delete_section'))
        self.assertEqual(data['detailsUrl'], reverse('get_section_details'))
        self.assertIs(data['formOpen'], False)
        self.assertTrue(data['csrf'])

    def test_hiding_the_sections_button_leaves_the_page_reachable(self):
        """The switch hides the button in the user menu, nothing more.

        It used to 404 `manage_sections` and its endpoints as well, which made a
        Sections Manager entry placed through the sidebar builder dead on arrival —
        the entry rendered and every click on it answered 404. Permissions still
        decide who may open it.
        """
        settings_obj = SystemSettings.load()
        settings_obj.titlebar_config = {**(settings_obj.titlebar_config or {}), 'show_sections_button': False}
        settings_obj.save()
        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        self.assertEqual(self.client.get(reverse('manage_sections')).status_code, 200)

        response = self.client.get(
            reverse('get_section_details'),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertNotEqual(response.status_code, 404)

    def test_manage_sections_post_requires_manage_sections_permission(self):
        self._grant_section_permission(self.regular_user, 'view_sections')
        self.client.login(username='regular', password='regularpass123')

        response = self.client.post(reverse('manage_sections'))

        self.assertEqual(response.status_code, 403)

    def test_add_subsection_requires_manage_sections_permission(self):
        self._grant_section_permission(self.regular_user, 'view_sections')
        self.client.login(username='regular', password='regularpass123')

        response = self.client.post(reverse('add_subsection'))

        self.assertEqual(response.status_code, 403)

    def test_get_section_details_requires_sections_view_permission(self):
        self.client.login(username='regular', password='regularpass123')

        response = self.client.get(reverse('get_section_details'))

        self.assertEqual(response.status_code, 403)

    def test_get_section_details_rejects_non_section_models_even_with_sections_permission(self):
        self._grant_section_permission(self.regular_user, 'view_sections')
        self.client.login(username='regular', password='regularpass123')

        response = self.client.get(
            reverse('get_section_details'),
            {'model': 'user', 'pk': self.other_user.pk},
        )

        self.assertEqual(response.status_code, 404)

    def test_delete_section_rejects_non_section_models_even_with_manage_permission(self):
        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        response = self.client.post(
            reverse('delete_section'),
            json.dumps({'model': 'user', 'pk': self.other_user.pk}),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 404)

    def test_delete_section_blocks_and_reports_related_records(self):
        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')
        scope = Scope.objects.create(name='Section Delete Block Scope')
        self.other_user.profile.scope = scope
        self.other_user.profile.save(update_fields=['scope'])
        allowed_section = {'model': Scope, 'model_name': 'scope'}

        with patch('dlux.views.sections._resolve_allowed_section_definition', return_value=allowed_section):
            response = self.client.post(
                reverse('delete_section'),
                json.dumps({'model': 'scope', 'pk': scope.pk}),
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload['success'])
        self.assertTrue(payload['related'])
        self.assertTrue(Scope.objects.filter(pk=scope.pk).exists())

    def test_add_subsection_rejects_non_subsection_models_even_with_manage_permission(self):
        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        response = self.client.post(
            reverse('add_subsection') + '?model=user',
            {'username': 'should-not-work'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 404)
        payload = json.loads(response.content)
        self.assertFalse(payload['success'])

    def test_invalid_subsection_post_does_not_create_record_when_form_fails(self):
        class RejectingScopeForm(forms.ModelForm):
            class Meta:
                model = Scope
                fields = ['name']

            def clean(self):
                cleaned = super().clean()
                raise forms.ValidationError('Blocked by validation')

        self._grant_section_permission(self.superuser, 'manage_sections')
        self.client.login(username='root', password='rootpass123')

        allowed_subsection = {'model': Scope, 'model_name': 'scope'}

        with patch('dlux.views.sections._resolve_allowed_subsection_definition', return_value=allowed_subsection), \
             patch('dlux.views.sections.resolve_form_class_for_model', return_value=RejectingScopeForm), \
             patch('dlux.views.sections._create_minimal_instance_from_post', side_effect=AssertionError('fallback should not run')):
            response = self.client.post(
                reverse('add_subsection') + '?model=scope',
                {'name': 'ShouldNotCreate'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertFalse(payload['success'])
        self.assertFalse(Scope.objects.filter(name='ShouldNotCreate').exists())

    @expect_logs(('dlux', 'ERROR'))
    def test_get_section_details_returns_sanitized_error_payload(self):
        self._grant_section_permission(self.regular_user, 'view_sections')
        self.client.login(username='regular', password='regularpass123')
        scope = Scope.objects.create(name='Visible Scope')
        allowed_section = {'model': Scope, 'model_name': 'scope'}

        with patch('dlux.views.sections._resolve_allowed_section_definition', return_value=allowed_section), \
             patch('dlux.views.sections.collect_related_objects', side_effect=RuntimeError('sensitive traceback marker')):
            response = self.client.get(reverse('get_section_details'), {'model': 'scope', 'pk': scope.pk})

        self.assertEqual(response.status_code, 500)
        payload = json.loads(response.content)
        self.assertFalse(payload['success'])
        self.assertNotIn('sensitive traceback marker', payload['error'])
        self.assertNotIn('traceback', payload)

    def test_manage_sections_sets_textarea_rows_to_2(self):
        class ScopeWithNotesForm(forms.ModelForm):
            notes = forms.CharField(widget=forms.Textarea, required=False)

            class Meta:
                model = Scope
                fields = ['name', 'notes']

        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        mock_section = [{
            'model': Scope,
            'model_name': 'scope',
            'app_label': 'dlux',
            'verbose_name': 'Scope',
            'verbose_name_plural': 'Scopes',
            'form_class': ScopeWithNotesForm,
            'table_class': None,
            'filter_class': None,
            'subsections': [],
        }]

        from dlux.utils.crud import _build_generic_table_class
        mock_section[0]['table_class'] = _build_generic_table_class(Scope)

        with patch('dlux.views.sections.discover_section_models', return_value=mock_section):
            response = self.client.get(reverse('manage_sections') + '?model=scope')

        self.assertEqual(response.status_code, 200)
        form = response.context.get('form')
        self.assertIsNotNone(form)
        self.assertIn('notes', form.fields)
        self.assertEqual(form.fields['notes'].widget.attrs.get('rows'), 2)
        html = response.content.decode()
        self.assertIn('rows="2"', html)

    def test_manage_sections_auto_layout_uses_grid_and_footer_toggles(self):
        class ScopeAutoForm(forms.ModelForm):
            section = forms.ChoiceField(choices=(('main', 'Main'), ('extra', 'Extra')))
            enabled = forms.BooleanField(required=False, label='Enabled')

            class Meta:
                model = Scope
                fields = ['name', 'default_theme', 'description', 'section', 'enabled']

        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        mock_section = [{
            'model': Scope,
            'model_name': 'scope',
            'app_label': 'dlux',
            'verbose_name': 'Scope',
            'verbose_name_plural': 'Scopes',
            'form_class': ScopeAutoForm,
            'table_class': None,
            'filter_class': None,
            'subsections': [],
        }]

        from dlux.utils.crud import _build_generic_table_class
        mock_section[0]['table_class'] = _build_generic_table_class(Scope)

        with patch('dlux.views.sections.discover_section_models', return_value=mock_section):
            response = self.client.get(reverse('manage_sections') + '?model=scope')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('col-12 col-lg-6 dlux-section-form-field', html)
        self.assertIn('name="section"', html)
        self.assertIn('name="default_theme"', html)
        self.assertIn('dlux-section-form-footer', html)
        self.assertIn("data-dlux-settings-toggle-field='enabled'", html)
        self.assertIn("name='enabled'", html)
        self.assertLess(html.index("data-dlux-settings-toggle-field='enabled'"), html.index('dlux-form-action-primary'))
        form_fragment = html[:html.index('<h2 class="page-title">')]
        self.assertIn('data-dlux-section-add="true"', html)
        self.assertIn('data-dlux-section-form-panel', form_fragment)
        self.assertNotIn('collapse show mb-4 no-print', form_fragment)
        self.assertNotIn('col-auto align-self-end mb-3', html)

    def test_manage_sections_add_query_opens_blank_form_panel(self):
        class ScopeAutoForm(forms.ModelForm):
            class Meta:
                model = Scope
                fields = ['name']

        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        mock_section = [{
            'model': Scope,
            'model_name': 'scope',
            'app_label': 'dlux',
            'verbose_name': 'Scope',
            'verbose_name_plural': 'Scopes',
            'form_class': ScopeAutoForm,
            'table_class': None,
            'filter_class': None,
            'subsections': [],
        }]

        from dlux.utils.crud import _build_generic_table_class
        mock_section[0]['table_class'] = _build_generic_table_class(Scope)

        with patch('dlux.views.sections.discover_section_models', return_value=mock_section):
            response = self.client.get(reverse('manage_sections') + '?model=scope&form=add')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        form_fragment = html[:html.index('<h2 class="page-title">')]
        self.assertIn('collapse show mb-4 no-print', form_fragment)
        self.assertIn('data-dlux-section-form-mode="add"', form_fragment)
        self.assertIn('action="/sys/sections/?model=scope&amp;form=add"', form_fragment)
        # One dismiss, in the action row beside Save: the card header used to
        # carry a second one for the same thing.
        self.assertEqual(form_fragment.count('data-dlux-section-cancel'), 1)
        self.assertNotIn('justify-content-between gap-3 pb-0', form_fragment)

    def test_manage_sections_invalid_post_keeps_form_panel_open(self):
        class ScopeAutoForm(forms.ModelForm):
            class Meta:
                model = Scope
                fields = ['name']

        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        mock_section = [{
            'model': Scope,
            'model_name': 'scope',
            'app_label': 'dlux',
            'verbose_name': 'Scope',
            'verbose_name_plural': 'Scopes',
            'form_class': ScopeAutoForm,
            'table_class': None,
            'filter_class': None,
            'subsections': [],
        }]

        from dlux.utils.crud import _build_generic_table_class
        mock_section[0]['table_class'] = _build_generic_table_class(Scope)

        with patch('dlux.views.sections.discover_section_models', return_value=mock_section):
            response = self.client.post(reverse('manage_sections') + '?model=scope', {'name': ''})

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        form_fragment = html[:html.index('<h2 class="page-title">')]
        self.assertIn('collapse show mb-4 no-print', form_fragment)
        self.assertIn('data-dlux-section-form-mode="add"', form_fragment)
        self.assertFalse(Scope.objects.filter(name='').exists())

    def test_manage_sections_auto_layout_shows_cancel_only_while_editing(self):
        class ScopeAutoForm(forms.ModelForm):
            enabled = forms.BooleanField(required=False, label='Enabled')

            class Meta:
                model = Scope
                fields = ['name', 'enabled']

        scope = Scope.objects.create(name='Editable Scope')
        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        mock_section = [{
            'model': Scope,
            'model_name': 'scope',
            'app_label': 'dlux',
            'verbose_name': 'Scope',
            'verbose_name_plural': 'Scopes',
            'form_class': ScopeAutoForm,
            'table_class': None,
            'filter_class': None,
            'subsections': [],
        }]

        from dlux.utils.crud import _build_generic_table_class
        mock_section[0]['table_class'] = _build_generic_table_class(Scope)

        with patch('dlux.views.sections.discover_section_models', return_value=mock_section):
            response = self.client.get(reverse('manage_sections') + f'?model=scope&id={scope.pk}')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        form_fragment = html[:html.index('<h2 class="page-title">')]
        self.assertIn('collapse show mb-4 no-print', form_fragment)
        self.assertIn('data-dlux-section-form-mode="edit"', form_fragment)
        self.assertIn('dlux-form-action-neutral', form_fragment)

    def test_manage_sections_auto_footer_can_be_field_opt_in(self):
        class ScopeAutoForm(forms.ModelForm):
            reviewed = forms.BooleanField(required=False, label='Reviewed')

            class Meta:
                model = Scope
                fields = ['name', 'reviewed']

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.fields['reviewed'].dlux_footer = True

        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        mock_section = [{
            'model': Scope,
            'model_name': 'scope',
            'app_label': 'dlux',
            'verbose_name': 'Scope',
            'verbose_name_plural': 'Scopes',
            'form_class': ScopeAutoForm,
            'table_class': None,
            'filter_class': None,
            'subsections': [],
        }]

        from dlux.utils.crud import _build_generic_table_class
        mock_section[0]['table_class'] = _build_generic_table_class(Scope)

        with patch('dlux.views.sections.discover_section_models', return_value=mock_section):
            response = self.client.get(reverse('manage_sections') + '?model=scope')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("data-dlux-settings-toggle-field='reviewed'", html)
        self.assertLess(html.index("data-dlux-settings-toggle-field='reviewed'"), html.index('dlux-form-action-primary'))

    def test_manage_sections_respects_declared_footer_bound_fields(self):
        from crispy_forms.helper import FormHelper
        from crispy_forms.layout import Column, Field, Layout, Row

        class ScopeCustomForm(forms.ModelForm):
            enabled = forms.BooleanField(required=False, label='Enabled')

            class Meta:
                model = Scope
                fields = ['name', 'enabled']

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.helper = FormHelper()
                self.helper.form_tag = False
                self.helper.layout = Layout(Row(Column(Field('name'), css_class='col-12')))
                self.dlux_footer_bound_fields = [self['enabled']]

        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        mock_section = [{
            'model': Scope,
            'model_name': 'scope',
            'app_label': 'dlux',
            'verbose_name': 'Scope',
            'verbose_name_plural': 'Scopes',
            'form_class': ScopeCustomForm,
            'table_class': None,
            'filter_class': None,
            'subsections': [],
        }]

        from dlux.utils.crud import _build_generic_table_class
        mock_section[0]['table_class'] = _build_generic_table_class(Scope)

        with patch('dlux.views.sections.discover_section_models', return_value=mock_section):
            response = self.client.get(reverse('manage_sections') + '?model=scope')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("data-dlux-settings-toggle-field='enabled'", html)
        self.assertIn('dlux-section-form-footer', html)
        form_fragment = html[:html.index('<h2 class="page-title">')]
        self.assertNotIn('form-check form-switch', form_fragment)
        self.assertIn('dlux-form-action-primary', form_fragment)
        self.assertIn('dlux-form-action-neutral', form_fragment)

    def test_manage_sections_declared_footer_does_not_add_actions_when_form_has_submit(self):
        from crispy_forms.helper import FormHelper
        from crispy_forms.layout import Column, Field, Layout, Row, Submit

        class ScopeCustomForm(forms.ModelForm):
            enabled = forms.BooleanField(required=False, label='Enabled')

            class Meta:
                model = Scope
                fields = ['name', 'enabled']

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.helper = FormHelper()
                self.helper.form_tag = False
                self.helper.layout = Layout(Row(Column(Field('name'), css_class='col-12')))
                self.helper.add_input(Submit('submit', 'Save'))
                self.dlux_footer_bound_fields = [self['enabled']]

        self._grant_section_permission(self.regular_user, 'manage_sections')
        self.client.login(username='regular', password='regularpass123')

        mock_section = [{
            'model': Scope,
            'model_name': 'scope',
            'app_label': 'dlux',
            'verbose_name': 'Scope',
            'verbose_name_plural': 'Scopes',
            'form_class': ScopeCustomForm,
            'table_class': None,
            'filter_class': None,
            'subsections': [],
        }]

        from dlux.utils.crud import _build_generic_table_class
        mock_section[0]['table_class'] = _build_generic_table_class(Scope)

        with patch('dlux.views.sections.discover_section_models', return_value=mock_section):
            response = self.client.get(reverse('manage_sections') + '?model=scope')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        form_fragment = html[:html.index('<h2 class="page-title">')]
        self.assertIn("data-dlux-settings-toggle-field='enabled'", form_fragment)
        self.assertNotIn('dlux-form-action-primary', form_fragment)
        self.assertIn('dlux-form-action-neutral', form_fragment)



class TwoFactorSecurityViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username='twofa',
            email='twofa@example.com',
            password='twofapass123',
        )
        self.user.profile.is_email_2fa_enabled = True
        self.user.profile.save(update_fields=['is_email_2fa_enabled'])
        self.client = Client()
        self.client.login(username='twofa', password='twofapass123')

    def _prime_pre_2fa_session(self):
        session = self.client.session
        session['pre_2fa_user_id'] = self.user.pk
        session.save()

    def _offer_email_2fa(self):
        offered = patch('dlux.views.twofa.get_2fa_config', return_value={'email': True, 'phone': False, 'totp': True})
        offered.start()
        self.addCleanup(offered.stop)

    def test_email_2fa_is_offered_only_when_switched_on_and_mail_is_ready(self):
        from dlux.views.twofa import get_2fa_config

        for switch, mail, expected in ((False, True, False), (True, False, False), (True, True, True)):
            with self.subTest(switch=switch, mail=mail), \
                 patch('dlux.views.twofa.get_system_config', return_value={'email_2fa': switch}), \
                 patch('dlux.views.twofa.get_email_service_status', return_value={'available': mail}):
                self.assertEqual(get_2fa_config()['email'], expected)

    def test_enable_2fa_refuses_a_method_that_is_not_offered(self):
        self.user.profile.is_email_2fa_enabled = False
        self.user.profile.save(update_fields=['is_email_2fa_enabled'])
        with patch('dlux.views.twofa.get_2fa_config', return_value={'email': False, 'phone': False, 'totp': True}), \
             patch('dlux.views.twofa.send_otp') as send:
            response = self.client.post(reverse('enable_2fa'), {'method': 'email', 'email': 'twofa@example.com'})
        self.assertEqual(response.status_code, 403)
        send.assert_not_called()

    def test_two_factor_mutation_endpoints_reject_get_requests(self):
        before_secret = self.user.profile.totp_secret
        before_codes = list(self.user.profile.backup_codes or [])

        endpoints = [
            reverse('enable_2fa'),
            reverse('setup_totp'),
            reverse('disable_2fa'),
            reverse('generate_backup_codes'),
            reverse('resend_otp_login'),
        ]

        for url in endpoints:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 405)

        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.totp_secret, before_secret)
        self.assertEqual(self.user.profile.backup_codes, before_codes)

    def test_setup_totp_uses_configured_system_name_as_issuer(self):
        captured = {}

        class FakeTOTP:
            def __init__(self, secret):
                self.secret = secret

            def provisioning_uri(self, name, issuer_name):
                captured['name'] = name
                captured['issuer_name'] = issuer_name
                return 'otpauth://totp/test'

        class FakeQr:
            def save(self, buffer, format):
                buffer.write(b'png')

        fake_pyotp = SimpleNamespace(
            random_base32=lambda: 'JBSWY3DPEHPK3PXP',
            TOTP=FakeTOTP,
        )
        fake_qrcode = SimpleNamespace(make=lambda uri: FakeQr())

        with patch('dlux.views.twofa.pyotp', fake_pyotp), \
             patch('dlux.views.twofa.qrcode', fake_qrcode), \
             patch('dlux.views.twofa.get_system_config', return_value={
                 'identity': {'display_name': 'Configured Portal'}
             }):
            response = self.client.post(
                reverse('setup_totp'), {'current_password': 'twofapass123'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(captured['name'], self.user.email)
        self.assertEqual(captured['issuer_name'], 'Configured Portal')
        self.assertNotEqual(captured['issuer_name'], 'FineStor')
        self.assertEqual(payload['secret'], 'JBSWY3DPEHPK3PXP')

        from dlux.utils import decrypt_totp_secret, is_encrypted_totp_secret
        self.user.profile.refresh_from_db()
        self.assertTrue(is_encrypted_totp_secret(self.user.profile.totp_secret))
        self.assertNotEqual(self.user.profile.totp_secret, 'JBSWY3DPEHPK3PXP')
        self.assertEqual(decrypt_totp_secret(self.user.profile.totp_secret), 'JBSWY3DPEHPK3PXP')

    @expect_logs(('dlux', 'ERROR'))
    def test_setup_totp_database_save_error_returns_json(self):
        from django.db import DatabaseError

        class FakeTOTP:
            def __init__(self, secret):
                self.secret = secret

            def provisioning_uri(self, name, issuer_name):
                return 'otpauth://totp/test'

        fake_pyotp = SimpleNamespace(
            random_base32=lambda: 'JBSWY3DPEHPK3PXP',
            TOTP=FakeTOTP,
        )

        with patch('dlux.views.twofa.pyotp', fake_pyotp), \
             patch('dlux.views.twofa.qrcode'), \
             patch('dlux.views.twofa.set_profile_totp_state', side_effect=DatabaseError('too long')):
            response = self.client.post(
                reverse('setup_totp'), {'current_password': 'twofapass123'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 500)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'error')
        self.assertIn('Run database migrations', payload['message'])

    @expect_logs(('dlux', 'ERROR'))
    def test_setup_totp_non_database_save_error_returns_json(self):
        class FakeTOTP:
            def __init__(self, secret):
                self.secret = secret

            def provisioning_uri(self, name, issuer_name):
                return 'otpauth://totp/test'

        fake_pyotp = SimpleNamespace(
            random_base32=lambda: 'JBSWY3DPEHPK3PXP',
            TOTP=FakeTOTP,
        )

        with patch('dlux.views.twofa.pyotp', fake_pyotp), \
             patch('dlux.views.twofa.qrcode'), \
             patch('dlux.views.twofa.set_profile_totp_state', side_effect=RuntimeError('missing crypto backend')):
            response = self.client.post(
                reverse('setup_totp'), {'current_password': 'twofapass123'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 500)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'error')
        self.assertIn('Unable to prepare authenticator setup', payload['message'])

    @expect_logs(('dlux', 'ERROR'))
    def test_setup_totp_generation_error_returns_json(self):
        class FakeTOTP:
            def __init__(self, secret):
                self.secret = secret

            def provisioning_uri(self, name, issuer_name):
                raise RuntimeError('broken provisioning payload')

        fake_pyotp = SimpleNamespace(
            random_base32=lambda: 'JBSWY3DPEHPK3PXP',
            TOTP=FakeTOTP,
        )

        with patch('dlux.views.twofa.pyotp', fake_pyotp), \
             patch('dlux.views.twofa.qrcode', SimpleNamespace(make=lambda uri: None)):
            response = self.client.post(
                reverse('setup_totp'), {'current_password': 'twofapass123'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 500)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'error')
        self.assertIn('Unable to generate authenticator setup', payload['message'])

    def test_totp_verification_reads_encrypted_secret(self):
        captured = {}

        class FakeTOTP:
            def __init__(self, secret):
                captured['secret'] = secret

            interval = 30
            digits = 6

            def generate_otp(self, step):
                return '654321'

        self.user.profile.totp_secret = 'JBSWY3DPEHPK3PXP'
        self.user.profile.is_totp_2fa_enabled = True
        self.user.profile.save(update_fields=['totp_secret', 'is_totp_2fa_enabled'])
        self.user.profile.refresh_from_db()
        self._prime_pre_2fa_session()

        fake_pyotp = SimpleNamespace(TOTP=FakeTOTP)
        with patch('dlux.views.twofa.pyotp', fake_pyotp):
            response = self.client.post(
                reverse('verify_otp_login'),
                {'otp_code': '654321', 'method': 'totp'},
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(captured['secret'], 'JBSWY3DPEHPK3PXP')

    def test_two_factor_verify_is_ip_rate_limited(self):
        self._prime_pre_2fa_session()
        cache.set('dlux:2fa:verify:ip:127.0.0.1:login', 20, timeout=600)

        response = self.client.post(
            reverse('verify_otp_login'),
            {'otp_code': '000000'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 429)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'error')

    def test_two_factor_email_send_is_ip_rate_limited(self):
        cache.set('dlux:2fa:send:ip:127.0.0.1:login', 10, timeout=3600)
        self._prime_pre_2fa_session()

        with patch('dlux.views.twofa.queue_dlux_mail', return_value=1) as mocked_mail:
            response = self.client.post(
                reverse('resend_otp_login'),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 400)
        mocked_mail.assert_not_called()

    def test_send_otp_no_longer_prints_live_codes(self):
        with patch('dlux.views.twofa.queue_dlux_mail', return_value=1), \
             patch('builtins.print') as mocked_print:
            from dlux.views.twofa import send_otp

            self.assertTrue(send_otp(None, self.user, intent='login'))

        mocked_print.assert_not_called()

    def test_email_otp_is_stored_hashed_in_cache(self):
        captured = {}

        def fake_send_dlux_mail(subject, body, recipients, fail_silently=False, **kwargs):
            captured['body'] = body
            return 1

        with patch('dlux.views.twofa.queue_dlux_mail', side_effect=fake_send_dlux_mail), \
             patch('dlux.views.twofa._generate_email_otp_code', return_value='123456'):
            from dlux.views.twofa import send_otp

            self.assertTrue(send_otp(None, self.user, intent='login'))

        cached = cache.get(f'otp_{self.user.pk}_login')
        self.assertIsNone(cached.get('code'))
        self.assertTrue(cached.get('code_hash'))
        identify_hasher(cached['code_hash'])
        self.assertTrue(check_password('123456', cached['code_hash']))

    def test_email_code_settings_set_lifetime_attempts_and_resend_wait(self):
        from dlux.views import twofa

        settings_config = {
            'email_code_lifetime_minutes': 10,
            'email_code_max_attempts': 2,
            'email_code_resend_cooldown_seconds': 300,
        }
        captured = {}

        def fake_mail(subject, body, recipients, fail_silently=False, **kwargs):
            captured['body'] = body
            return 1

        with patch('dlux.views.twofa.get_system_config', return_value=settings_config), \
             patch('dlux.views.twofa.queue_dlux_mail', side_effect=fake_mail), \
             patch('dlux.views.twofa._generate_email_otp_code', return_value='123456'), \
             patch('dlux.views.twofa.cache.set', wraps=cache.set) as cache_set:
            self.assertTrue(twofa.send_otp(None, self.user, intent='login'))
            self.assertIn('Valid for 10 minutes', captured['body'])
            stored = [c for c in cache_set.call_args_list if c.args[0] == f'otp_{self.user.pk}_login']
            self.assertEqual(stored[0].kwargs['timeout'], 600)
            remaining = twofa._otp_cooldown_remaining(self.user, 'login', self.user.email)
            self.assertGreater(remaining, 290)
            self.assertFalse(twofa.send_otp(None, self.user, intent='login'))

            self.assertEqual(twofa.verify_otp_logic(self.user, '000000'), (False, '2fa_invalid_code'))
            self.assertIsNotNone(cache.get(f'otp_{self.user.pk}_login'))
            self.assertEqual(twofa.verify_otp_logic(self.user, '000001'), (False, '2fa_invalid_code'))
            self.assertIsNone(cache.get(f'otp_{self.user.pk}_login'))
            self.assertEqual(twofa.verify_otp_logic(self.user, '123456'), (False, '2fa_invalid_code'))

    def test_email_code_settings_are_clamped(self):
        from dlux.system.normalizers import normalize_auth_config

        cfg = normalize_auth_config({
            'email_code_lifetime_minutes': 0,
            'email_code_max_attempts': 99,
            'email_code_resend_cooldown_seconds': 'x',
        })
        self.assertEqual(cfg['email_code_lifetime_minutes'], 1)
        self.assertEqual(cfg['email_code_max_attempts'], 10)
        self.assertEqual(cfg['email_code_resend_cooldown_seconds'], 60)
        self.assertEqual(normalize_auth_config({})['email_code_lifetime_minutes'], 5)

    def test_enable_email_2fa_sends_to_confirmed_email_and_updates_after_verify(self):
        self._offer_email_2fa()
        self.user.profile.is_email_2fa_enabled = False
        self.user.profile.email_verified_at = None
        self.user.profile.save(update_fields=['is_email_2fa_enabled', 'email_verified_at'])
        captured = {}

        def fake_send_dlux_mail(subject, body, recipients, fail_silently=False, **kwargs):
            captured['recipients'] = recipients
            return 1

        with patch('dlux.views.twofa.queue_dlux_mail', side_effect=fake_send_dlux_mail), \
             patch('dlux.views.twofa._generate_email_otp_code', return_value='123456'):
            response = self.client.post(
                reverse('enable_2fa'),
                {'method': 'email', 'email': 'corrected@example.com', 'current_password': 'twofapass123'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured['recipients'], ['corrected@example.com'])
        cached = cache.get(f'otp_{self.user.pk}_enable_email')
        self.assertEqual(cached['email'], 'corrected@example.com')

        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'twofa@example.com')

        response = self.client.post(
            reverse('verify_otp_enable'),
            {'otp_code': '123456', 'method': 'email', 'intent': 'enable_email'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'success')
        self.user.refresh_from_db()
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.email, 'corrected@example.com')
        self.assertTrue(self.user.profile.is_email_2fa_enabled)
        self.assertIsNotNone(self.user.profile.email_verified_at)

    def test_enable_email_2fa_with_another_address_needs_the_current_password(self):
        self._offer_email_2fa()
        self.user.profile.is_email_2fa_enabled = False
        self.user.profile.save(update_fields=['is_email_2fa_enabled'])

        def ask(**data):
            cache.clear()
            with patch('dlux.views.twofa.queue_dlux_mail', return_value=True) as mail:
                response = self.client.post(
                    reverse('enable_2fa'), {'method': 'email', **data}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            return response, mail

        other = 'other@example.net'
        for data in ({'email': other}, {'email': other, 'current_password': 'wrong'}):
            response, mail = ask(**data)
            self.assertEqual(response.status_code, 400, data)
            mail.assert_not_called()
            self.assertIsNone(cache.get(f'otp_{self.user.pk}_enable_email'))
        # The account's own address, however it is typed, changes nothing and needs none.
        for data in ({}, {'email': 'TwoFA@Example.com'}):
            response, mail = ask(**data)
            self.assertEqual(response.status_code, 200, data)
            self.assertEqual(mail.call_args.args[2], ['twofa@example.com'])
        self.assertEqual(ask(email=other, current_password='twofapass123')[0].status_code, 200)

        self.user.set_unusable_password()
        self.user.save()
        self.client.force_login(self.user)
        response, mail = ask(email=other, current_password='')
        self.assertEqual(response.status_code, 403)
        mail.assert_not_called()
        self.assertEqual(ask(email='twofa@example.com')[0].status_code, 200)

    def test_enable_email_2fa_rejects_invalid_confirmed_email_before_send(self):
        self._offer_email_2fa()
        self.user.profile.is_email_2fa_enabled = False
        self.user.profile.save(update_fields=['is_email_2fa_enabled'])

        with patch('dlux.views.twofa.queue_dlux_mail', return_value=1) as mocked_mail:
            response = self.client.post(
                reverse('enable_2fa'),
                {'method': 'email', 'email': 'not-an-email'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 400)
        mocked_mail.assert_not_called()

    def test_enable_email_2fa_send_cooldown_is_per_confirmed_email(self):
        self._offer_email_2fa()
        self.user.profile.is_email_2fa_enabled = False
        self.user.profile.save(update_fields=['is_email_2fa_enabled'])

        with patch('dlux.views.twofa.queue_dlux_mail', return_value=1) as mocked_mail, \
             patch('dlux.views.twofa._generate_email_otp_code', return_value='123456'):
            first = self.client.post(
                reverse('enable_2fa'),
                {'method': 'email', 'email': 'wrong@example.com', 'current_password': 'twofapass123'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
            second = self.client.post(
                reverse('enable_2fa'),
                {'method': 'email', 'email': 'corrected@example.com', 'current_password': 'twofapass123'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(mocked_mail.call_count, 2)
        cached = cache.get(f'otp_{self.user.pk}_enable_email')
        self.assertEqual(cached['email'], 'corrected@example.com')

    def test_disable_2fa_requires_current_password(self):
        response = self.client.post(
            reverse('disable_2fa'),
            {'method': 'email'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 400)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'error')
        self.user.profile.refresh_from_db()
        self.assertTrue(self.user.profile.is_email_2fa_enabled)

    def test_disable_2fa_accepts_valid_current_password(self):
        response = self.client.post(
            reverse('disable_2fa'),
            {'method': 'email', 'current_password': 'twofapass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'success')
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.is_email_2fa_enabled)

    def test_generated_backup_codes_are_hashed_at_rest(self):
        response = self.client.post(
            reverse('generate_backup_codes'),
            {'current_password': 'twofapass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        plain_codes = payload['codes']

        self.user.profile.refresh_from_db()
        stored_codes = self.user.profile.backup_codes
        self.assertEqual(len(stored_codes), len(plain_codes))

        for raw_code, stored_code in zip(plain_codes, stored_codes):
            self.assertNotEqual(raw_code, stored_code)
            identify_hasher(stored_code)

    def test_generate_backup_codes_requires_current_password(self):
        response = self.client.post(
            reverse('generate_backup_codes'),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 400)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'error')

    def test_backup_code_verification_consumes_hashed_code(self):
        generate_response = self.client.post(
            reverse('generate_backup_codes'),
            {'current_password': 'twofapass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        plain_codes = json.loads(generate_response.content)['codes']
        self._prime_pre_2fa_session()

        response = self.client.post(
            reverse('verify_otp_login'),
            {'otp_code': plain_codes[0], 'method': 'backup_code'},
        )

        self.assertEqual(response.status_code, 302)
        self.user.profile.refresh_from_db()
        self.assertEqual(len(self.user.profile.backup_codes), len(plain_codes) - 1)

    def test_verify_otp_rejects_unsafe_next_redirects(self):
        from dlux.models import SystemSettings

        cache.set(
            f'otp_{self.user.pk}_login',
            {'code_hash': make_password('123456'), 'attempts': 0},
            timeout=300,
        )
        self._prime_pre_2fa_session()
        settings_obj = SystemSettings.load()
        settings_obj.home_url = reverse('user_profile')
        settings_obj.save()

        response = self.client.post(
            reverse('verify_otp_login'),
            {'otp_code': '123456', 'next': 'https://evil.example/phish'},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('user_profile'))

    def test_login_two_factor_auto_sends_email_when_email_is_only_primary_method(self):
        self.client.logout()

        with patch('dlux.views.twofa.queue_dlux_mail', return_value=1) as mocked_mail:
            response = self.client.post(reverse('login'), {
                'username': 'twofa',
                'password': 'twofapass123',
            })

        self.assertRedirects(response, reverse('verify_otp_login'), fetch_redirect_response=False)
        mocked_mail.assert_called_once()
        session = self.client.session
        self.assertEqual(session.get('pre_2fa_method'), 'email')
        self.assertTrue(session.get('pre_2fa_email_sent'))

    def test_login_two_factor_defaults_to_totp_without_auto_sending_email_when_multiple_methods_exist(self):
        self.client.logout()
        self.user.profile.totp_secret = 'JBSWY3DPEHPK3PXP'
        self.user.profile.is_totp_2fa_enabled = True
        self.user.profile.save(update_fields=['totp_secret', 'is_totp_2fa_enabled'])

        with patch('dlux.views.twofa.queue_dlux_mail', return_value=1) as mocked_mail:
            response = self.client.post(reverse('login'), {
                'username': 'twofa',
                'password': 'twofapass123',
            })

        self.assertRedirects(response, reverse('verify_otp_login'), fetch_redirect_response=False)
        mocked_mail.assert_not_called()
        self.assertEqual(self.client.session.get('pre_2fa_method'), 'totp')

    def test_login_verify_returns_ajax_redirect_payload_for_email_code(self):
        cache.set(
            f'otp_{self.user.pk}_login',
            {'code_hash': make_password('123456'), 'attempts': 0},
            timeout=300,
        )
        self._prime_pre_2fa_session()

        response = self.client.post(
            reverse('verify_otp_login'),
            {'otp_code': '123456', 'method': 'email'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'success')
        self.assertTrue(payload['redirect_url'])

    def test_real_login_handoff_allows_email_otp_verification_and_redirects(self):
        self.client.logout()

        with patch('dlux.views.twofa._generate_email_otp_code', return_value='123456'), \
             patch('dlux.views.twofa.queue_dlux_mail', return_value=1):
            login_response = self.client.post(reverse('login'), {
                'username': 'twofa',
                'password': 'twofapass123',
            })

        self.assertRedirects(login_response, reverse('verify_otp_login'), fetch_redirect_response=False)

        verify_response = self.client.post(
            reverse('verify_otp_login'),
            {'otp_code': '123456', 'method': 'email'},
        )

        self.assertEqual(verify_response.status_code, 302)
        self.assertEqual(verify_response.url, reverse('user_profile'))

    def test_login_email_resend_returns_the_configured_cooldown(self):
        self._prime_pre_2fa_session()
        with patch('dlux.views.twofa.queue_dlux_mail', return_value=1) as mocked_mail:
            response = self.client.post(
                reverse('resend_otp_login'),
                {'method': 'email'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'success')
        mocked_mail.assert_called_once()
        self.assertGreaterEqual(payload['cooldown_seconds'], 59)
        self.assertLessEqual(payload['cooldown_seconds'], 60)

        second = self.client.post(
            reverse('resend_otp_login'),
            {'method': 'email'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(second.status_code, 400)
        second_payload = json.loads(second.content)
        self.assertGreaterEqual(second_payload['cooldown_seconds'], 1)

    def test_trusted_device_bypasses_login_two_factor_on_next_login(self):
        trusted_device_model = apps.get_model('dlux', 'TrustedDevice')
        cache.set(
            f'otp_{self.user.pk}_login',
            {'code_hash': make_password('123456'), 'attempts': 0},
            timeout=300,
        )
        self._prime_pre_2fa_session()

        verify_response = self.client.post(
            reverse('verify_otp_login'),
            {'otp_code': '123456', 'method': 'email', 'trust_device': '1'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(verify_response.status_code, 200)
        self.assertEqual(trusted_device_model.objects.filter(user=self.user, revoked_at__isnull=True).count(), 1)

        trusted_cookie = verify_response.cookies.get('dlux_trusted_device')
        bypass_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        bypass_client.cookies['dlux_trusted_device'] = trusted_cookie.value

        with patch('dlux.views.twofa.queue_dlux_mail', return_value=1) as mocked_mail:
            response = bypass_client.post(reverse('login'), {
                'username': 'twofa',
                'password': 'twofapass123',
            })

        self.assertEqual(response.status_code, 302)
        self.assertNotEqual(response.url, reverse('verify_otp_login'))
        mocked_mail.assert_not_called()
        trusted_device = trusted_device_model.objects.get(user=self.user)
        self.assertTrue(trusted_device.session_key)

    def test_trusted_two_factor_login_evicts_other_sessions_when_enabled(self):
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), "prevent_multiple_active_sessions": True}
        settings_obj.is_configured = True
        settings_obj.save()
        other_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        other_client.login(username='twofa', password='twofapass123')
        other_session_key = other_client.session.session_key
        cache.set(
            f'otp_{self.user.pk}_login',
            {'code_hash': make_password('123456'), 'attempts': 0},
            timeout=300,
        )
        self._prime_pre_2fa_session()

        response = self.client.post(
            reverse('verify_otp_login'),
            {'otp_code': '123456', 'method': 'email', 'trust_device': '1'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Session.objects.filter(session_key=other_session_key).exists())


class ProfileSessionDeviceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username='devices',
            email='devices@example.com',
            password='devicespass123',
        )
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()

    def _mark_session_trusted(self, client, token_hash):
        trusted_device_model = apps.get_model('dlux', 'TrustedDevice')
        session = client.session
        trusted_device = trusted_device_model.objects.create(
            user=self.user,
            token_hash=token_hash,
            session_key=session.session_key,
            trusted_until=timezone.now() + timedelta(days=30),
        )
        session['dlux_device'] = {
            'user_agent': client.defaults.get('HTTP_USER_AGENT', ''),
            'ip_address': '127.0.0.1',
            'first_seen': timezone.now().isoformat(),
            'last_seen': timezone.now().isoformat(),
            'trusted_device_id': trusted_device.pk,
            'trusted_until': trusted_device.trusted_until.isoformat(),
        }
        session.save()
        return trusted_device

    def test_profile_lists_current_signed_in_session(self):
        client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        client.login(username='devices', password='devicespass123')

        response = client.get(profile_address('devices'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Signed-in Devices')
        self.assertContains(response, 'Current Session')
        self.assertContains(response, 'Chrome on Linux')

    def test_profile_falls_back_to_current_session_when_session_row_is_not_decodable(self):
        from django.utils import timezone
        from dlux.views.profile import _profile_sessions_for_user

        sessions = _profile_sessions_for_user(
            self.user,
            current_session_key='missing-session-row',
            current_session_data={
                'dlux_device': {
                    'user_agent': 'Mozilla/5.0 Chrome/122.0 Linux',
                    'ip_address': '127.0.0.1',
                    'first_seen': '2026-05-01T09:00:00+00:00',
                    'last_seen': '2026-05-01T09:01:00+00:00',
                },
            },
            current_expire_date=timezone.now(),
        )

        self.assertEqual(len(sessions), 1)
        self.assertTrue(sessions[0]['is_current'])
        self.assertEqual(sessions[0]['device_label'], 'Chrome on Linux')

    def test_profile_can_revoke_another_own_session(self):
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        second_client.login(username='devices', password='devicespass123')
        first_client.get(profile_address('devices'))
        second_client.get(profile_address('devices'))
        second_session_key = second_client.session.session_key

        response = first_client.post(
            reverse('revoke_profile_session', args=[second_session_key]),
            {'current_password': 'devicespass123'},
        )

        self.assertRedirects(response, profile_address('devices'))
        self.assertFalse(Session.objects.filter(session_key=second_session_key).exists())
        second_response = second_client.get(profile_address('devices'))
        self.assertEqual(second_response.status_code, 302)

    @override_settings(SESSION_ENGINE='django.contrib.sessions.backends.cache')
    def test_profile_lists_and_revokes_another_cache_backed_session(self):
        cache.clear()
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.post(reverse('login'), {'username': 'devices', 'password': 'devicespass123'})
        second_client.post(reverse('login'), {'username': 'devices', 'password': 'devicespass123'})
        first_client.get(profile_address('devices'))
        second_client.get(profile_address('devices'))
        second_session_key = second_client.session.session_key

        response = first_client.get(profile_address('devices'))

        self.assertEqual(len(response.context['active_sessions']), 2)
        self.assertContains(response, 'Firefox on Windows')

        response = first_client.post(
            reverse('revoke_profile_session', args=[second_session_key]),
            {'current_password': 'devicespass123'},
        )

        self.assertRedirects(response, profile_address('devices'))
        self.assertEqual(second_client.get(profile_address('devices')).status_code, 302)

    @override_settings(SESSION_ENGINE='django.contrib.sessions.backends.cache')
    def test_profile_closes_stale_presence_for_missing_cache_session(self):
        from django.conf import settings

        cache.clear()
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.post(reverse('login'), {'username': 'devices', 'password': 'devicespass123'})
        second_client.post(reverse('login'), {'username': 'devices', 'password': 'devicespass123'})
        first_client.get(profile_address('devices'))
        second_client.get(profile_address('devices'))
        second_session_key = second_client.session.session_key
        PresenceSession = apps.get_model('dlux', 'UserPresenceSession')
        presence = PresenceSession.objects.get(user=self.user, session_key=second_session_key)
        session_engine = import_module(settings.SESSION_ENGINE)
        session_engine.SessionStore(session_key=second_session_key).delete()

        response = first_client.get(profile_address('devices'))

        presence.refresh_from_db()
        self.assertIsNotNone(presence.ended_at)
        self.assertIsNone(presence.revoked_at)
        self.assertEqual(len(response.context['active_sessions']), 1)

    def test_profile_session_revoke_requires_current_password(self):
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        second_client.login(username='devices', password='devicespass123')
        first_client.get(profile_address('devices'))
        second_client.get(profile_address('devices'))
        second_session_key = second_client.session.session_key

        response = first_client.post(reverse('revoke_profile_session', args=[second_session_key]))

        self.assertRedirects(response, profile_address('devices'))
        self.assertTrue(Session.objects.filter(session_key=second_session_key).exists())

    def test_profile_session_revoke_reports_password_errors_to_ajax_modal(self):
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        second_client.login(username='devices', password='devicespass123')
        first_client.get(reverse('user_profile'))
        second_client.get(reverse('user_profile'))
        second_session_key = second_client.session.session_key

        response = first_client.post(
            reverse('revoke_profile_session', args=[second_session_key]),
            {'current_password': 'wrong-password'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(json.loads(response.content)['status'], 'error')
        self.assertTrue(Session.objects.filter(session_key=second_session_key).exists())

    def test_profile_session_revoke_returns_ajax_redirect_after_password_confirmation(self):
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        second_client.login(username='devices', password='devicespass123')
        first_client.get(profile_address('devices'))
        second_client.get(profile_address('devices'))
        second_session_key = second_client.session.session_key

        response = first_client.post(
            reverse('revoke_profile_session', args=[second_session_key]),
            {'current_password': 'devicespass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload['status'], 'success')
        self.assertEqual(payload['redirect_url'], profile_address('devices'))
        self.assertFalse(Session.objects.filter(session_key=second_session_key).exists())

    def test_profile_shows_trusted_device_state_in_signed_in_devices(self):
        trusted_device_model = apps.get_model('dlux', 'TrustedDevice')
        client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        client.login(username='devices', password='devicespass123')
        session = client.session
        trusted_device = trusted_device_model.objects.create(
            user=self.user,
            token_hash='test-trusted-device',
            session_key=session.session_key,
            trusted_until=timezone.now() + timedelta(days=30),
        )
        session['dlux_device'] = {
            'user_agent': 'Mozilla/5.0 Chrome/122.0 Linux',
            'ip_address': '127.0.0.1',
            'first_seen': timezone.now().isoformat(),
            'last_seen': timezone.now().isoformat(),
            'trusted_device_id': trusted_device.pk,
            'trusted_until': trusted_device.trusted_until.isoformat(),
        }
        session.save()

        response = client.get(profile_address('devices'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Trusted Device')
        self.assertContains(response, 'Trusted Until')

    def test_profile_revoke_session_revokes_linked_trusted_device(self):
        trusted_device_model = apps.get_model('dlux', 'TrustedDevice')
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        second_client.login(username='devices', password='devicespass123')
        first_client.get(profile_address('devices'))
        second_client.get(profile_address('devices'))
        self._mark_session_trusted(first_client, 'trusted-revoke-actor')
        second_session = second_client.session
        trusted_device = trusted_device_model.objects.create(
            user=self.user,
            token_hash='trusted-revoke-test',
            session_key=second_session.session_key,
            trusted_until=timezone.now() + timedelta(days=30),
        )
        second_session['dlux_device'] = {
            'user_agent': 'Mozilla/5.0 Firefox/123.0 Windows',
            'ip_address': '127.0.0.1',
            'first_seen': timezone.now().isoformat(),
            'last_seen': timezone.now().isoformat(),
            'trusted_device_id': trusted_device.pk,
            'trusted_until': trusted_device.trusted_until.isoformat(),
        }
        second_session.save()

        response = first_client.post(
            reverse('revoke_profile_session', args=[second_session.session_key]),
            {'current_password': 'devicespass123'},
        )

        self.assertRedirects(response, profile_address('devices'))
        trusted_device.refresh_from_db()
        self.assertIsNotNone(trusted_device.revoked_at)

    def test_profile_trust_current_device_creates_trusted_device(self):
        client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        client.login(username='devices', password='devicespass123')

        response = client.post(
            reverse('trust_current_device'),
            {'current_password': 'devicespass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('dlux_trusted_device', response.cookies)
        trusted_device_model = apps.get_model('dlux', 'TrustedDevice')
        trusted_device = trusted_device_model.objects.get(user=self.user, revoked_at__isnull=True)
        self.assertEqual(trusted_device.session_key, client.session.session_key)

    def test_profile_trust_current_device_evicts_other_sessions_when_enabled(self):
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), "prevent_multiple_active_sessions": True}
        settings_obj.save()
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        second_client.login(username='devices', password='devicespass123')
        second_session_key = second_client.session.session_key

        response = first_client.post(
            reverse('trust_current_device'),
            {'current_password': 'devicespass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Session.objects.filter(session_key=second_session_key).exists())

    def test_untrusted_session_cannot_revoke_trusted_session(self):
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        second_client.login(username='devices', password='devicespass123')
        trusted_device = self._mark_session_trusted(second_client, 'trusted-protected-target')
        target_session_key = second_client.session.session_key

        response = first_client.post(
            reverse('revoke_profile_session', args=[target_session_key]),
            {'current_password': 'devicespass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(Session.objects.filter(session_key=target_session_key).exists())
        trusted_device.refresh_from_db()
        self.assertIsNone(trusted_device.revoked_at)

    def test_trusted_session_can_revoke_trusted_session(self):
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        second_client.login(username='devices', password='devicespass123')
        self._mark_session_trusted(first_client, 'trusted-current-session')
        trusted_device = self._mark_session_trusted(second_client, 'trusted-target-session')
        target_session_key = second_client.session.session_key

        response = first_client.post(
            reverse('revoke_profile_session', args=[target_session_key]),
            {'current_password': 'devicespass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Session.objects.filter(session_key=target_session_key).exists())
        trusted_device.refresh_from_db()
        self.assertIsNotNone(trusted_device.revoked_at)

    def test_standard_login_evicts_other_sessions_when_single_session_enabled(self):
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), "prevent_multiple_active_sessions": True}
        settings_obj.save()
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        first_session_key = first_client.session.session_key
        trusted_device = self._mark_session_trusted(first_client, 'trusted-session-evicted-on-new-login')

        response = second_client.post(reverse('login'), {
            'username': 'devices',
            'password': 'devicespass123',
        })

        self.assertEqual(response.status_code, 302)
        # The newest login becomes the only active session; the older one is evicted...
        self.assertFalse(Session.objects.filter(session_key=first_session_key).exists())
        self.assertTrue(Session.objects.filter(session_key=second_client.session.session_key).exists())
        # ...but the evicted device keeps its trusted-device record (trust != session).
        trusted_device.refresh_from_db()
        self.assertIsNone(trusted_device.revoked_at)

    @override_settings(SESSION_ENGINE='django.contrib.sessions.backends.cache')
    def test_standard_login_evicts_cache_backed_sessions_when_single_session_enabled(self):
        from django.conf import settings

        cache.clear()
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), "prevent_multiple_active_sessions": True}
        settings_obj.is_configured = True
        settings_obj.save()
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')

        first_response = first_client.post(reverse('login'), {
            'username': 'devices',
            'password': 'devicespass123',
        })
        self.assertEqual(first_response.status_code, 302)
        first_session_key = first_client.cookies[settings.SESSION_COOKIE_NAME].value
        PresenceSession = apps.get_model('dlux', 'UserPresenceSession')
        self.assertTrue(PresenceSession.objects.filter(user=self.user, session_key=first_session_key).exists())

        second_response = second_client.post(reverse('login'), {
            'username': 'devices',
            'password': 'devicespass123',
        })
        self.assertEqual(second_response.status_code, 302)

        bounced = first_client.get(reverse('user_profile'))
        self.assertEqual(bounced.status_code, 302)
        self.assertIn(reverse('session_ended'), bounced.url)

    def test_standard_login_keeps_other_sessions_when_single_session_disabled(self):
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), "prevent_multiple_active_sessions": False}
        settings_obj.save()
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        first_session_key = first_client.session.session_key

        response = second_client.post(reverse('login'), {
            'username': 'devices',
            'password': 'devicespass123',
        })

        self.assertEqual(response.status_code, 302)
        self.assertTrue(Session.objects.filter(session_key=first_session_key).exists())

    @override_settings(SESSION_ENGINE='django.contrib.sessions.backends.cache')
    def test_standard_login_keeps_other_cache_sessions_when_single_session_disabled(self):
        from django.conf import settings

        cache.clear()
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), "prevent_multiple_active_sessions": False}
        settings_obj.is_configured = True
        settings_obj.save()
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')

        first_client.post(reverse('login'), {'username': 'devices', 'password': 'devicespass123'})
        first_session_key = first_client.cookies[settings.SESSION_COOKIE_NAME].value
        second_response = second_client.post(reverse('login'), {
            'username': 'devices',
            'password': 'devicespass123',
        })

        self.assertEqual(second_response.status_code, 302)
        session_engine = import_module(settings.SESSION_ENGINE)
        self.assertTrue(session_engine.SessionStore().exists(first_session_key))
        self.assertEqual(first_client.get(reverse('user_profile')).status_code, 200)

    def test_single_session_enforcement_no_op_without_current_session_key(self):
        from types import SimpleNamespace
        from dlux.auth.trust import enforce_single_active_session
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), "prevent_multiple_active_sessions": True}
        settings_obj.save()
        other = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        other.login(username='devices', password='devicespass123')
        other_key = other.session.session_key
        # A request with no resolvable current session key must evict nothing — otherwise
        # it would delete every session for the user, including the live one.
        fake_request = SimpleNamespace(session=None)
        self.assertEqual(enforce_single_active_session(fake_request, self.user), 0)
        self.assertTrue(Session.objects.filter(session_key=other_key).exists())

    def test_evicted_device_is_redirected_to_signed_out_interstitial(self):
        from django.core.cache import cache
        cache.clear()
        settings_obj = SystemSettings.load()
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), "prevent_multiple_active_sessions": True}
        settings_obj.is_configured = True
        settings_obj.save()
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        first_session_key = first_client.session.session_key

        second_client.post(reverse('login'), {'username': 'devices', 'password': 'devicespass123'})
        self.assertFalse(Session.objects.filter(session_key=first_session_key).exists())

        # The evicted device's next page load is intercepted and pointed at the interstitial.
        from dlux.auth.session_history import get_session_revoked_reason
        bounced = first_client.get(reverse('user_profile'))
        self.assertEqual(bounced.status_code, 302)
        self.assertIn(reverse('session_ended'), bounced.url)
        # Detection is one-shot — the flag is consumed so the interstitial can't recur.
        self.assertIsNone(get_session_revoked_reason(first_session_key))

        # The interstitial itself renders for the (now anonymous) browser.
        ended = self.client.get(reverse('session_ended'), {'reason': 'signed_in_elsewhere'})
        self.assertEqual(ended.status_code, 200)
        self.assertContains(ended, 'Signed out')

    def test_presence_history_uses_device_cookie_across_ip_changes(self):
        client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        client.login(username='devices', password='devicespass123')

        response = client.get(
            reverse('user_profile'),
            HTTP_X_FORWARDED_FOR='203.0.113.5, 127.0.0.1',
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('dlux_device_id', response.cookies)
        KnownDevice = apps.get_model('dlux', 'UserKnownDevice')
        PresenceSession = apps.get_model('dlux', 'UserPresenceSession')
        known_device = KnownDevice.objects.get(user=self.user)
        self.assertIn('203.0.113.5', known_device.ip_addresses)

        session = client.session
        metadata = session.get('dlux_device')
        metadata['last_seen'] = (timezone.now() - timedelta(minutes=2)).isoformat()
        session['dlux_device'] = metadata
        session.save()
        presence = PresenceSession.objects.get(user=self.user)
        presence.last_seen_at = timezone.now() - timedelta(minutes=2)
        presence.save(update_fields=['last_seen_at'])

        response = client.get(
            reverse('user_profile'),
            HTTP_X_FORWARDED_FOR='198.51.100.9, 127.0.0.1',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(KnownDevice.objects.filter(user=self.user).count(), 1)
        known_device.refresh_from_db()
        self.assertIn('198.51.100.9', known_device.ip_addresses)
        presence.refresh_from_db()
        self.assertGreater(presence.estimated_seconds, 0)

    def test_revoke_session_marks_presence_session_revoked(self):
        first_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Chrome/122.0 Linux')
        second_client = Client(HTTP_USER_AGENT='Mozilla/5.0 Firefox/123.0 Windows')
        first_client.login(username='devices', password='devicespass123')
        second_client.login(username='devices', password='devicespass123')
        first_client.get(profile_address('devices'))
        second_client.get(profile_address('devices'))
        second_session_key = second_client.session.session_key
        PresenceSession = apps.get_model('dlux', 'UserPresenceSession')
        presence = PresenceSession.objects.get(user=self.user, session_key_hash__isnull=False, device_label__contains='Firefox')

        response = first_client.post(
            reverse('revoke_profile_session', args=[second_session_key]),
            {'current_password': 'devicespass123'},
        )

        self.assertRedirects(response, profile_address('devices'))
        presence.refresh_from_db()
        self.assertIsNotNone(presence.ended_at)
        self.assertIsNotNone(presence.revoked_at)

    def test_user_report_modal_and_xlsx_require_report_permission(self):
        ActivityLog = apps.get_model('dlux', 'ActivityLog')
        ActivityLog.objects.create(
            created_by=self.user,
            action='VIEW',
            model_name='session',
            ip_address='203.0.113.10',
            user_agent='Mozilla/5.0 Chrome/122.0 Linux',
        )
        for index in range(10):
            ActivityLog.objects.create(
                created_by=self.user,
                action='UPDATE',
                model_name=f'report-model-{index}',
                ip_address='203.0.113.10',
                user_agent='Mozilla/5.0 Chrome/122.0 Linux',
            )
        other_user = User.objects.create_user(
            username='report-denied',
            email='report-denied@example.com',
            password='deniedpass123',
        )
        denied_client = Client()
        denied_client.login(username='report-denied', password='deniedpass123')

        denied = denied_client.get(reverse('user_report_modal', args=[self.user.pk]))
        self.assertEqual(denied.status_code, 403)

        admin = User.objects.create_superuser(
            username='report-admin',
            email='report-admin@example.com',
            password='reportpass123',
        )
        admin_client = Client()
        admin_client.login(username='report-admin', password='reportpass123')
        response = admin_client.get(
            reverse('user_report_modal', args=[self.user.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertIn('User Report', payload['html'])
        self.assertIn('data-dlux-user-report-activity', payload['html'])
        self.assertIn('data-dlux-user-report-activity-item', payload['html'])
        self.assertIn('data-dlux-user-report-activity-pagination', payload['html'])
        self.assertIn('dlux-user-report-badge', payload['html'])
        self.assertNotIn('bg-secondary-subtle text-secondary', payload['html'])
        self.assertNotIn('session_key_hash', payload['html'])

        xlsx = admin_client.get(reverse('user_report_xlsx', args=[self.user.pk]))
        self.assertEqual(xlsx.status_code, 200)
        self.assertEqual(
            xlsx['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        self.assertGreater(len(xlsx.content), 1000)

    def test_user_report_filters_operational_activity_and_exports_selected_window(self):
        from dlux.reports.users import build_user_report

        ActivityLog = apps.get_model('dlux', 'ActivityLog')
        project_log = ActivityLog.objects.create(
            created_by=self.user,
            action='CREATE',
            model_name='Project Entry',
        )
        old_project_log = ActivityLog.objects.create(
            created_by=self.user,
            action='CREATE',
            model_name='Project Entry',
        )
        ActivityLog.all_objects.filter(pk=old_project_log.pk).update(
            created_at=timezone.now() - timedelta(days=40)
        )
        ActivityLog.objects.create(
            created_by=self.user,
            action='LOGIN',
            model_name='auth',
        )
        ActivityLog.objects.create(
            created_by=self.user,
            action='UPDATE',
            model_name='System Settings',
        )

        admin = User.objects.create_superuser(
            username='report-filter-admin',
            email='report-filter-admin@example.com',
            password='reportpass123',
        )
        admin_client = Client()
        admin_client.login(username='report-filter-admin', password='reportpass123')

        response = admin_client.get(
            reverse('user_report_modal', args=[self.user.pk]),
            {'window': 'all'},
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertIn('Project Entry', payload['html'])
        self.assertNotIn('System Settings', payload['html'])
        self.assertNotIn('auth', payload['html'])
        self.assertIn('data-dlux-user-report-window="all"', payload['html'])
        self.assertIn('data-dlux-user-report-total-actions>2</strong>', payload['html'])

        week_report = build_user_report(self.user, actor=admin, window='week')
        all_report = build_user_report(self.user, actor=admin, window='all')
        self.assertEqual(week_report['summary']['activity_count'], 1)
        self.assertEqual(all_report['summary']['activity_count'], 2)
        self.assertEqual([item.pk for item in week_report['recent_activity']], [project_log.pk])
        self.assertEqual(
            {item.pk for item in all_report['recent_activity']},
            {project_log.pk, old_project_log.pk},
        )

        week_xlsx = admin_client.get(reverse('user_report_xlsx', args=[self.user.pk]), {'window': 'week'})
        all_xlsx = admin_client.get(reverse('user_report_xlsx', args=[self.user.pk]), {'window': 'all'})

        self.assertEqual(week_xlsx.status_code, 200)
        self.assertEqual(all_xlsx.status_code, 200)
        self.assertIn(b'PK', week_xlsx.content[:4])
        self.assertIn(b'PK', all_xlsx.content[:4])
        self.assertTrue(project_log.pk)

    def test_reports_overview_requires_permission_and_renders_staff_entry_data(self):
        ActivityLog = apps.get_model('dlux', 'ActivityLog')
        ActivityLog.objects.create(
            created_by=self.user,
            action='CREATE',
            model_name='Project Entry',
        )
        ActivityLog.objects.create(
            created_by=self.user,
            action='UPDATE',
            model_name='Known Device',
        )
        staff = User.objects.create_user(
            username='reports-staff',
            email='reports-staff@example.com',
            password='reportspass123',
            is_staff=True,
        )
        staff_client = Client()
        staff_client.login(username='reports-staff', password='reportspass123')

        denied = staff_client.get(reverse('reports_overview'))
        self.assertEqual(denied.status_code, 403)

        view_reports = Permission.objects.get(codename='view_reports')
        staff.user_permissions.add(view_reports)

        response = staff_client.get(reverse('reports_overview'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Reports')
        self.assertContains(response, 'Project Entry')
        self.assertContains(
            response,
            'class="form-control glass-input dlux-datepicker"',
            count=2,
        )
        self.assertContains(response, 'type="text" name="custom_start"')
        self.assertContains(response, 'type="text" name="custom_end"')
        self.assertContains(
            response,
            'autocomplete="off" data-report-custom-date',
            count=2,
        )
        self.assertNotContains(response, 'type="date" name="custom_')
        overview_model_labels = {item['label'] for item in response.context['overview']['models']}
        self.assertNotIn('Known Device', overview_model_labels)

        xlsx = staff_client.get(reverse('reports_overview_xlsx'), {'window': 'week'})
        self.assertEqual(xlsx.status_code, 200)
        self.assertEqual(
            xlsx['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )

    def test_reports_backup_requires_separate_permission(self):
        staff = User.objects.create_user(
            username='backup-staff',
            email='backup-staff@example.com',
            password='backuppass123',
            is_staff=True,
        )
        staff.user_permissions.add(Permission.objects.get(codename='view_reports'))
        staff_client = Client()
        staff_client.login(username='backup-staff', password='backuppass123')

        denied = staff_client.get(reverse('reports_backup_zip'))
        self.assertEqual(denied.status_code, 403)

        staff.user_permissions.add(Permission.objects.get(codename='download_backup'))
        allowed = staff_client.get(reverse('reports_backup_zip'))

        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed['Content-Type'], 'application/zip')
        content = b''.join(allowed.streaming_content)
        self.assertIn(b'PK', content[:4])

    def test_reports_count_non_ascii_model_labels(self):
        """Translated (non-ASCII) verbose names are stored as the activity log
        model_name. They normalize to an empty key, so the eligibility filter must
        not reject them outright — otherwise every operation in a non-Latin locale
        (e.g. Arabic) drops out and reports always show 0. Regression for that bug."""
        from dlux.reports import (
            is_report_eligible_activity_model_name,
            build_reports_overview,
        )
        from dlux.reports.users import build_user_report

        ActivityLog = apps.get_model('dlux', 'ActivityLog')
        arabic_label = 'عقد'  # "contract" — a host-model verbose name in Arabic

        # The label normalizes to '' yet must remain eligible (it is not a known
        # operational internal, so it falls through to the default-include path).
        self.assertTrue(is_report_eligible_activity_model_name(arabic_label))
        # Operational internals stay excluded regardless.
        self.assertFalse(is_report_eligible_activity_model_name('System Settings'))

        ActivityLog.objects.create(created_by=self.user, action='CREATE', model_name=arabic_label)
        ActivityLog.objects.create(created_by=self.user, action='UPDATE', model_name=arabic_label)
        ActivityLog.objects.create(created_by=self.user, action='UPDATE', model_name='System Settings')

        overview = build_reports_overview(self.user, window='all')
        self.assertEqual(overview['all_total'], 2)
        overview_labels = {item['label'] for item in overview['models']}
        self.assertIn(arabic_label, overview_labels)

        report = build_user_report(self.user, actor=self.user, window='all')
        self.assertEqual(report['summary']['activity_count'], 2)

    def test_reports_group_by_stable_model_key_regardless_of_locale(self):
        """The stable model_key drives grouping/eligibility. The same model logged
        under different UI languages collapses into one row, and operational internals
        stay excluded via their key even when the displayed label differs."""
        from dlux.reports import build_reports_overview

        ActivityLog = apps.get_model('dlux', 'ActivityLog')
        # Same logical host model, logged under two languages → identical stable key.
        ActivityLog.objects.create(
            created_by=self.user, action='CREATE',
            model_key='documents.contract', model_name='عقد',
        )
        ActivityLog.objects.create(
            created_by=self.user, action='UPDATE',
            model_key='documents.contract', model_name='Contract',
        )
        # A dlux-internal model stays excluded via its stable key.
        ActivityLog.objects.create(
            created_by=self.user, action='UPDATE',
            model_key='dlux.systemsettings', model_name='System Settings',
        )

        overview = build_reports_overview(self.user, window='all')
        self.assertEqual(overview['all_total'], 2)
        contract_rows = [m for m in overview['models'] if m['key'] == 'documents.contract']
        self.assertEqual(len(contract_rows), 1)
        self.assertEqual(contract_rows[0]['count'], 2)
        self.assertNotIn(
            'dlux.systemsettings',
            {m['key'] for m in overview['models']},
        )


class ProfileConfigAndOnboardingTests(TestCase):
    """profile_config normalization, the Initial User Setup modal, and the first-login flag."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        from dlux.models import SystemSettings
        s = SystemSettings.load()
        s.is_configured = True
        s.save()
        self.User = get_user_model()

    def test_normalize_profile_config(self):
        from dlux.utils.config import normalize_profile_config, default_profile_config
        d = default_profile_config()
        self.assertEqual(normalize_profile_config(d), normalize_profile_config(normalize_profile_config(d)))
        p = normalize_profile_config({'security_nudges': 'bogus', 'show_activity_feed': False,
                                      'onboarding_options': {'fonts': False}})
        self.assertEqual(p['security_nudges'], 'subtle')  # invalid falls back
        self.assertFalse(p['show_activity_feed'])
        self.assertFalse(p['onboarding_options']['fonts'])

    def test_onboarding_save_sets_prefs_and_flag(self):
        from dlux.models import Profile
        u = self.User.objects.create_user('onbsave', 'os@e.com', 'pw12345678')
        c = Client(); c.force_login(u)
        g = c.get(reverse('initial_user_setup'))
        self.assertEqual(g.status_code, 200)
        self.assertIn(b'dlux-initial-user-setup-form', g.content)
        r = c.post(reverse('initial_user_setup'), {'theme': 'dark', 'language': 'en'})
        self.assertTrue(r.json()['success'])
        prof = Profile.all_objects.get(user=u)
        self.assertTrue(prof.is_configured)
        self.assertEqual(prof.preferences.get('theme'), 'dark')
        # Onboarding is the user's own choice — no notification or activity-log entry.
        from dlux.models import DluxNotification, UserActivityLog
        self.assertEqual(DluxNotification.objects.count(), 0)
        self.assertEqual(UserActivityLog.objects.filter(created_by=u).count(), 0)

    def test_onboarding_skip_sets_flag_without_prefs(self):
        from dlux.models import Profile
        u = self.User.objects.create_user('onbskip', 'ok@e.com', 'pw12345678')
        c = Client(); c.force_login(u)
        r = c.post(reverse('initial_user_setup'), {'skip': '1'})
        self.assertTrue(r.json()['success'])
        prof = Profile.all_objects.get(user=u)
        self.assertTrue(prof.is_configured)
        self.assertFalse(prof.preferences)

    def test_form_density_and_modal_size_preferences_validate_and_persist(self):
        from dlux.models import Profile
        u = self.User.objects.create_user('fduser', 'fd@e.com', 'pw12345678')
        c = Client(); c.force_login(u)
        # Valid values persist.
        c.post(reverse('update_preferences'), {'form_density': 'dense'})
        c.post(reverse('update_preferences'), {'modal_size': 'wide'})
        prefs = Profile.all_objects.get(user=u).preferences
        self.assertEqual(prefs.get('form_density'), 'dense')
        self.assertEqual(prefs.get('modal_size'), 'wide')
        # Invalid values are rejected (and cleared).
        c.post(reverse('update_preferences'), {'form_density': 'bogus'})
        c.post(reverse('update_preferences'), {'modal_size': 'huge'})
        prefs = Profile.all_objects.get(user=u).preferences
        self.assertIsNone(prefs.get('form_density'))
        self.assertIsNone(prefs.get('modal_size'))

    def test_options_renders_form_density_and_modal_size_cards(self):
        u = self.User.objects.create_user('optcards', 'oc@e.com', 'pw12345678')
        c = Client(); c.force_login(u)
        html = c.get(reverse('options_view')).content
        self.assertIn(b'data-options-card="form-density"', html)
        self.assertIn(b'data-options-card="modal-size"', html)
        self.assertIn(b'data-form-density="dense"', html)
        self.assertIn(b'data-modal-size="wide"', html)

    def test_landing_page_options_are_discovered_and_permission_filtered(self):
        from dlux.discovery import build_user_home_url_options
        su = self.User.objects.create_superuser('suopt', 'so@e.com', 'pw12345678')
        reg = self.User.objects.create_user('regopt', 'ro@e.com', 'pw12345678')
        su_values = {o['value'] for o in build_user_home_url_options(su)}
        reg_values = {o['value'] for o in build_user_home_url_options(reg)}
        # Superuser sees at least as many pages as a permission-limited regular user.
        self.assertTrue(reg_values.issubset(su_values))
        self.assertGreater(len(su_values), len(reg_values))

    def test_landing_page_rejects_unauthorized_url(self):
        from dlux.models import SystemSettings, Profile
        from dlux.utils.config import normalize_profile_config
        from django.core.cache import cache
        s = SystemSettings.load()
        s.profile_config = normalize_profile_config({'allow_user_home_url': True}); s.save(); SystemSettings.clear_cache()
        u = self.User.objects.create_user('rejuser', 'rj@e.com', 'pw12345678')
        c = Client(); c.force_login(u)
        c.post(reverse('update_preferences'), {'user_home_url': '/evil/path/'})
        self.assertIsNone(Profile.all_objects.get(user=u).preferences.get('user_home_url'))

    def test_options_landing_page_save_is_gated(self):
        from dlux.models import SystemSettings, Profile
        from dlux.utils.config import normalize_profile_config
        from django.core.cache import cache
        s = SystemSettings.load()
        s.profile_config = normalize_profile_config({'allow_user_home_url': True}); s.save(); SystemSettings.clear_cache()
        u = self.User.objects.create_user('lpuser', 'lp@e.com', 'pw12345678')
        c = Client(); c.force_login(u)
        # Options renders the landing-page control when allowed.
        self.assertIn(b'data-user-home-url', c.get(reverse('options_view')).content)
        c.post(reverse('update_preferences'), {'user_home_url': '/sys/options/'})
        self.assertEqual(Profile.all_objects.get(user=u).preferences.get('user_home_url'), '/sys/options/')
        # When the admin disallows it, the API refuses (and clears) the value.
        s.profile_config = normalize_profile_config({'allow_user_home_url': False}); s.save(); SystemSettings.clear_cache()
        self.assertNotIn(b'data-user-home-url', c.get(reverse('options_view')).content)
        c.post(reverse('update_preferences'), {'user_home_url': '/elsewhere/'})
        self.assertIsNone(Profile.all_objects.get(user=u).preferences.get('user_home_url'))

    def test_superuser_excluded_from_initial_user_setup(self):
        reg = self.User.objects.create_user('reguser', 'rg@e.com', 'pw12345678')
        c = Client(); c.force_login(reg)
        self.assertTrue(c.get(reverse('user_profile')).context['DLUX_SHOW_INITIAL_USER_SETUP'])
        su = self.User.objects.create_superuser('suuser', 'su@e.com', 'pw12345678')
        c2 = Client(); c2.force_login(su)
        self.assertFalse(c2.get(reverse('user_profile')).context['DLUX_SHOW_INITIAL_USER_SETUP'])

    def test_onboarding_modal_ajax_returns_json_html(self):
        u = self.User.objects.create_user('ajaxu', 'aj@e.com', 'pw12345678')
        c = Client(); c.force_login(u)
        g = c.get(reverse('initial_user_setup'), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(g['Content-Type'], 'application/json')
        self.assertIn('dlux-initial-user-setup-form', g.json()['html'])

    def test_login_redirect_honors_user_home_url(self):
        from dlux.models import SystemSettings
        from dlux.utils.config import normalize_profile_config
        from django.core.cache import cache
        s = SystemSettings.load(); s.home_url = '/accounts/profile/'
        s.profile_config = normalize_profile_config({'allow_user_home_url': True}); s.save(); SystemSettings.clear_cache()
        u = self.User.objects.create_user('homeuser', 'hu@e.com', 'pw12345678')
        u.profile.is_configured = True
        u.profile.preferences = {'user_home_url': '/sys/options/'}
        u.profile.save()
        c = Client()
        resp = c.post(reverse('login'), {'username': 'homeuser', 'password': 'pw12345678'})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp['Location'], '/sys/options/')
        # When the admin disallows it, fall back to the system home.
        s.profile_config = normalize_profile_config({'allow_user_home_url': False}); s.save(); SystemSettings.clear_cache()
        c2 = Client()
        resp2 = c2.post(reverse('login'), {'username': 'homeuser', 'password': 'pw12345678'})
        self.assertEqual(resp2['Location'], '/accounts/profile/')

    def test_context_flag_shows_only_until_configured(self):
        u = self.User.objects.create_user('onbflag', 'of@e.com', 'pw12345678')
        c = Client(); c.force_login(u)
        page = c.get(reverse('user_profile'))
        self.assertTrue(page.context['DLUX_SHOW_INITIAL_USER_SETUP'])
        u.profile.is_configured = True
        u.profile.save()
        page2 = c.get(reverse('user_profile'))
        self.assertFalse(page2.context['DLUX_SHOW_INITIAL_USER_SETUP'])

    def test_onboarding_is_deferred_until_forced_password_change_is_cleared(self):
        u = self.User.objects.create_user('forceonb', 'fo@e.com', 'pw12345678')
        u.profile.preferences = {'force_password_change': True}
        u.profile.save(update_fields=['preferences'])
        c = Client(); c.force_login(u)

        page = c.get(reverse('user_profile'))
        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.context['force_password_change_required'])
        self.assertFalse(page.context['DLUX_SHOW_INITIAL_USER_SETUP'])

        welcome = c.get(reverse('initial_user_setup'), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(welcome.status_code, 403)
        payload = welcome.json()
        self.assertFalse(payload['success'])
        self.assertEqual(payload['redirect_url'], f"{reverse('user_profile')}?force_password_change=1")

        u.profile.preferences = {}
        u.profile.save(update_fields=['preferences'])
        page_after_clear = c.get(reverse('user_profile'))
        self.assertTrue(page_after_clear.context['DLUX_SHOW_INITIAL_USER_SETUP'])


@override_settings(MIDDLEWARE=[
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'dlux.middleware.DluxMiddleware',
])
class InitialUserSetupSkipUnderCsrfTests(TestCase):
    """"Skip for now" under CSRF, as a deployment runs it.

    The other onboarding tests use a client that skips CSRF, which is how a skip
    posted without its token passed here while every real one was refused and the
    modal came back on every page. The handler now sends the token it finds on the
    page as `X-CSRFToken` (see `test_modal_content_init.SkipSetupSendsItsTokenTests`).
    """

    def setUp(self):
        cache.clear()
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        self.user = get_user_model().objects.create_user('skipcsrf', 'sc@e.com', 'pw12345678')
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def _page_token(self):
        page = self.client.get(reverse('user_profile'))
        self.assertContains(page, 'data-dlux-auto-open')
        return re.search(r'<meta name="csrf-token" content="([^"]+)">', page.content.decode()).group(1)

    def _configured(self):
        return apps.get_model('dlux', 'Profile').all_objects.get(user=self.user).is_configured

    def test_a_skip_without_the_token_is_refused(self):
        self._page_token()
        response = self.client.post(reverse('initial_user_setup'), {'skip': '1'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self._configured())

    def test_the_skip_the_modal_sends_ends_onboarding(self):
        token = self._page_token()
        response = self.client.post(
            reverse('initial_user_setup'), {'skip': '1'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'success': True, 'refresh_parent': True})
        self.assertTrue(self._configured())
        self.assertNotContains(self.client.get(reverse('user_profile')), 'data-dlux-auto-open')


class ListPageTemplateTests(TestCase):
    """`dlux/list_page.html`: the ribbon-over-table arrangement, as a base."""

    def setUp(self):
        from dlux.models import SystemSettings

        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        self.user = User.objects.create_superuser('lister', 'lister@example.com', 'pw12345678')
        self.factory = RequestFactory()

    def _render(self, extra_context=None, template=None):
        from django.template.loader import render_to_string
        from django.utils.module_loading import import_string
        from dlux.ribbon import build_ribbon

        request = self.factory.get('/records/')
        request.user = self.user
        request.session = {}
        table = import_string('dlux.tables.UserTable')(User.objects.all(), request=request)
        context = {
            'page_title': 'Records',
            'ribbon': build_ribbon(None, request=request, title='Records'),
            'table': table,
        }
        context.update(extra_context or {})
        return render_to_string(template or 'dlux/list_page.html', context, request=request)

    def test_it_renders_the_ribbon_over_the_table_with_no_card_between(self):
        html = self._render()

        self.assertIn('dlux-list-page', html)
        self.assertIn('dlux-ribbon-header', html)
        self.assertIn('dlux-table-shell', html)
        self.assertLess(html.index('dlux-ribbon-header'), html.index('dlux-table-shell'))
        self.assertNotIn('dlux-table-card', html)

    def test_a_view_adds_its_own_assets_without_touching_the_template(self):
        html = self._render({
            'extra_styles': ('dlux/tables/css/main.css',),
            'extra_scripts': ('dlux/tables/js/main.js',),
        })

        self.assertIn('dlux/tables/css/main.css', html)
        self.assertIn('dlux/tables/js/main.js', html)

    def test_its_blocks_are_the_documented_insertion_points(self):
        source = (
            Path(__file__).resolve().parents[1]
            / 'templates' / 'dlux' / 'list_page.html'
        ).read_text(encoding='utf-8')

        for block in (
            'list_page_attrs', 'list_before_table', 'list_body',
            'list_after_table', 'list_modals',
        ):
            self.assertIn('{% block ' + block + ' %}', source)


class StackedModalManagerTests(TestCase):
    """`manager=True`: one route, three surfaces, all inside the same modal."""

    MANAGER_PATH = '/sys/modals/manager/dlux/Scope/new/'

    def setUp(self):
        from dlux.models import SystemSettings

        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        self.user = User.objects.create_superuser('stacked', 'stacked@example.com', 'pw12345678')
        self.factory = RequestFactory()
        self.scope = Scope.objects.create(name='Stacked Scope')

    def _surface(self, query='', method='get', data=None):
        path = f'{self.MANAGER_PATH}?{query}' if query else self.MANAGER_PATH
        request = getattr(self.factory, method)(path, data or {})
        request.user = self.user
        request.session = {}
        view = DynamicModalManagerViewFactory()
        return view(request)

    def _html(self, query=''):
        response = self._surface(query)
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content)['html']

    def test_list_surface_is_a_ribbon_and_a_table_with_an_in_modal_add(self):
        html = self._html()

        self.assertIn('dlux-ribbon-header', html)
        self.assertIn('dlux-data-table', html)
        self.assertIn('data-dlux-modal-nav', html)
        self.assertIn('action=add', html)
        self.assertNotIn('<form', html)

    def test_rows_of_an_auto_built_table_open_on_the_managers_own_surfaces(self):
        import html as html_module

        from django.contrib.auth.models import Permission
        from dlux.views import DynamicModalManagerView

        request = self.factory.get('/people/manage/')
        request.user, request.session = self.user, {}
        response = DynamicModalManagerView.as_view(model=Permission, manager=True)(request)
        rows = re.findall(r'data-dlux-actions="([^"]*)"', json.loads(response.content)['html'])
        self.assertTrue(rows)
        view, _divider, edit = json.loads(html_module.unescape(rows[0]))  # these tables are not deleted from here
        self.assertEqual([view['event'], edit['event']], ['dlux:dynamic_modal:open'] * 2)
        self.assertRegex(view['data']['url'], r'^/people/manage/\?id=\d+&action=view$')
        self.assertRegex(edit['data']['url'], r'^/people/manage/\?id=\d+$')

    def test_add_surface_is_a_form_with_a_back_action(self):
        html = self._html('action=add')

        self.assertIn('dlux-ribbon-header', html)
        self.assertIn('<form', html)
        self.assertIn('dynamic-back-btn', html)
        self.assertNotIn('dlux-data-table', html)

    def test_back_reads_as_the_frameworks_back_control(self):
        """`.dlux-back-link` + `bi-arrow-left` is the idiom base CSS mirrors in RTL."""
        html = self._html('action=add')

        back = re.search(r'<button[^>]*dynamic-back-btn[^>]*>.*?</button>', html, re.S)
        self.assertIsNotNone(back)
        self.assertIn('dlux-back-link', back.group(0))
        self.assertIn('bi bi-arrow-left', back.group(0))
        self.assertNotIn('bi-arrow-right', back.group(0))

    def test_detail_surface_carries_exactly_one_back_control(self):
        html = self._html(f'id={self.scope.pk}&action=view')

        self.assertIn('dlux-ribbon-header', html)
        self.assertNotIn('<form', html)
        self.assertEqual(html.count('dynamic-back-btn'), 1)
        self.assertIn(f'id={self.scope.pk}', html)

    def test_saving_returns_to_the_manager_instead_of_reloading_the_page(self):
        response = self._surface('action=add', method='post', data={'name': 'Saved In Modal'})

        payload = json.loads(response.content)
        self.assertTrue(payload['success'])
        self.assertFalse(payload['refresh_parent'])
        self.assertTrue(Scope.objects.filter(name='Saved In Modal').exists())


def DynamicModalManagerViewFactory():
    from dlux.views import DynamicModalManagerView

    return DynamicModalManagerView.as_view(
        model=Scope,
        manager=True,
        manager_icon='bi bi-diagram-3-fill',
    )
