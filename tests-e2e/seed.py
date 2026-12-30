"""Build the harness database from scratch.

Idempotent by deletion: the sqlite file is dropped and rebuilt every run, so a
baseline captured last week and a comparison captured today start from identical
state. Anything that varies between runs (row ids, timestamps rendered into a
page) would otherwise show up as a phantom pixel diff.
"""
import os
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'settings')

STATE = BASE_DIR / 'state'
USERNAME = 'visual'
PASSWORD = 'visual-harness-pw'


def main():
    if STATE.exists():
        shutil.rmtree(STATE)
    (STATE / 'media').mkdir(parents=True)

    import django
    django.setup()

    from django.core.management import call_command
    call_command('migrate', verbosity=0, interactive=False, run_syncdb=True)

    from django.contrib.auth import get_user_model
    from dlux.models import SystemSettings

    User = get_user_model()
    User.objects.create_superuser(
        username=USERNAME, email='visual@example.com', password=PASSWORD,
    )

    # An app that signs in through the browser (client_app.test.mjs).
    from dlux.models import ClientApp

    ClientApp.objects.create(
        name='Phone app', app_id='com.example.phone', abilities=['document_files_app.papers_read', 'document_files_app.own_notes'])

    # `DluxMiddleware` bounces every request to the setup wizard until this is
    # set, and `system_setup_view` redirects away from the wizard once it is —
    # so the two shoot phases need opposite values and cannot share a database.
    configured = '--unconfigured' not in sys.argv
    s = SystemSettings.load()
    s.is_configured = configured
    if '--sidebar-folder' in sys.argv:
        s.sidebar_config = {**(s.sidebar_config or {}), 'enabled': True, 'entries': [
            {'kind': 'group', 'id': 'e2e-people', 'label': 'People', 'items': [
                {'kind': 'item', 'id': 'manage_users', 'url_name': 'manage_users'},
                {'kind': 'item', 'id': 'options_view', 'url_name': 'options_view'},
            ]},
            {'kind': 'item', 'id': 'reports_overview', 'url_name': 'reports_overview'},
        ]}
    if '--display-name-email' in sys.argv:
        email = dict(s.email_config or {})
        email.update({
            'enabled': True,
            'transport': 'relay',
            'secret_storage': 'encrypted_db',
            'provider_preset': 'custom',
            'host': 'mail.example.com',
            'port': 465,
            'use_ssl': True,
            'username': 'sender@example.com',
            'default_from_email': 'Office <info@example.com>',
        })
        s.email_config = email
    if '--disable-language-override' in sys.argv:
        s.allow_user_language_override = False
    if '--always-search' in sys.argv:
        search = dict(s.search_config or {})
        search.update({'enabled': True, 'display_mode': 'always'})
        s.search_config = search
    # ScanLink ships off; the tests that need it on ask for it explicitly, so a
    # run without the flag also proves the gate keeps everything off the page.
    extra = dict(s.extra_config or {})
    extra['scanlink'] = {'enabled': '--scanlink' in sys.argv}
    if '--weather' in sys.argv:
        from dlux.system.weather import normalize_weather_config
        from dlux.weather import encrypt_api_key
        extra['weather'] = normalize_weather_config({
            'enabled': True, 'placement': 'floating',
            'encrypted_api_key': encrypt_api_key('e2e-weather-key'),
            'locations': [{'name': 'Tripoli, LY', 'lat': 32.8872, 'lon': 13.1913}],
        })
    if '--ocr-enabled' in sys.argv:
        # Saved as on, so a test can use the OCR options without flipping the
        # switch: a flipped switch needs the current password, and the settings
        # preview reports that as an invalid draft (400).
        from dlux.ocr import normalize_ocr_config
        extra['ocr'] = normalize_ocr_config({'enabled': True})
    if '--social' in sys.argv:
        # Google sign-in for the member below and for new people, who must agree
        # first. urls.py answers for the relay.
        from dlux.system.signin import normalize_signin_config
        extra['signin'] = normalize_signin_config({
            'google': {'enabled': True, 'client_id': 'e2e.apps.googleusercontent.com'},
        })
        s.public_registration_enabled = True
        s.registration_require_consent = True
        User.objects.create_user(username='member', email='member@example.com', password=PASSWORD)
        # An account that somebody else connected to the signed-in user.
        from dlux.models import SocialIdentity
        SocialIdentity.objects.create(
            user=User.objects.get(username=USERNAME), provider='google',
            subject='stranger', email='stranger@example.net')
        # Signed up with Google, so no password. urls.py answers with the email as subject.
        signed_up = User.objects.create_user(username='nopass', email='nopass@example.com')
        signed_up.profile.is_configured = True
        signed_up.profile.save(update_fields=['is_configured'])
        SocialIdentity.objects.create(
            user=signed_up, provider='google', subject='nopass@example.com', email='nopass@example.com')
    if '--every-sign-in' in sys.argv:
        # With --social: every part the sign-in card can show.
        s.auth_config = {**(s.auth_config or {}), 'forgot_password_enabled': True}
        s.privacy_policy_url = 'https://example.com/privacy'
        s.terms_url = 'https://example.com/terms'
        # The member is asked for a code, with every way to get one.
        member = User.objects.get(username='member').profile
        member.is_email_2fa_enabled = member.is_totp_2fa_enabled = True
        member.totp_secret = 'JBSWY3DPEHPK3PXP'
        member.save()
    if '--stored-secrets' in sys.argv:
        # A Google secret and an Apple key on record, so the step shows the buttons that remove them.
        from dlux.auth.social import encrypt_secret
        from dlux.system.signin import normalize_signin_config
        signin = normalize_signin_config(extra.get('signin'))
        signin['google']['encrypted_client_secret'] = encrypt_secret('GOCSPX-e2e-secret')
        signin['apple']['encrypted_private_key'] = encrypt_secret('e2e-apple-key')
        extra['signin'] = signin
    if '--captcha' in sys.argv:
        s.auth_config = {**(s.auth_config or {}), 'captcha_enabled': True}
    s.extra_config = extra
    if '--public-titlebar' in sys.argv:
        s.homepage_config = {**(s.homepage_config or {}), 'public': {
            'enabled': True, 'title': 'Citizen Services', 'show_titlebar': True}}
    if '--every-option' in sys.argv:
        every_option(s)
    style = next((arg.partition('=')[2] for arg in sys.argv if arg.startswith('--options-style=')), '')
    if style:
        s.layout_config = {**(s.layout_config or {}), 'options_style': style}
        s.options_style_rev = 1
    if '--every-choice' in sys.argv:
        # Every card of Options a person can have.
        s.theme_picker_location = 'disabled'
        s.homepage_config = {**(s.homepage_config or {}), 'allow_user_override': True}
        s.navbar_config = {**(s.navbar_config or {}), 'enabled': True, 'allow_user_mode_override': True}
    if '--sign-up-without-mail' in sys.argv:
        # Both features that need mail are on, and the mail connection is not complete.
        s.registration_config = {**(s.registration_config or {}), 'public_registration_enabled': True}
        s.auth_config = {**(s.auth_config or {}), 'email_2fa': True}
        s.email_config = {**(s.email_config or {}), 'enabled': True, 'transport': 'direct',
                          'secret_storage': 'encrypted_db', 'host': '', 'username': 'sender', 'default_from_email': ''}
    if os.environ.get('DLUX_E2E_MENU_ENTRIES'):
        # As a menu saved by 1.18 left it: every route it found, pages or not.
        entry = lambda name: {'kind': 'item', 'id': name, 'url_name': name, 'label': name, 'icon': 'bi-link-45deg'}
        s.sidebar_config = {**(s.sidebar_config or {}), 'enabled': True, 'entries': [
            entry('sample_page'),
            {'kind': 'group', 'id': 'samples-group', 'label': 'Samples', 'icon': 'bi-folder2-open',
             'items': [entry(name) for name in ('sample_unsure', 'sample_data', 'sample_move', 'sample_gone')]},
        ]}
    s.save()
    if '--volumes' in sys.argv:
        # Typed in another sequence than their dates (table_sorting.test.mjs).
        from datetime import date

        from dlux.tests.document_files_app.models import Press, Volume

        presses = [Press.objects.create(name=name, rank=rank) for name, rank in (('North Press', 1), ('Harbour Press', 2))]
        for number, (title, day) in enumerate((('Maps', 9), ('Tides', 2), ('Birds', 9), ('Winds', 25), ('Stones', None)), 1):
            Volume.objects.create(title=title, number=number, worth=100 - number, press=presses[number % 2],
                                  published=date(2026, 3, day) if day else None)
        s.search_config = {**(s.search_config or {}), 'include_data': True}
        s.save()
        if '--label-records' in sys.argv:
            # Three titles that the word list knows, and two that nobody does (automatic_labels.test.mjs).
            Volume.objects.bulk_create([Volume(title=title) for title in ('Active', 'active', 'Address', 'Harbour office', 'Harbour office')])
        if '--second-labels' in sys.argv:
            # Two titles and a press in Arabic too, one of them added automatically (second_labels_shown.test.mjs).
            from dlux.second_labels import write

            s.tables_config = {**(s.tables_config or {}), 'second_label_site': {'main': 'typed'}, 'second_labels': {
                'document_files_app.volume': {'title': 'hand'}, 'document_files_app.press': {'name': 'hand'}}}
            s.save()
            for model, name, original, text, by_person in (
                    (Volume, 'title', 'Maps', 'خرائط', True), (Volume, 'title', 'Tides', 'المد والجزر', False),
                    (Press, 'name', 'North Press', 'مطبعة الشمال', True)):
                write(model.objects.get(**{name: original}), name, 'ar', text, by_person=by_person)
        if '--downloads' in sys.argv:
            # Lists that offer files, and one file that is no longer on the disk (table_downloads.test.mjs).
            from django.core.files.base import ContentFile

            for volume in Volume.objects.exclude(title='Stones'):
                volume.scan.save(f'{volume.title}.pdf', ContentFile(b'%PDF-1.4 ' + volume.title.encode()))
            Volume.objects.filter(title='Winds').update(scan='volumes/gone.pdf')
            from dlux.tests.document_files_app.models import Portrait

            for name in ('Ann', 'Ben'):
                portrait = Portrait(name=name)
                for field, ending in (('photo', 'png'), ('photo_original', 'png'), ('public_copy', 'png'), ('paper', 'pdf')):
                    getattr(portrait, field).save(f'{name}.{ending}', ContentFile(f'{name} {field}'.encode()), save=False)
                portrait.save()
            s.tables_config = {**(s.tables_config or {}),
                               'downloads': {'document_files_app.volume': {'offer': ['excel_page', 'excel_filtered', 'files_page']}},
                               'file_names': {'document_files_app.volume': {'prefix': 'model', 'fields': ['number', 'title']}}}
            s.save()
    many_logs = next((int(arg.partition('=')[2]) for arg in sys.argv if arg.startswith('--many-logs=')), 0)
    if many_logs:
        # Enough rows for several pages of the activity log.
        from django.contrib.auth import get_user_model

        from dlux.models import ActivityLog

        author = get_user_model().objects.filter(is_superuser=True).first()
        for number in range(many_logs):
            ActivityLog.objects.create(created_by=author, action='UPDATE', model_name='Record', number=f'R{number}')

    print(
        f'seeded: {STATE / "harness.sqlite3"} '
        f'(is_configured={configured}, scanlink={"--scanlink" in sys.argv}, '
        f'language_override={"--disable-language-override" not in sys.argv}, '
        f'search_mode={"always" if "--always-search" in sys.argv else "icon"})'
    )


def every_option(s):
    """Every main switch on, and nothing under it at its default (greyed_options_kept.test.mjs)."""
    from dlux.auth.social import encrypt_secret
    from dlux.ocr import normalize_ocr_config
    from dlux.system.normalizers import email_config_fingerprint, normalize_email_config
    from dlux.system.signin import normalize_signin_config
    from dlux.utils import encrypt_email_secret

    s.theme_picker_location = 'disabled'
    s.homepage_config = {**(s.homepage_config or {}), 'public': {
        'enabled': True, 'separate_url': True, 'url': '/welcome/', 'theme': 'gold', 'title': 'Welcome',
        'meta_description': 'Who we are', 'modal_size': 'wide', 'show_titlebar': True, 'show_sidebar': True,
    }}
    s.notification_config = {
        'enabled': True,
        'flash': {'enabled': True, 'position': 'bottom_end', 'size': 'compact', 'text_size': 'lg',
                  'timeout_ms': 9000, 'max_visible': 7},
        'drawer': {'enabled': True, 'badge_enabled': False, 'preview_limit': 12},
        'bridge': {'django_messages_enabled': True},
        'retention': {'default_expiry_days': 90},
        'automatic': {'scoped_model_crud': True, 'create': False, 'update': 'off', 'delete': False},
    }
    s.sidebar_config = {
        **(s.sidebar_config or {}), 'enabled': True, 'audience': 'staff', 'accent_edge': True,
        'enable_reorder': False, 'show_icons': False, 'show_notification_badges': False,
        'allow_user_density': False, 'collapse_mode': 'hidden', 'toggle_icon': 'bi-layout-sidebar',
        'toggle_position': 'sidebar',
    }
    s.navbar_config = {**(s.navbar_config or {}), 'enabled': True, 'default_mode': 'history', 'allow_user_mode_override': False}
    s.titlebar_config = {
        **(s.titlebar_config or {}), 'show_logo': True, 'logo_treatment': 'plate', 'logo_treatment_shape': 'pill',
        'user_hub_style': 'titlebar_actions', 'actions_layout': 'grouped', 'show_sections_button': False,
    }
    s.search_config = {'enabled': True, 'display_mode': 'always', 'include_data': True}
    s.login_config = {**(s.login_config or {}), 'style': 'fullpage', 'logo_treatment': 'plate',
                      'logo_treatment_shape': 'pill', 'hero_message': {'en': 'Hello', 'ar': 'أهلًا'}}
    s.auth_config = {
        **(s.auth_config or {}), 'login_lockout_enabled': True, 'login_lockout_threshold': 8,
        'login_lockout_window_minutes': 25, 'login_lockout_duration_minutes': 35,
        'enforce_strong_passwords': True, 'strong_password_min_length': 16,
        'inactivity_timeout_enabled': True, 'inactivity_timeout_minutes': 45,
    }
    s.registration_config = {
        **(s.registration_config or {}), 'public_registration_enabled': True, 'registration_method': 'email_code',
        'registration_activation_mode': 'verified_pending_approval', 'registration_throttle_enabled': False,
        'honeypot_enabled': False, 'registration_require_consent': True, 'terms_url': 'https://example.com/terms',
    }
    s.client_ip_config = {'mode': 'x_forwarded_for', 'trusted_proxy_hops': 3}
    s.backup_config = {
        **(s.backup_config or {}), 'scheduled_enabled': True, 'schedule_interval_hours': 12, 'incremental_enabled': True,
        'full_every_days': 10, 'max_chain_length': 30,
    }
    email = normalize_email_config({
        'enabled': True, 'transport': 'relay', 'secret_storage': 'encrypted_db', 'provider_preset': 'custom',
        'host': 'mail.example.com', 'port': 2525, 'use_tls': True, 'tls_verify': False, 'timeout': 45,
        'username': 'sender@example.com', 'encrypted_password': encrypt_email_secret('e2e-mail-password'),
        'default_from_email': 'Office <office@example.com>', 'failure_notification_recipients': 'ops@example.com',
    })
    email.update(verified=True, verified_at='2026-08-05T10:00:00+00:00', verified_fingerprint=email_config_fingerprint(email))
    s.email_config = email
    s.extra_config['ocr'] = normalize_ocr_config({
        'enabled': True, 'auto_on_save': False, 'search': False, 'mode': 'ocr', 'threads': 3, 'max_file_mb': 20,
        'background_enabled': True, 'background_interval': 600, 'background_batch_size': 2,
    })
    # Editable only where the test server's relay offers them (DLUX_E2E_SOCIAL).
    s.extra_config['signin'] = normalize_signin_config({
        'google': {'enabled': True, 'client_id': 'e2e.apps.googleusercontent.com',
                   'encrypted_client_secret': encrypt_secret('GOCSPX-e2e-secret')},
        'apple': {'enabled': True, 'client_id': 'com.example.e2e', 'team_id': 'TEAM123456', 'key_id': 'KEY1234567',
                  'encrypted_private_key': encrypt_secret('e2e-apple-key')},
    })


if __name__ == '__main__':
    main()
