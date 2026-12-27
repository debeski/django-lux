"""Build one invented project's site from nothing: settings, people, records, activity, backups.

    DOC_PROJECT=library python seed_site.py [--unconfigured]

The site's folder under ``state/`` is rebuilt on every run.
"""
import datetime
import hashlib
import io
import json
import os
import random
import shutil
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent.parent), str(HERE)]
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'picture_settings')
os.environ.setdefault('DOC_PROJECT', 'library')
PASSWORD = 'pictures-only-pw'
STATE = HERE / 'state' / os.environ.setdefault('DOC_SITE', os.environ['DOC_PROJECT'])
PAPERS = HERE / 'state' / 'papers'


def main():
    if STATE.exists():
        shutil.rmtree(STATE)
    (STATE / 'media').mkdir(parents=True)

    import django
    django.setup()
    from django.conf import settings
    from django.core.management import call_command

    from projects import data

    call_command('migrate', verbosity=0, interactive=False, run_syncdb=True)
    site = data.SITES[settings.PROJECT]
    rng = random.Random(settings.PROJECT)
    people = staff(site)
    configure(site, settings.PROJECT, '--unconfigured' not in sys.argv)
    made = data.fill(settings.PROJECT)
    spread_over_scopes(settings.PROJECT, rng)
    if settings.PROJECT == 'studio':
        file_papers(made, PAPERS, people[0])
    activity(settings.PROJECT, people, rng)
    if settings.PROJECT == 'library':
        backups(people[0], rng)
        updates_and_operations(people[0])
        apps_and_devices(people)
    if settings.PROJECT == 'school':
        registrations(rng)
    if settings.PROJECT == 'shop':
        pictures()


def staff(site):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group, Permission
    from django.utils import timezone

    from dlux.models import GroupProfile, Scope, ScopeSettings

    scope_settings = ScopeSettings.load()
    scope_settings.is_enabled = True
    scope_settings.save()
    scopes = [Scope.objects.create(name=name) for name in site['scopes']]
    names = {'en': ('Desk team', 'Back office'), 'ar': ('فريق الاستقبال', 'المكتب الخلفي')}[site['language']]
    groups = []
    for name in names:
        group = Group.objects.create(name=name)
        group.permissions.set(Permission.objects.filter(content_type__app_label=os.environ['DOC_PROJECT'])[:8])
        GroupProfile.objects.get_or_create(group=group)
        groups.append(group)
    people = []
    for n, (username, first, last, role) in enumerate(site['staff']):
        user = get_user_model().objects.create_user(
            username=username, first_name=first, last_name=last, email=f'{username}@example.com', password=PASSWORD,
            is_staff=role != 'user', is_superuser=role == 'admin', is_active=n != 8)
        user.last_login = timezone.now() - datetime.timedelta(hours=n * 7 + 1)
        user.date_joined = timezone.now() - datetime.timedelta(days=900 - n * 47)
        user.save()
        if role != 'admin':
            user.groups.add(groups[n % 2])
            user.profile.scope = scopes[n % len(scopes)]
        user.profile.phone = f'555 01{20 + n * 3}'
        user.profile.is_totp_2fa_enabled = n in (0, 1, 5)
        user.profile.is_email_2fa_enabled = n in (2, 5)
        user.profile.is_configured = True
        user.profile.preferences = {**(user.profile.preferences or {}), 'dlux_dismissed_dialogs': {}}
        user.profile.save()
        people.append(user)
    # The person in the pictures signs in without a code.
    profile = people[0].profile
    profile.is_totp_2fa_enabled = False
    profile.save()
    return people


def spread_over_scopes(project, rng):
    from django.apps import apps

    from dlux.models import Scope

    scopes = list(Scope.objects.order_by('pk'))
    for model in apps.get_app_config(project).get_models():
        for pk in model.objects.order_by('pk').values_list('pk', flat=True):
            model.objects.filter(pk=pk).update(scope=rng.choice(scopes))


def configure(site, project, configured):
    from dlux.models import SystemSettings
    from dlux.system.normalizers import email_config_fingerprint, normalize_email_config
    from dlux.system.signin import normalize_signin_config
    from dlux.system.weather import normalize_weather_config
    from dlux.utils import encrypt_email_secret
    from dlux.weather import encrypt_api_key
    from importlib import import_module

    from projects import data

    s = SystemSettings.load()
    s.is_configured = configured
    if not configured:
        s.save()
        return
    s.system_names = site['names']
    s.default_language = site['language']
    s.default_theme = site['theme']
    pages = import_module(f'projects.{project}.pages').PAGES
    item = lambda name, icon: {'kind': 'item', 'id': name, 'url_name': name, 'icon': icon}
    words = {'en': ('Records', 'Administration'), 'ar': ('السجلات', 'الإدارة')}[site['language']]
    s.sidebar_config = {**(s.sidebar_config or {}), 'enabled': True, 'entries': [
        item('home', 'bi-speedometer2'),
        {'kind': 'group', 'id': 'records', 'label': words[0], 'icon': site['icon'], 'items': [item(f'{page.name}s', page.icon) for page in pages]},
        {'kind': 'group', 'id': 'administration', 'label': words[1], 'icon': 'bi-gear', 'items': [
            item('manage_users', 'bi-people'), item('reports_overview', 'bi-bar-chart'), item('user_activity_log', 'bi-clock-history')]},
    ]}
    s.homepage_config = {**(s.homepage_config or {}), 'default_url': '/overview/'}
    s.home_url = '/overview/'
    s.logo = logo(project)
    s.auth_config = {**(s.auth_config or {}), 'forgot_password_enabled': True, 'email_2fa': True}
    email = normalize_email_config({
        'enabled': True, 'transport': 'relay', 'secret_storage': 'encrypted_db', 'provider_preset': 'custom', 'host': 'mail.example.com',
        'port': 587, 'use_tls': True, 'username': 'office@example.com', 'encrypted_password': encrypt_email_secret('pictures-only'),
        'default_from_email': f'{site["names"]["en"]} <office@example.com>', 'failure_notification_recipients': 'help@example.com'})
    email.update(verified=True, verified_at='2026-11-02T09:00:00+00:00', verified_fingerprint=email_config_fingerprint(email))
    s.email_config = email
    s.backup_config = {**(s.backup_config or {}), 'scheduled_enabled': True, 'incremental_enabled': True, 'max_backups_to_keep': 30}
    s.search_config = {'enabled': True, 'display_mode': 'icon' if project == 'library' else 'always', 'include_data': True}
    extra = dict(s.extra_config or {})
    extra['scanlink'] = {'enabled': project == 'studio'}
    extra['entry_clipboard'] = {'enabled': project == 'shop'}
    if project in ('library', 'clinic'):
        extra['weather'] = normalize_weather_config({
            'enabled': True, 'placement': 'embed', 'encrypted_api_key': encrypt_api_key('pictures-only'),
            'locations': [{'name': 'Harrowmere' if site['language'] == 'en' else 'المروج', 'lat': 12.5, 'lon': -30.0}],
        })
    if project == 'school':
        from dlux.auth.social import encrypt_secret

        extra['signin'] = normalize_signin_config({
            'google': {'enabled': True, 'client_id': 'pictures.apps.googleusercontent.com',
                       'encrypted_client_secret': encrypt_secret('pictures-only')},
            'apple': {'enabled': True, 'client_id': 'com.example.pictures', 'team_id': 'EXAMPLE000', 'key_id': 'EXAMPLE000',
                      'encrypted_private_key': encrypt_secret('pictures-only')},
        })
        s.public_registration_enabled = True
        s.registration_require_consent = True
        s.privacy_policy_url, s.terms_url = 'https://example.com/privacy', 'https://example.com/terms'
    s.extra_config = extra
    for field, value in data.LOOKS.get(os.environ['DOC_SITE'], {}).items():
        setattr(s, field, {**(getattr(s, field) or {}), **value} if isinstance(value, dict) else value)
    s.save()


LOGOS = {
    'library': ('#3f6b52', '<path d="M12 18c8-4 15-4 20 1 5-5 12-5 20-1v28c-8-4-15-4-20 1-5-5-12-5-20-1z"/><path d="M32 19v28" stroke="#3f6b52" stroke-width="3"/>'),
    'shop': ('#b4532a', '<path d="M24 12h16l-3 9c9 5 12 12 10 20-1 7-6 11-15 11s-14-4-15-11c-2-8 1-15 10-20z"/>'),
    'clinic': ('#12805c', '<path d="M27 13h10v14h14v10H37v14H27V37H13V27h14z"/>'),
    'studio': ('#1f5fa8', '<path d="M8 42h48v6H8zM12 42c0-26 40-26 40 0h-6c0-18-28-18-28 0z"/><path d="M30 24h4v18h-4z"/>'),
    'school': ('#5a4fa3', '<path d="M12 16h40v26H34L22 52V42H12z"/>'),
}


def logo(project):
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage

    ground, shape = LOGOS[project]
    picture = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="15" fill="{ground}"/><g fill="#fff">{shape}</g></svg>'
    return default_storage.save(f'dlux/branding/{project}.svg', ContentFile(picture.encode()))


def updates_and_operations(author):
    """What the worker and Composer's agent record on a deployment."""
    from django.conf import settings
    from django.utils import timezone

    from dlux.models import DluxOpsRun, DluxUpdateState

    now = timezone.now()
    status = Path(settings.DLUX_UPDATE_RUNTIME_ROOT) / 'state' / 'agent' / 'agent-status.json'
    status.parent.mkdir(parents=True)
    status.write_text(json.dumps({'composer_version': '1.14.0', 'agent_version': '1.14.0', 'deployer_version': '1.14.0', 'observed_at': now.isoformat()}))
    state = DluxUpdateState.load()
    state.last_checked_at = state.worker_seen_at = now - datetime.timedelta(minutes=12)
    state.save()
    for operation, result in (
        ('check', {'findings': [
            {'level': 'warn', 'name': 'backup-age', 'message': 'The last full backup is 3 days old.'},
            {'level': 'ok', 'name': 'proxy', 'message': 'The proxy asks before it serves a stored file.'},
            {'level': 'ok', 'name': 'secrets', 'message': 'Secret files are readable by their owner only.'},
        ]}),
        ('services', {'services': [
            {'name': name, 'state': 'running', 'health': 'healthy', 'can_restart': name != 'db'} for name in ('web', 'worker', 'db', 'redis', 'caddy', 'smtp-relay')]}),
    ):
        DluxOpsRun.objects.create(operation=operation, status=DluxOpsRun.STATUS_COMPLETED, is_active=False, result=result,
                                  requested_by_username=author.username, completed_at=now - datetime.timedelta(minutes=9))


def file_papers(contracts, papers, author):
    """Give each contract a PDF that `take.mjs` drew, and one of them an earlier version."""
    from django.core.files.base import ContentFile

    from django.core.files.storage import base as storage
    from django.utils import timezone

    from dlux.files.history import save_new_version
    from dlux.models import FileVersion

    # A second file of one name gets the same ending on every run.
    storage.get_random_string = lambda length: 'b2' * 3 + 'x'
    drawn = sorted(papers.glob('*.pdf'))
    for contract, paper in zip(contracts, drawn * len(contracts)):
        contract.refresh_from_db()
        contract.pdf_file.save(f'{contract.number}.pdf', ContentFile(paper.read_bytes()))
    for paper in drawn[:2]:
        save_new_version(contracts[0], drawn[0].read_bytes(), field_name='pdf_file', user=author)
    for back, pk in enumerate(FileVersion.objects.order_by('-version_number').values_list('pk', flat=True)):
        FileVersion.objects.filter(pk=pk).update(created_at=timezone.now() - datetime.timedelta(days=2 + back * 6, hours=back * 3))


def activity(project, people, rng):
    """Five months of work, busier in the day and on weekdays."""
    from django.apps import apps
    from django.utils import timezone

    from dlux.models import ActivityLog

    ActivityLog.objects.all().delete()
    now = timezone.now()
    models = [model for model in apps.get_app_config(project).get_models()]
    rows = []
    agents = ['Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/142.0', 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15']

    def add(when, user, action, **kwargs):
        rows.append((when, ActivityLog(created_by=user, action=action, scope=user.profile.scope, user_agent=rng.choice(agents),
                                       ip_address=f'203.0.113.{10 + people.index(user)}', **kwargs)))

    for back in range(150):
        date = now - datetime.timedelta(days=back)
        if date.weekday() == 6:
            continue
        for _ in range(rng.randint(3, 9) + (150 - back) // 30):
            model = rng.choices(models, weights=range(1, len(models) + 1))[0]
            record = rng.choice(list(model.objects.all()[:40]))
            when = date.replace(hour=rng.randint(8, 17) if back else rng.randint(7, 9), minute=rng.randint(0, 59), second=rng.randint(0, 59))
            add(when, rng.choices(people, weights=[5, 4, 4] + [2] * (len(people) - 3))[0],
                rng.choices(['CREATE', 'UPDATE', 'DELETE'], weights=[5, 7, 1])[0],
                category='user', model_name=model._meta.model_name, model_key=model._meta.label_lower, object_id=record.pk,
                number=getattr(record, 'number', None) or getattr(record, 'code', '') or str(record))
        if back < 20:
            for user in people[:4]:
                add(date.replace(hour=7, minute=rng.randint(30, 59), second=0), user, 'LOGIN', category='audit')
    ActivityLog.objects.bulk_create([row for _, row in rows])
    # `created_at` is set by the model on insert.
    for (when, _), pk in zip(rows, ActivityLog.objects.order_by('pk').values_list('pk', flat=True)):
        ActivityLog.objects.filter(pk=pk).update(created_at=when)


def backups(author, rng):
    from django.utils import timezone

    from dlux.backup.chain import migration_digest, new_index, write_index_sidecar
    from dlux.models import SystemBackup

    now = timezone.now()
    chain = root = None
    for n in range(8):
        full = n in (0, 4)
        token = uuid.UUID(int=rng.getrandbits(128)).hex
        if full:
            chain, root = token, None
        made = now - datetime.timedelta(days=7 - n, hours=8)
        row = SystemBackup.objects.create(
            token=token, index_root='0' * 64, migration_digest=migration_digest(), requested_by_username='' if n else author.username,
            trigger='scheduled' if n else 'manual', status='completed', kind='full' if full else 'incremental', parent=root,
            chain_id=chain, sequence=n % 4, encryption='server', media_included=True, system_data_included=True,
            file_path=f'dlux_backups/library-{made:%Y%m%d}.dlb', file_size=rng.randint(180, 240) * 1024 ** 2 if full else rng.randint(4, 19) * 1024 ** 2,
            model_count=31, row_count=18240 + n * 163, file_count=412 + n * 9, progress_percent=100)
        SystemBackup.objects.filter(pk=row.pk).update(
            created_at=made, started_at=made, completed_at=made + datetime.timedelta(minutes=2))
        root = row
    # The newest one can be continued, so an incremental backup is offered.
    write_index_sidecar(root.index_path, new_index())


def apps_and_devices(people):
    from django.utils import timezone

    from dlux.models import ClientApp, LinkedDevice

    now = timezone.now()
    apps = [ClientApp.objects.create(name=name, app_id=app_id, created_by=people[0]) for name, app_id in (
        ('Shelf Scanner', 'com.example.shelfscanner'), ('Reading Room Kiosk', 'com.example.kiosk'))]
    for n, (user, app, name, model, system) in enumerate([
        (0, 0, 'Mara’s phone', 'Phone 12', 'Android 17'), (0, 1, 'Front desk', 'Desktop', 'Windows 11'),
        (1, 0, 'Tomas’s tablet', 'Tablet S', 'Android 16'), (2, 0, 'Ines’s phone', 'Phone Mini', 'iOS 26'),
    ]):
        LinkedDevice.objects.create(
            user=people[user], app=apps[app], device_uid=f'device-{n}', name=name, model=model, system=system, app_version='1.4.2',
            token_hash=f'{n:064}', linked_at=now - datetime.timedelta(days=30 + n * 9), signed_in_at=now - datetime.timedelta(days=9 + n),
            last_used_at=now - datetime.timedelta(hours=n * 5 + 1), expires_at=now + datetime.timedelta(days=80))


def registrations(rng):
    from django.contrib.auth import get_user_model
    from django.utils import timezone

    from dlux.models import PublicRegistration

    from projects.data import PEOPLE_AR

    now = timezone.now()
    for n, name in enumerate(PEOPLE_AR[:6]):
        first, last = name.split(' ', 1)
        user = get_user_model().objects.create_user(f'learner{n + 1}', f'learner{n + 1}@example.com', PASSWORD,
                                                    first_name=first, last_name=last, is_active=False)
        row = PublicRegistration.objects.create(
            user=user, email=user.email, status='pending_approval' if n < 5 else 'pending_email', activation_mode='verified_pending_approval',
            token_hash=f'{n:064}', consented_at=now, ip_address=f'203.0.113.{60 + n}', expires_at=now + datetime.timedelta(days=2),
            verified_at=now - datetime.timedelta(hours=n * 3 + 1))
        PublicRegistration.objects.filter(pk=row.pk).update(created_at=now - datetime.timedelta(hours=n * 3 + 2))


def pictures():
    """A few drawn pictures for the Asset Manager."""
    from django.core.files.base import ContentFile
    from PIL import Image, ImageDraw

    from dlux.models import ManagedAsset, assets

    names = random.Random('assets')
    assets.uuid = SimpleNamespace(uuid4=lambda: uuid.UUID(int=names.getrandbits(128)))

    for n, (title, ground, shapes) in enumerate([
        ('Autumn poster', '#e9d8c3', ['#b5562f', '#d98f4e', '#6b7f4a']), ('Stoneware poster', '#d7dfd6', ['#5e7466', '#93a899', '#f4f1ea']),
        ('Gift card', '#2f4858', ['#f6ae2d', '#f26419', '#86bbd8']), ('Opening hours sign', '#f3efe6', ['#33658a', '#2f4858', '#f6ae2d']),
        ('Market poster', '#c8d9e6', ['#567c8d', '#2f4156', '#f5efeb']), ('Linen poster', '#ece4da', ['#a39081', '#c9b8a8', '#7d6b5d']),
    ]):
        image = Image.new('RGB', (900, 600), ground)
        draw = ImageDraw.Draw(image)
        for k, colour in enumerate(shapes):
            x = 130 + k * 220
            draw.rounded_rectangle((x, 180 + (n * 37 + k * 50) % 120, x + 180, 600), 40 + (n * 30) % 60, fill=colour)
            draw.ellipse((x + 40, 60 + (k * 60 + n * 20) % 130, x + 140, 160 + (k * 60 + n * 20) % 130), fill=shapes[(k + 1) % 3])
        out = io.BytesIO()
        image.save(out, 'PNG')
        content = ContentFile(out.getvalue(), name=f'picture-{n + 1}.png')
        ManagedAsset.objects.create(title=title, slug=title.lower().replace(' ', '-'), kind='image', file=content, mime_type='image/png',
                                    size_bytes=content.size, checksum=hashlib.sha256(out.getvalue()).hexdigest(), width=900, height=600)


if __name__ == '__main__':
    main()
    print(json.dumps({'site': os.environ['DOC_PROJECT']}))
