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

    # `DluxMiddleware` bounces every request to the setup wizard until this is
    # set, and `system_setup_view` redirects away from the wizard once it is —
    # so the two shoot phases need opposite values and cannot share a database.
    configured = '--unconfigured' not in sys.argv
    s = SystemSettings.load()
    s.is_configured = configured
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
            'default_from_email': 'Debeski <info@debeski.ly>',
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
    s.extra_config = extra
    s.save()

    print(
        f'seeded: {STATE / "harness.sqlite3"} '
        f'(is_configured={configured}, scanlink={"--scanlink" in sys.argv}, '
        f'language_override={"--disable-language-override" not in sys.argv}, '
        f'search_mode={"always" if "--always-search" in sys.argv else "icon"})'
    )


if __name__ == '__main__':
    main()
