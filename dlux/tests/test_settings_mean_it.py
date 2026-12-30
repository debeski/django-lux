"""Settings that did not do what they say: the email switch, the retention of the log, "Full" notices."""
import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from dlux import smtp_relay
from dlux.forms import SystemSettingsForm
from dlux.models import ActivityLog, DluxNotification, DluxNotificationState, Scope, SystemSettings
from dlux.notifications import deliver_notification_emails, notify, notify_model_event, serialize_notification_state
from dlux.system.constants import SETUP_STEP_EMAIL, SETUP_STEP_NOTIFICATIONS
from dlux.system.normalizers import normalize_email_config, normalize_notification_config
from dlux.utils import (
    email_features_unlocked, email_switch_on, email_switched_off, get_email_service_status, queue_dlux_mail,
    send_dlux_mail,
)
from dlux.utils.activity_log import prune_activity_log
from dlux.utils.settings import DLUX_BUILTIN_TASK_SCHEDULE

User = get_user_model()
PASSWORD = 'testpass123'
# A server that names its provider in the environment and never opened the Email step.
SENDS = override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', DEBUG=False,
    DEFAULT_FROM_EMAIL='site@example.org',
)


def store_email(**values):
    row = SystemSettings.load()
    row.email_config = normalize_email_config({**(row.email_config or {}), **values})
    row.save()
    return row


def stored():
    return SystemSettings.objects.get(pk=1).email_config


class SettingsCase(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.admin = User.objects.create_superuser('boss', 'boss@example.org', PASSWORD)
        SystemSettings.objects.filter(pk=SystemSettings.load().pk).update(is_configured=True)


@SENDS
class EmailSwitchTests(SettingsCase):
    def save_step(self, on, step=SETUP_STEP_EMAIL, user=None, **data):
        request = RequestFactory().post('/')
        request.user = user or self.admin
        request.session = {}
        form = SystemSettingsForm(
            data={'email_config_enabled_shown': '1', **({'email_config_enabled': 'on'} if on else {}), **data},
            instance=SystemSettings.objects.get(pk=1), request=request, step=step, user=request.user,
        )
        with patch('dlux.forms.settings_password.clean_settings_password'):
            valid = form.is_valid()
        if valid:
            form.save()
        return form

    def test_the_switch_shows_on_where_mail_goes_out(self):
        self.assertFalse(stored().get('enabled'))
        self.assertTrue(email_switch_on())
        self.assertTrue(SystemSettingsForm(instance=SystemSettings.load()).initial['email_config_enabled'])

    def test_off_stops_every_message(self):
        self.assertEqual(send_dlux_mail('a', 'b', ['x@example.org']), 1)
        form = self.save_step(False)
        self.assertEqual(form.errors, {})
        self.assertTrue(email_switched_off())
        self.assertFalse(email_switch_on())
        self.assertEqual(get_email_service_status()['reason'], 'switched_off')
        self.assertFalse(email_features_unlocked())
        self.assertFalse(queue_dlux_mail('a', 'b', ['x@example.org']))
        self.assertEqual(send_dlux_mail('a', 'b', ['x@example.org']), 0)
        self.assertEqual(len(mail.outbox), 1)

    def test_on_again_sends_again(self):
        store_email(switched_off=True)
        self.assertEqual(self.save_step(True).errors, {})
        self.assertFalse(stored()['switched_off'])
        self.assertEqual(send_dlux_mail('a', 'b', ['x@example.org']), 1)

    def test_saving_another_step_stops_nothing(self):
        self.assertEqual(self.save_step(False, step=SETUP_STEP_NOTIFICATIONS).errors, {})
        self.assertFalse(stored()['switched_off'])

    def test_a_post_that_never_showed_the_switch_stops_nothing(self):
        form = SystemSettingsForm(data={}, instance=SystemSettings.load(), step=SETUP_STEP_EMAIL, user=self.admin)
        form.is_valid()
        self.assertFalse(form.cleaned_data['email_config']['switched_off'])

    def test_off_keeps_the_connection_also_with_emailed_codes_on(self):
        row = store_email(enabled=True, transport='relay', secret_storage='encrypted_db', host='mail.example.org',
                          username='site', default_from_email='site@example.org')
        row.email_2fa = True
        row.save()
        self.assertEqual(self.save_step(False).errors, {})
        self.assertEqual((stored()['host'], stored()['username'], stored()['default_from_email']),
                         ('mail.example.org', 'site', 'site@example.org'))
        self.assertTrue(stored()['switched_off'])

    def test_off_keeps_the_switches_of_the_notifications(self):
        row = store_email(enabled=True)
        row.notification_config = normalize_notification_config({'email': {'enabled': True, 'default': True}})
        row.save()
        self.save_step(False)
        self.assertEqual(SystemSettings.objects.get(pk=1).notification_config['email'], {'enabled': True, 'default': True})

    def test_what_needs_mail_is_not_switched_on_while_email_is_off(self):
        from dlux.system.constants import SETUP_STEP_SECURITY

        store_email(switched_off=True)
        form = self.save_step(False, step=SETUP_STEP_SECURITY, email_2fa='on', forgot_password_enabled='on')
        self.assertEqual(form.errors, {})
        auth = SystemSettings.objects.get(pk=1).auth_config
        self.assertFalse(auth.get('email_2fa') or auth.get('forgot_password_enabled'))

    def test_nobody_switches_off_their_own_only_way_in(self):
        profile = self.admin.profile
        profile.is_email_2fa_enabled, profile.backup_codes = True, []
        profile.save()
        self.assertIn('email_config_enabled', self.save_step(False, user=User.objects.get(pk=self.admin.pk)).errors)
        self.assertFalse(stored().get('switched_off'))
        profile.backup_codes = ['x']
        profile.save()
        self.assertEqual(self.save_step(False, user=User.objects.get(pk=self.admin.pk)).errors, {})

    def test_the_notice_names_what_stops_and_who_is_left_out(self):
        row = SystemSettings.load()
        row.forgot_password_enabled = True
        row.save()
        for name, codes in (('ali', ['x']), ('mona', [])):
            profile = User.objects.create_user(name, f'{name}@example.org', PASSWORD).profile
            profile.is_email_2fa_enabled, profile.backup_codes = True, codes
            profile.save()
        form = SystemSettingsForm(instance=SystemSettings.load(), step=SETUP_STEP_EMAIL, user=self.admin)
        notice = form._off_notice()
        self.assertIn(escape(form_strings()['form_sys_forgot_password']), notice)
        self.assertIn('only by email: 2', notice)
        self.assertIn('unable to sign in: 1', notice)
        self.assertIn('d-none', notice)

    def test_the_relay_refuses(self):
        store_email(switched_off=True)
        with self.assertRaisesMessage(Exception, 'switched off'):
            smtp_relay.deliver('a@example.org', ['b@example.org'], b'x')

    def test_an_old_row_is_not_off(self):
        self.assertFalse(normalize_email_config({'enabled': False})['switched_off'])
        self.assertFalse(normalize_email_config({'enabled': True, 'switched_off': True})['switched_off'])


def form_strings():
    from dlux.translations import get_strings

    return get_strings('en')


@SENDS
class HeldMailTests(SettingsCase):
    def setUp(self):
        super().setUp()
        store_email(switched_off=True)

    def notices(self):
        return list(DluxNotification.objects.filter(source='email_held').values_list('metadata', flat=True))

    def test_administrators_hear_once_a_day_for_each_feature(self):
        for _ in range(3):
            queue_dlux_mail('secret subject', 'secret body', ['x@example.org'], feature='password_reset')
        queue_dlux_mail('a', 'b', ['x@example.org'], feature='registration')
        self.assertEqual({m['message_key'] for m in self.notices()}, {'email_held_password_reset', 'email_held_registration'})
        self.assertEqual(len(self.notices()), 2)
        self.assertEqual(set(DluxNotificationState.objects.values_list('user__username', flat=True)), {'boss'})
        self.assertNotIn('secret', json.dumps(list(DluxNotification.objects.values('title', 'message', 'metadata'))))
        self.assertNotIn('x@example.org', json.dumps(list(DluxNotification.objects.values('title', 'message', 'metadata'))))
        self.assertEqual(ActivityLog.objects.filter(action='EMAIL_HELD').count(), 2)

    def test_the_people_named_for_failures_hear_too(self):
        User.objects.create_user('ops', 'ops@example.org', PASSWORD)
        store_email(failure_notification_recipients=['ops@example.org'], switched_off=True)
        send_dlux_mail('a', 'b', ['x@example.org'])
        self.assertEqual(set(DluxNotificationState.objects.values_list('user__username', flat=True)), {'boss', 'ops'})

    def test_every_feature_has_its_text(self):
        from dlux.translations import get_strings
        from dlux.utils.mail import HELD_MAIL_FEATURES

        for language in ('en', 'ar'):
            strings = get_strings(language)
            for feature in HELD_MAIL_FEATURES:
                self.assertTrue(strings.get(f'email_held_{feature}'), (language, feature))

    def test_notification_mail_is_held(self):
        row = SystemSettings.load()
        row.notification_config = normalize_notification_config({'email': {'enabled': True, 'default': True}})
        row.save()
        reader = User.objects.create_user('mona', 'mona@example.org', PASSWORD)
        notify.info('hello', recipients=[reader], persist=True, email=True, any_scope=True, to=[])
        self.assertEqual([m['message_key'] for m in self.notices()], ['email_held_notifications'])
        state = DluxNotificationState.objects.get(user=reader)
        deliver_notification_emails([state.pk])
        state.refresh_from_db()
        self.assertEqual((state.email_status, state.emailed_at), ('held', None))
        self.assertEqual(mail.outbox, [])

    def sign_in(self, backup_codes):
        user = User.objects.create_user('ali', 'ali@example.org', PASSWORD)
        profile = user.profile
        profile.is_email_2fa_enabled, profile.backup_codes, profile.is_configured = True, backup_codes, True
        profile.save()
        self.client.post(reverse('login'), {'username': 'ali', 'password': PASSWORD})
        return self.client.get(reverse('verify_otp_login'))

    def test_the_code_page_says_that_no_code_comes(self):
        page = self.sign_in([])
        self.assertContains(page, 'Email is turned off on this site')
        self.assertContains(page, 'Ask an administrator')
        self.assertNotContains(page, 'sendEmailOtpBtn"')
        self.assertFalse(page.context['challenge_state']['email_sent'])
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual([m['message_key'] for m in self.notices()], ['email_held_signin_code'])

    def test_the_code_page_asks_for_a_backup_code(self):
        from dlux.views.twofa import _hash_backup_code_values

        page = self.sign_in(_hash_backup_code_values(['11111111']))
        self.assertContains(page, 'Use one of your backup codes')
        self.assertEqual(page.context['challenge_state']['current_method'], 'backup_code')
        self.client.post(reverse('verify_otp_login'), {'otp_code': '11111111', 'method': 'backup_code'})
        self.assertIn('_auth_user_id', self.client.session)


class LogRetentionTests(SettingsCase):
    def setUp(self):
        super().setUp()
        ActivityLog.all_objects.all().hard_delete()
        for category in ('user', 'system', 'audit'):
            for days in (1, 40, 400):
                row = ActivityLog.objects.create(action='UPDATE', category=category, model_name='x')
                ActivityLog.all_objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(days=days))

    def keep(self, **days):
        row = SystemSettings.load()
        config = row.log_config or {}
        for category in ('user', 'system', 'audit'):
            config.setdefault(category, {})['retention_days'] = days.get(category, 0)
        row.log_config = config
        row.save()
        ActivityLog.all_objects.filter(created_at__gte=timezone.now() - timedelta(minutes=5)).hard_delete()

    def left(self):
        rows = ActivityLog.all_objects.exclude(action='LOG_PRUNED')
        return {c: rows.filter(category=c).count() for c in ('user', 'system', 'audit')}

    def test_the_worker_does_it_every_day(self):
        entry = DLUX_BUILTIN_TASK_SCHEDULE['dlux-prune-activity-log']
        self.assertEqual((entry['task'], entry['schedule']), ('dlux.tasks.prune_activity_log', 86400.0))
        self.keep(user=30)
        from dlux.jobs import prune_activity_log as job

        job.func()
        self.assertEqual(self.left(), {'user': 1, 'system': 3, 'audit': 3})

    def test_nothing_goes_without_a_retention(self):
        self.keep()
        prune_activity_log()
        self.assertEqual(self.left(), {'user': 3, 'system': 3, 'audit': 3})
        self.assertFalse(ActivityLog.objects.filter(action='LOG_PRUNED').exists())

    def test_what_was_deleted_is_logged(self):
        self.keep(user=30, audit=365)
        with patch('dlux.utils.activity_log.LOG_PRUNE_BATCH', 1):
            prune_activity_log()
        self.assertEqual(self.left(), {'user': 1, 'system': 3, 'audit': 2})
        entry = ActivityLog.objects.get(action='LOG_PRUNED')
        self.assertEqual((entry.category, entry.details), ('audit', {'user': 2, 'audit': 1}))

    def test_the_command_still_only_looks_with_dry_run(self):
        self.keep(user=30)
        out = StringIO()
        call_command('dlux_prune_activity_log', '--dry-run', stdout=out)
        self.assertIn('would delete 2 row(s)', out.getvalue())
        self.assertEqual(self.left()['user'], 3)


class FullNoticeTests(SettingsCase):
    CHANGES = {'name': {'old': 'North', 'new': 'South'}, 'description': {'old': None, 'new': 'a' * 300}}

    def notice(self, mode, details=None):
        row = SystemSettings.load()
        row.notification_config = normalize_notification_config({'automatic': {'update': mode}})
        row.save()
        reader = User.objects.create_superuser('reader', 'reader@example.org', PASSWORD)
        scope = Scope.objects.create(name='South')
        DluxNotification.all_objects.all().delete()
        with patch('dlux.notifications._watcher_users', return_value=[reader], create=True):
            notification = DluxNotification.objects.create(
                message='x', source_model_key='dlux.scope', source_object_id=str(scope.pk),
                metadata={'details': details or self.CHANGES, **({'full': True} if mode == 'full' else {})})
        state = DluxNotificationState.objects.create(notification=notification, user=reader)
        request = RequestFactory().get('/')
        request.user, request.session = reader, {}
        return serialize_notification_state(state, request)

    def test_full_lists_every_change(self):
        changes = self.notice('full')['changes']
        self.assertEqual(len(changes), 2)
        self.assertEqual((changes[0]['old'], changes[0]['new']), ('North', 'South'))
        self.assertEqual(changes[1]['old'], '—')
        self.assertEqual(len(changes[1]['new']), 200)

    def test_summary_lists_none(self):
        self.assertEqual(self.notice('summary')['changes'], [])

    def test_a_hidden_field_is_not_listed(self):
        with patch('dlux.utils.authorization.declaring_models', return_value=[Scope]), \
                patch('dlux.utils.authorization.hidden_fields', return_value=frozenset({'name'})):
            changes = self.notice('full')['changes']
        self.assertEqual(len(changes), 1)
        self.assertNotIn('North', json.dumps(changes))

    def test_the_mode_is_noted_on_the_notice(self):
        scope = Scope.objects.create(name='South')
        for mode, full in (('full', True), ('summary', None)):
            row = SystemSettings.load()
            row.notification_config = normalize_notification_config({'automatic': {'update': mode}})
            row.save()
            with patch('dlux.notifications._notify') as sent:
                notify_model_event(scope, 'update', details=self.CHANGES)
            with self.subTest(mode=mode):
                self.assertIs(sent.call_args.kwargs['metadata'].get('full'), full)

    def test_the_old_position_name_is_the_same_corner(self):
        config = normalize_notification_config({'flash': {'position': 'titlebar_end'}})
        self.assertEqual(config['flash']['position'], 'top_end')
