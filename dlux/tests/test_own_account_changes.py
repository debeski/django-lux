"""Changing your own email or password, the generic editor, and what a new password ends."""
import time
from io import StringIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from dlux.auth import social
from dlux.forms import CustomPasswordChangeForm, CustomUserChangeForm, UserProfileEditForm
from dlux.models import ActivityLog, SocialIdentity, SystemSettings
from dlux.views import DynamicModalManagerView

User = get_user_model()
AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
OLD, NEW = 'Old-pass-123!', 'New-pass-456!'
OTHER_EMAIL = 'other@example.net'
# The second one is outdated, so a correct password stored with it is re-hashed.
TWO_HASHERS = override_settings(PASSWORD_HASHERS=[
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
])


class AccountCase(TestCase):
    def setUp(self):
        settings = SystemSettings.load()
        settings.is_configured = True
        settings.save()

    def user(self, name='ada', *permissions, **flags):
        user = User.objects.create_user(name, f'{name}@example.com', OLD, **flags)
        for codename in permissions:
            user.user_permissions.add(Permission.objects.get(codename=codename))
        return user

    def edit(self, route, user, email, **extra):
        data = {'username': user.username, 'first_name': 'A', 'last_name': 'B', 'email': email, 'is_active': 'on'}
        return self.client.post(reverse(route, args=[user.pk]), {**data, **extra}, **AJAX)

    def email_of(self, user):
        return User.objects.get(pk=user.pk).email


class OwnEmailTests(AccountCase):
    def test_your_own_email_changes_only_with_the_current_password(self):
        for route, flags in (
            ('modal_profile_edit', {}),
            ('modal_profile_edit', {'is_staff': True, 'is_superuser': True}),
            ('modal_user_edit', {'is_staff': True}),
            ('modal_user_edit', {'is_staff': True, 'is_superuser': True}),
        ):
            with self.subTest(route=route, flags=flags):
                User.objects.all().delete()
                user = self.user(**flags)
                self.client.force_login(user)

                missing = self.edit(route, user, OTHER_EMAIL)
                self.assertFalse(missing.json()['success'])
                self.assertIn('Please enter your current password.', missing.json()['html'])
                wrong = self.edit(route, user, OTHER_EMAIL, current_password='nope')
                self.assertFalse(wrong.json()['success'])
                self.assertIn('Current password is incorrect.', wrong.json()['html'])
                self.assertNotIn('nope', wrong.json()['html'])
                self.assertEqual(self.email_of(user), 'ada@example.com')

                self.assertTrue(self.edit(route, user, OTHER_EMAIL, current_password=OLD).json()['success'])
                self.assertEqual(self.email_of(user), OTHER_EMAIL)

    def test_removing_the_email_needs_the_password_too(self):
        user = self.user()
        self.client.force_login(user)
        self.assertFalse(self.edit('modal_profile_edit', user, '').json()['success'])
        self.assertEqual(self.email_of(user), 'ada@example.com')

    def test_other_details_change_without_it(self):
        user = self.user()
        self.client.force_login(user)
        response = self.edit('modal_profile_edit', user, 'ada@example.com', first_name='Augusta', phone='123')
        self.assertTrue(response.json()['success'])
        self.assertEqual(User.objects.get(pk=user.pk).first_name, 'Augusta')

    def test_a_wrong_password_is_audited(self):
        user = self.user()
        self.client.force_login(user)
        self.edit('modal_profile_edit', user, OTHER_EMAIL, current_password='nope')
        self.assertTrue(ActivityLog.objects.filter(action='PERMISSION_DENIED', created_by=user).exists())

    @TWO_HASHERS
    def test_the_check_never_rehashes_the_password_or_signs_the_session_out(self):
        user = self.user()
        User.objects.filter(pk=user.pk).update(password=make_password(OLD, hasher='pbkdf2_sha1'))
        user.refresh_from_db()
        self.client.force_login(user)
        self.assertTrue(self.edit('modal_profile_edit', user, OTHER_EMAIL, current_password=OLD).json()['success'])
        self.assertEqual(User.objects.get(pk=user.pk).password, user.password)
        self.assertEqual(self.client.get(reverse('user_profile')).status_code, 200)

    def test_an_account_without_a_password_cannot_change_its_email(self):
        user = self.user()
        user.set_unusable_password()
        user.save()
        self.client.force_login(user)
        response = self.edit('modal_profile_edit', user, OTHER_EMAIL, current_password=OLD)
        self.assertTrue(response.json()['success'])
        self.assertEqual(self.email_of(user), 'ada@example.com')
        form = UserProfileEditForm(instance=user, user=user)
        self.assertNotIn('current_password', form.fields)
        self.assertIn('administrator', form.fields['email'].help_text)

    def test_an_administrator_changes_other_peoples_email_without_it(self):
        admin = self.user('boss', 'change_user', is_staff=True)
        user = self.user()
        self.client.force_login(admin)
        self.assertNotIn('current_password', CustomUserChangeForm(instance=user, user=admin).fields)
        self.assertTrue(self.edit('modal_user_edit', user, OTHER_EMAIL).json()['success'])
        self.assertEqual(self.email_of(user), OTHER_EMAIL)


class OwnPasswordResetTests(AccountCase):
    def reset(self, user):
        return self.client.post(reverse('reset_password', args=[user.pk]), {
            'reset_password-username': user.username,
            'reset_password-new_password1': NEW,
            'reset_password-new_password2': NEW,
        }, **AJAX)

    def test_the_user_manager_does_not_reset_your_own_password(self):
        for flags in ({'is_staff': True}, {'is_staff': True, 'is_superuser': True}):
            with self.subTest(flags=flags):
                User.objects.all().delete()
                user = self.user('ada', 'change_user', **flags)
                self.client.force_login(user)
                self.assertEqual(self.reset(user).status_code, 403)
                self.assertTrue(User.objects.get(pk=user.pk).check_password(OLD))

    def test_it_still_resets_other_peoples(self):
        admin = self.user('boss', 'change_user', is_staff=True)
        user = self.user()
        self.client.force_login(admin)
        self.assertEqual(self.reset(user).status_code, 200)
        self.assertTrue(User.objects.get(pk=user.pk).check_password(NEW))

    def test_the_menu_offers_it_only_for_others(self):
        admin, user = self.user('boss', is_staff=True, is_superuser=True), self.user()
        self.client.force_login(admin)
        page = self.client.get(reverse('manage_users')).content.decode()
        self.assertNotIn(reverse('reset_password', args=[admin.pk]), page)
        self.assertIn(reverse('reset_password', args=[user.pk]), page)


class GenericEditorTests(AccountCase):
    """The editor that builds a form from any model must not build one from an account."""

    def everything(self, user):
        return {
            'username': user.username, 'password': user.password, 'email': OTHER_EMAIL,
            'is_superuser': 'on', 'is_staff': 'on', 'is_active': 'on', 'date_joined': '2026-01-01 00:00:00',
        }

    def test_it_never_opens_or_saves_an_account(self):
        for flags, permissions in (
            ({}, ()),
            ({'is_staff': True}, ()),
            ({'is_staff': True}, ('change_user', 'add_user', 'view_user')),
            ({'is_staff': True, 'is_superuser': True}, ()),
        ):
            with self.subTest(flags=flags, permissions=permissions):
                User.objects.all().delete()
                actor = self.user('boss', *permissions, **flags)
                other = self.user()
                self.client.force_login(actor)
                for model, pk in (
                    ('User', actor.pk), ('User', other.pk), ('User', 'new'),
                    ('Profile', actor.profile.pk), ('Profile', other.profile.pk), ('Profile', 'new'),
                ):
                    url = reverse('modal_manager', args=['auth' if model == 'User' else 'dlux', model, pk])
                    self.assertEqual(self.client.get(url, **AJAX).status_code, 403)
                    self.assertEqual(self.client.get(f'{url}?action=view', **AJAX).status_code, 403)
                    self.assertEqual(self.client.post(url, self.everything(actor), **AJAX).status_code, 403)
                for account in (actor, other):
                    saved = User.objects.get(pk=account.pk)
                    self.assertEqual(saved.is_superuser, account.is_superuser)
                    self.assertEqual(saved.is_staff, account.is_staff)
                    self.assertNotEqual(saved.email, OTHER_EMAIL)
                self.assertEqual(User.objects.count(), 2)

    def test_a_view_that_names_its_form_or_template_still_opens_an_account(self):
        view = DynamicModalManagerView()
        self.assertTrue(view._is_undeclared_account_surface(User, show_form=True))
        view.form_class = CustomUserChangeForm
        self.assertFalse(view._is_undeclared_account_surface(User, show_form=True))
        self.assertTrue(view._is_undeclared_account_surface(User, show_form=False))
        view.template_name = 'project/user.html'
        self.assertFalse(view._is_undeclared_account_surface(User, show_form=False))


class OwnPasswordGuessTests(AccountCase):
    """The change password form answers nothing about the current password before it was typed right."""

    def post(self, old, new):
        return self.client.post(reverse('user_profile'), {'old_password': old, 'new_password1': new, 'new_password2': new})

    def errors(self, old, new):
        return self.post(old, new).context['password_form'].errors.as_data()

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.person = self.user()
        self.client.force_login(self.person)

    def test_the_new_fields_do_not_confirm_a_guess(self):
        for old in ('', 'not-it-123'):
            with self.subTest(old=old):
                self.assertEqual(list(self.errors(old, OLD)), ['old_password'])
        self.assertEqual([e.code for e in self.errors(OLD, OLD)['new_password2']], ['password_unchanged'])

    def test_wrong_passwords_are_counted_and_logged(self):
        for _ in range(5):
            self.assertEqual([e.code for e in self.errors('not-it-123', NEW)['old_password']], ['password_incorrect'])
        # The log keeps one of several equal entries within two seconds.
        self.assertTrue(ActivityLog.objects.filter(action='PERMISSION_DENIED', created_by=self.person).exists())
        self.assertEqual([e.code for e in self.errors(OLD, NEW)['old_password']], ['too_many_tries'])
        self.assertTrue(User.objects.get(pk=self.person.pk).check_password(OLD))
        cache.clear()
        self.assertEqual(self.post(OLD, NEW).status_code, 302)

    def test_the_right_password_starts_the_count_again(self):
        for _ in range(3):
            for _ in range(4):
                self.errors('not-it-123', NEW)
            self.assertEqual(list(self.errors(OLD, OLD)), ['new_password2'])

    def test_signing_in_with_the_password_starts_the_count_again(self):
        for _ in range(6):
            self.errors('not-it-123', NEW)
        self.client.logout()
        self.client.force_login(self.person)
        self.assertEqual(list(self.errors(OLD, NEW)), ['old_password'])
        self.client.logout()
        self.client.post(reverse('login'), {'username': self.person.username, 'password': OLD})
        self.assertEqual(self.post(OLD, NEW).status_code, 302)

    def test_the_tries_last_as_long_in_every_cache(self):
        from django.core.cache.backends.filebased import FileBasedCache
        from dlux.auth import identity_check

        with TemporaryDirectory() as folder, patch.object(
                identity_check, 'caches', {'default': FileBasedCache(folder, {})}):
            for _ in range(6):
                allowed = identity_check.may_try_password(self.person)
            self.assertFalse(allowed)
            with patch('time.time', return_value=time.time() + 800):
                self.assertFalse(identity_check.may_try_password(self.person))

    def test_one_person_does_not_use_up_the_tries_of_another(self):
        for _ in range(6):
            self.errors('not-it-123', NEW)
        self.client.force_login(self.user('other_person'))
        self.assertEqual(self.post(OLD, NEW).status_code, 302)


class ProviderLinkTests(AccountCase):
    def link(self, user, subject='s1', **extra):
        return SocialIdentity.objects.create(
            user=user, provider='google', subject=subject, email='someone@example.net', **extra)

    def links(self, user):
        return SocialIdentity.objects.filter(user=user).count()

    def change_own_password(self, user, **extra):
        self.client.force_login(user)
        return self.client.post(reverse('user_profile'), {
            'old_password': OLD, 'new_password1': NEW, 'new_password2': NEW, **extra,
        }, follow=True)

    def test_changing_your_password_disconnects_only_when_you_ask(self):
        user = self.user()
        self.link(user)
        response = self.change_own_password(user)
        self.assertTrue(User.objects.get(pk=user.pk).check_password(NEW))
        self.assertEqual(self.links(user), 1)
        self.assertNotContains(response, 'were disconnected.')

        User.objects.filter(pk=user.pk).update(password=make_password(OLD))
        user.refresh_from_db()
        response = self.change_own_password(user, disconnect_providers='on')
        self.assertEqual(self.links(user), 0)
        self.assertContains(response, 'Google and Apple accounts connected to yours were disconnected.')

    def test_the_choice_lists_the_accounts_and_is_ticked_for_a_strangers(self):
        user = self.user()
        self.assertNotIn('disconnect_providers', CustomPasswordChangeForm(user).fields)
        SocialIdentity.objects.create(user=user, provider='google', subject='mine', email='Ada@Example.com')
        self.assertFalse(CustomPasswordChangeForm(user).fields['disconnect_providers'].initial)

        self.link(user, 'stranger')
        self.assertTrue(CustomPasswordChangeForm(user).fields['disconnect_providers'].initial)
        self.client.force_login(user)
        page = self.client.get(reverse('user_profile'))
        self.assertContains(page, 'Disconnect Google and Apple')
        self.assertContains(page, 'Ada@Example.com')
        self.assertContains(page, 'someone@example.net')
        # Once in the password dialog, once in the list of connected accounts.
        self.assertContains(page, 'Not the email of this account', count=2)
        self.assertRegex(page.content.decode(), r'name=.disconnect_providers.[^>]*checked')

    def test_an_address_is_shown_as_text(self):
        user = self.user()
        SocialIdentity.objects.create(
            user=user, provider='google', subject='x', email='{{ form.user.password }}<b>@example.net')
        self.client.force_login(user)
        self.assertContains(
            self.client.get(reverse('user_profile')), '{{ form.user.password }}&lt;b&gt;@example.net')

    def test_an_apple_relay_account_is_offered_like_any_other(self):
        user = self.user()
        self.link(user, private_email=True)
        self.assertTrue(CustomPasswordChangeForm(user).fields['disconnect_providers'].initial)

    def test_an_administrators_reset_and_the_command_remove_them(self):
        admin = self.user('boss', 'change_user', is_staff=True)
        user = self.user()
        self.link(user)
        self.client.force_login(admin)
        OwnPasswordResetTests.reset(self, user)
        self.assertEqual(self.links(user), 0)

        self.link(user)
        with patch('getpass.getpass', return_value='Third-pass-789!'):
            call_command('changepassword', 'ada', stdout=StringIO())
        self.assertEqual(self.links(user), 0)

    def test_the_emailed_reset_removes_them(self):
        from django.contrib.auth.forms import SetPasswordForm

        user = self.user()
        self.link(user)
        form = SetPasswordForm(user, {'new_password1': NEW, 'new_password2': NEW})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(self.links(user), 0)

    @TWO_HASHERS
    def test_a_rehash_or_any_other_save_keeps_them(self):
        user = self.user()
        self.link(user)
        User.objects.filter(pk=user.pk).update(password=make_password(OLD, hasher='pbkdf2_sha1'))
        user = User.objects.get(pk=user.pk)
        self.assertTrue(user.check_password(OLD))
        self.assertFalse(user.password.startswith('pbkdf2_sha1'))
        user.first_name = 'Augusta'
        user.save()
        user.set_password(NEW)
        user.save(update_fields=['first_name'])
        self.assertEqual(self.links(user), 1)

    def test_only_that_accounts_links_go(self):
        user, other = self.user(), self.user('eve')
        self.link(user)
        self.link(user, 's2', private_email=True)
        self.link(other, 's3')
        user.set_password(NEW)
        user.save()
        self.assertEqual(self.links(user), 0)
        self.assertEqual(self.links(other), 1)

    def test_a_strangers_link_ends_and_the_owners_comes_back(self):
        user = self.user()
        self.link(user, 'stranger')
        user.set_password(NEW)
        user.save()
        request = RequestFactory().post('/')
        request.session = {}
        stranger = social.resolve(request, 'google', {
            'sub': 'stranger', 'email': 'someone@example.net', 'email_verified': True})
        self.assertEqual((stranger.kind, stranger.code), ('error', 'removed'))
        owner = social.resolve(request, 'google', {
            'sub': 'mine', 'email': 'ada@example.com', 'email_verified': True})
        self.assertEqual((owner.kind, owner.user), ('signin', user))
