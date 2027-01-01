"""Connected Google and Apple accounts: connect, disconnect, what is remembered, and confirming who is there."""

import re
import time
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse

from dlux.auth import identity_check, social
from dlux.forms.users import CustomUserPermissionsForm
from dlux.links import profile_address
from dlux.models import ActivityLog, RemovedSocialIdentity, SocialIdentity
from dlux.tests.test_social_signin import configure
from dlux.translations import get_strings

User = get_user_model()
PASSWORD = 'Correct-horse-1'
NEW = 'Another-horse-2'
AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}


def claims(subject='google-1', email='ada@example.com', **change):
    return {'sub': subject, 'email': email, 'email_verified': True, 'private_email': False,
            'first_name': '', 'last_name': '', **change}


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        configure()
        self.mail = []
        for target, value in (
            ('dlux.auth.social.relay_offers', lambda name: True),
            ('dlux.utils.email_flow_ready', lambda status=None: True),
            ('dlux.utils.queue_dlux_mail', lambda subject, body, to, **kwargs: self.mail.append((to, subject, body)) or True),
            ('dlux.views.twofa.queue_dlux_mail', lambda subject, body, to, **kwargs: self.mail.append((to, subject, body)) or True),
            ('dlux.views.twofa._generate_email_otp_code', lambda: '123456'),
        ):
            patcher = patch(target, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def user(self, name='ada', password=PASSWORD, **flags):
        user = User.objects.create_user(username=name, email=f'{name}@example.com', password=password, **flags)
        user.refresh_from_db()
        return user

    def link(self, user, subject='google-1', provider='google', email=None, **extra):
        return SocialIdentity.objects.create(
            user=user, provider=provider, subject=subject, email=user.email if email is None else email, **extra)

    def sign_in_as(self, user):
        client = Client()
        client.force_login(user)
        return client

    def come_back(self, client, **identity):
        """The provider's answer for the flow the client has just started, and the finish."""
        provider = client.session[social.FLOW_SESSION_KEY]['provider']
        state = client.session[social.FLOW_SESSION_KEY]['state']

        def answered(flow_id):
            cache.set(social.result_key(flow_id), {'status': 'ok', 'claims': claims(**identity)}, 60)
            return True

        with patch('dlux.auth.social.queue_exchange', side_effect=answered):
            url = reverse('social_callback', args=[provider])
            if provider == 'apple':
                client.get(client.post(url, {'state': state, 'code': 'c'}).url)
            else:
                client.get(url, {'state': state, 'code': 'c'})
        return client.post(reverse('social_finish', args=[provider]))

    def connect(self, client, provider='google', **data):
        return client.post(reverse('connect_account', args=[provider]), data, **AJAX)

    def resolve(self, provider='google', **identity):
        request = RequestFactory().post('/')
        request.session = {}
        return social.resolve(request, provider, claims(**identity))

    def actions(self):
        return list(ActivityLog.objects.filter(action__in=['ACCOUNT_CONNECT', 'ACCOUNT_DISCONNECT', 'EMAIL_CHANGE'])
                    .values_list('action', flat=True))


class ConnectTests(Base):
    def test_connect_asks_for_the_password_then_opens_the_provider_once(self):
        user = self.user(is_staff=True)
        client = self.sign_in_as(user)
        for data in ({}, {'current_password': 'wrong'}):
            response = self.connect(client, **data)
            self.assertNotIn('success', response.json())
            self.assertNotIn(social.FLOW_SESSION_KEY, client.session)
        answer = self.connect(client, current_password=PASSWORD).json()
        self.assertEqual(answer, {'success': True, 'stored': False, 'redirect_url': reverse('open_account_provider', args=['google'])})
        page = client.get(answer['redirect_url'])
        self.assertContains(page, 'https://accounts.google.com/')
        self.assertRedirects(client.get(answer['redirect_url']), profile_address('security'), fetch_redirect_response=False)
        self.assertRedirects(self.come_back(client, email='ada@gmail.test'), profile_address('security'), fetch_redirect_response=False)
        link = SocialIdentity.objects.get(user=user)
        self.assertEqual((link.provider, link.subject, link.email), ('google', 'google-1', 'ada@gmail.test'))
        self.assertEqual(self.actions(), ['ACCOUNT_CONNECT'])
        self.assertEqual([to for to, _subject, _body in self.mail], [['ada@example.com']])
        # Staff sign in with the account they connected themselves.
        self.assertEqual(self.resolve(email='ada@gmail.test').user, user)

    def test_a_fresh_code_is_asked_for_with_2fa_and_works_once(self):
        user = self.user()
        user.profile.is_email_2fa_enabled = True
        user.profile.save()
        client = self.sign_in_as(user)
        self.assertContains(client.get(reverse('connect_account', args=['google']), **AJAX), 'send-identity-code')
        self.assertIn('code', self.connect(client, current_password=PASSWORD).json()['html'])
        self.assertEqual(client.post(reverse('send_identity_code')).json()['status'], 'success')
        self.assertNotIn('success', self.connect(client, current_password='wrong', code='123456').json())
        # A wrong password does not spend the code.
        self.assertTrue(self.connect(client, current_password=PASSWORD, code='123456').json().get('success'))
        self.assertNotIn('success', self.connect(client, current_password=PASSWORD, code='123456').json())

    def test_wrong_codes_run_out(self):
        user = self.user()
        user.profile.is_email_2fa_enabled = True
        user.profile.backup_codes = ['ABCD1234']
        user.profile.save()
        client = self.sign_in_as(user)
        for _ in range(12):
            self.assertNotIn('success', self.connect(client, current_password=PASSWORD, code='000000').json())
        self.assertNotIn('success', self.connect(client, current_password=PASSWORD, code='ABCD1234').json())

    def test_somebody_elses_account_is_refused_and_nothing_changes(self):
        other = self.user('eve')
        self.link(other)
        client = self.sign_in_as(self.user())
        self.connect(client, current_password=PASSWORD)
        response = self.come_back(client)
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, f'href="{profile_address("security")}"', status_code=403)
        self.assertEqual(SocialIdentity.objects.get().user, other)

    def test_a_flow_ends_with_the_user_who_started_it(self):
        ada, eve = self.user(), self.user('eve')
        client = self.sign_in_as(ada)
        self.connect(client, current_password=PASSWORD)
        flow = dict(client.session[social.FLOW_SESSION_KEY])
        client.force_login(eve)
        session = client.session
        session[social.FLOW_SESSION_KEY] = flow
        session.save()
        self.assertEqual(client.get(reverse('social_callback', args=['google']), {'state': flow['state'], 'code': 'c'}).status_code, 400)
        self.assertFalse(SocialIdentity.objects.exists())

    def test_connecting_never_signs_anybody_in_and_needs_a_session(self):
        for name, args in (('connect_account', ['google']), ('open_account_provider', ['google']),
                           ('disconnect_account', [1]), ('confirm_identity', [])):
            response = Client().get(reverse(name, args=args))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn('login', response.url)

    def test_a_provider_that_is_off_or_already_connected_is_not_offered(self):
        user = self.user()
        self.link(user)
        client = self.sign_in_as(user)
        self.assertEqual(client.get(reverse('connect_account', args=['google'])).status_code, 404)
        self.assertEqual(client.get(reverse('connect_account', args=['apple'])).status_code, 200)
        configure(google=False, apple=False)
        self.assertEqual(client.get(reverse('connect_account', args=['apple'])).status_code, 404)
        # What is connected still shows and can be disconnected.
        page = client.get(profile_address('security'))
        self.assertContains(page, reverse('disconnect_account', args=[SocialIdentity.objects.get().pk]))
        self.assertNotContains(page, reverse('connect_account', args=['apple']))


class DisconnectTests(Base):
    def disconnect(self, client, link, **data):
        return client.post(reverse('disconnect_account', args=[link.pk]), data, **AJAX)

    def test_a_disconnected_account_stays_out_until_it_is_connected_again(self):
        user = self.user()
        link = self.link(user)
        client = self.sign_in_as(user)
        self.assertNotIn('success', self.disconnect(client, link, current_password='wrong').json())
        self.assertTrue(self.disconnect(client, link, current_password=PASSWORD).json()['success'])
        # Its verified email still matches the account, and that is not enough.
        outcome = self.resolve()
        self.assertEqual((outcome.kind, outcome.code), ('error', 'removed'))
        self.assertEqual(self.actions(), ['ACCOUNT_DISCONNECT'])
        self.assertEqual(len(self.mail), 1)
        self.connect(client, current_password=PASSWORD)
        self.come_back(client)
        self.assertFalse(RemovedSocialIdentity.objects.exists())
        self.assertEqual(self.resolve().user, user)

    def test_an_apple_private_address_makes_no_second_account(self):
        user = self.user(password=None)
        link = self.link(user, 'apple-1', 'apple', email='x@privaterelay.appleid.com', private_email=True)
        social.disconnect([link])
        with patch('dlux.auth.registration.public_registration_config', return_value={'enabled': True, 'activation_mode': 'auto_login_after_verify'}):
            outcome = self.resolve('apple', subject='apple-1', email='x@privaterelay.appleid.com', private_email=True)
        self.assertEqual(outcome.code, 'removed')
        self.assertEqual(User.objects.count(), 1)

    def test_the_only_way_in_needs_a_password_first_and_the_others_stay(self):
        user = self.user(password=None)
        google = self.link(user)
        client = self.sign_in_as(user)
        self.assertIn(reverse('confirm_identity'), self.disconnect(client, google).json()['html'])
        session = client.session
        session[identity_check.SESSION_KEY] = {'user': user.pk, 'at': time.time()}
        session.save()
        self.assertIn('new_password1', self.disconnect(client, google).json()['html'])
        with self.settings(AUTH_PASSWORD_VALIDATORS=[{'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'}]):
            self.assertNotIn('success', self.disconnect(client, google, new_password1='123', new_password2='123').json())
        self.assertNotIn('success', self.disconnect(client, google, new_password1=NEW, new_password2=PASSWORD).json())
        self.assertTrue(SocialIdentity.objects.exists())
        apple = self.link(user, 'apple-1', 'apple')
        configure(apple=False)  # connected, but its provider is off: no way in
        self.assertTrue(self.disconnect(client, google, new_password1=NEW, new_password2=NEW).json()['success'])
        user.refresh_from_db()
        self.assertTrue(user.check_password(NEW))
        self.assertEqual(list(social.connected_accounts(user)), [apple])
        self.assertEqual(client.get(reverse('user_profile')).status_code, 200, 'still signed in')

    def test_what_counts_as_another_way_in(self):
        self.assertTrue(social.has_another_way_in(self.user()))
        user = self.user('eve', password=None)
        link = self.link(user)
        self.assertFalse(social.has_another_way_in(user, without=link))
        self.link(user, 'apple-1', 'apple')
        self.assertTrue(social.has_another_way_in(user, without=link))

    def test_another_persons_link_is_not_found(self):
        link = self.link(self.user('eve'))
        self.assertEqual(self.disconnect(self.sign_in_as(self.user()), link, current_password=PASSWORD).status_code, 404)

    def test_a_new_password_ends_every_link_and_remembers_what_is_not_the_owners(self):
        user = self.user()
        self.link(user, 'own')
        self.link(user, 'stranger', email='eve@example.net')
        self.link(user, 'apple-1', 'apple', email='x@privaterelay.appleid.com', private_email=True)
        user.set_password(NEW)
        user.save()
        self.assertFalse(SocialIdentity.objects.exists())
        self.assertEqual(set(RemovedSocialIdentity.objects.values_list('subject', flat=True)), {'stranger', 'apple-1'})
        self.assertEqual(self.resolve(subject='own').user, user)


class ConfirmTests(Base):
    """An account without a password: an emailed code or its own provider account."""

    def setUp(self):
        super().setUp()
        self.ada = self.user(password=None)
        self.google = self.link(self.ada)
        self.client_ = self.sign_in_as(self.ada)

    def test_trusting_a_device_waits_for_the_confirmation(self):
        url = reverse('trust_current_device')
        refused = self.client_.post(url, **AJAX)
        confirm = f"{reverse('confirm_identity')}?next=%2Faccounts%2Fprofile%2F%3Fsection%3Ddevices"
        self.assertEqual((refused.status_code, refused.json()['confirm_url']), (400, confirm))
        self.assertContains(self.client_.get(profile_address('devices')), 'data-dlux-identity="needed"')
        self.client_.post(reverse('confirm_identity'), {'send': '1'})
        self.assertEqual(self.mail[-1][0], ['ada@example.com'])
        self.assertEqual(self.client_.post(reverse('confirm_identity'), {'code': '000000'}).status_code, 400)
        self.assertEqual(self.client_.post(url, **AJAX).status_code, 400)
        self.assertRedirects(self.client_.post(confirm, {'code': '123456'}), profile_address('devices'))
        self.assertEqual(self.client_.post(url, **AJAX).json()['status'], 'success')

    def test_the_confirmation_ends_and_is_the_users_own(self):
        request = RequestFactory().get('/')
        request.user, request.session = self.ada, {}
        identity_check.mark_confirmed(request)
        self.assertTrue(identity_check.recently_confirmed(request))
        with patch('dlux.auth.identity_check.time.time', return_value=time.time() + identity_check.CONFIRM_SECONDS + 1):
            self.assertFalse(identity_check.recently_confirmed(request))
        request.user = self.user('eve')
        self.assertFalse(identity_check.recently_confirmed(request))

    def test_the_providers_own_sign_in_confirms_and_another_does_not(self):
        start = reverse('confirm_with_provider', args=['google'])
        self.assertContains(self.client_.post(start), 'https://accounts.google.com/')
        self.assertEqual(self.come_back(self.client_, subject='somebody').status_code, 403)
        self.assertNotIn(identity_check.SESSION_KEY, self.client_.session)
        self.client_.post(start)
        self.assertRedirects(self.come_back(self.client_), profile_address('security'), fetch_redirect_response=False)
        self.assertIn(identity_check.SESSION_KEY, self.client_.session)
        self.assertEqual(self.client_.post(reverse('confirm_with_provider', args=['apple'])).status_code, 404)

    def test_the_provider_leads_back_to_the_page_that_asked(self):
        start, page = reverse('confirm_with_provider', args=['google']), '/accounts/apps/authorize/?client_id=x&state=1'
        self.assertContains(self.client_.get(reverse('confirm_identity'), {'next': page}), 'name="next" value="/accounts/apps/authorize/?client_id=x&amp;state=1"')
        for address, goes_to in ((page, page), ('https://evil.example/', profile_address('security'))):
            with self.subTest(address):
                self.client_.post(start, {'next': address})
                self.assertRedirects(self.come_back(self.client_), goes_to, fetch_redirect_response=False)

    def test_a_failed_confirmation_leads_back_to_the_page_that_asked(self):
        start, strings = reverse('confirm_with_provider', args=['google']), get_strings()
        devices, security = profile_address('devices'), profile_address('security')
        for address, goes_to, label in (
            (devices, devices, 'btn_back'), ('', security, 'back_to_profile'),
            ('https://evil.example/', security, 'back_to_profile'),
        ):
            link = f'id="submit" href="{goes_to}">{strings[label]}</a>'
            with self.subTest(address, refused='another account'):
                self.client_.post(start, {'next': address})
                self.assertContains(self.come_back(self.client_, subject='somebody'), link, status_code=403)
            with self.subTest(address, refused='cancelled'):
                self.client_.post(start, {'next': address})
                answer = self.client_.get(reverse('social_callback', args=['google']), {
                    'state': self.client_.session[social.FLOW_SESSION_KEY]['state'], 'error': 'access_denied'})
                self.assertContains(answer, link, status_code=400)
            with self.subTest(address, refused='too many'), patch('dlux.views.connections.social.start_allowed', return_value=False):
                self.assertContains(self.client_.post(start, {'next': address}), link, status_code=429)

    def test_it_never_opens_administration(self):
        admin = self.user('root', password=None, is_staff=True, is_superuser=True)
        link = self.link(self.user('eve'), 's2')
        client = self.sign_in_as(admin)
        session = client.session
        session[identity_check.SESSION_KEY] = {'user': admin.pk, 'at': time.time()}
        session.save()
        response = client.post(reverse('remove_user_account', args=[link.user_id, link.pk]), **AJAX)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(SocialIdentity.objects.filter(pk=link.pk).exists())

    def test_an_account_with_a_password_types_it(self):
        eve = self.user('eve')
        client = self.sign_in_as(eve)
        session = client.session
        session[identity_check.SESSION_KEY] = {'user': eve.pk, 'at': time.time()}
        session.save()
        self.assertEqual(client.post(reverse('trust_current_device'), **AJAX).status_code, 400)
        self.assertRedirects(client.get(reverse('confirm_identity')), profile_address('security'), fetch_redirect_response=False)


class StaffAndAdminTests(Base):
    def test_becoming_staff_ends_the_links_once(self):
        user = self.user()
        self.link(user, 'own')
        self.link(user, 'stranger', email='eve@example.net')
        user.is_staff = True
        user.save()
        self.assertFalse(SocialIdentity.objects.exists())
        self.assertEqual(self.resolve(subject='own').code, 'staff')
        self.assertEqual(self.actions(), ['ACCOUNT_DISCONNECT'])
        # One they connect as staff stays when their role grows.
        self.link(user, 'mine')
        user.is_superuser = True
        user.save()
        self.assertTrue(SocialIdentity.objects.filter(subject='mine').exists())

    def test_an_account_without_a_password_cannot_become_staff(self):
        admin = self.user('root', is_staff=True, is_superuser=True)
        user = self.user(password=None)
        form = CustomUserPermissionsForm({'is_staff': 'on'}, instance=user, user=admin)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.non_field_errors().as_data()[0].code, 'staff_needs_password')
        user.set_password(PASSWORD)
        user.save()
        self.assertTrue(CustomUserPermissionsForm({'is_staff': 'on'}, instance=user, user=admin).is_valid())

    def test_a_superuser_sees_and_removes_an_account_with_their_own_password(self):
        user = self.user()
        link = self.link(user, email='eve@example.net')
        url = reverse('remove_user_account', args=[user.pk, link.pk])
        staff = self.user('clerk', is_staff=True)
        self.assertEqual(self.sign_in_as(staff).post(url, {'current_password': PASSWORD}, **AJAX).status_code, 403)
        client = self.sign_in_as(self.user('root', is_staff=True, is_superuser=True))
        page = client.get(reverse('user_detail_modal', args=[user.pk]))
        self.assertContains(page, 'eve@example.net')
        self.assertContains(page, url)
        self.assertEqual(client.post(url, {'current_password': 'wrong'}, **AJAX).status_code, 400)
        self.assertEqual(client.get(url).status_code, 405)
        self.assertEqual(client.post(url, {'current_password': PASSWORD}, **AJAX).json()['status'], 'success')
        self.assertEqual(RemovedSocialIdentity.objects.get().subject, 'google-1')
        self.assertEqual(self.mail[-1][0], ['ada@example.com'])


class NoticeTests(Base):
    def test_a_new_email_is_told_to_both_addresses_apart(self):
        user = self.user()
        user.email = 'new@example.com'
        user.save()
        self.assertEqual([to for to, _subject, _body in self.mail], [['ada@example.com'], ['new@example.com']])
        self.assertEqual(self.actions(), ['EMAIL_CHANGE'])
        self.mail.clear()
        user.email = 'NEW@example.com'
        user.save()
        user.first_name = 'Ada'
        user.save(update_fields=['first_name'])
        self.assertEqual(self.mail, [])

    def test_a_notice_that_fails_never_stops_the_change(self):
        user = self.user()
        with patch('dlux.utils.queue_dlux_mail', side_effect=RuntimeError('down')), self.assertLogs('dlux', 'WARNING'):
            user.email = 'new@example.com'
            user.save()
        user.refresh_from_db()
        self.assertEqual(user.email, 'new@example.com')

    def test_every_text_has_both_languages(self):
        from dlux.translations import get_strings

        english, arabic = get_strings('en'), get_strings('ar')
        for key in ('connected', 'disconnected', 'email_changed', 'promoted'):
            for part in ('title', 'message'):
                name = f'account_notice_{key}_{part}'
                self.assertRegex(arabic[name], '[\u0600-\u06ff]')
                self.assertEqual(set(re.findall(r'{\w+}', english[name])), set(re.findall(r'{\w+}', arabic[name])), name)
