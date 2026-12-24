"""What an app may do, in words, and telling its people when that grows.

Sign-ins follow the app's list as it is now, so a permission added to it reaches the
people who approved the app before. They hear about it (``dlux.signals``).
"""

from types import SimpleNamespace

from django.apps import apps
from django.utils import timezone

from ..translations import get_current_language_code, get_strings
from ..utils.mail import dispatch_mail_task
from .account_notices import tell_account
from .client_apps import live_sign_ins

NAMED_IN_A_NOTICE = 20


def permissions_in_words(permissions, strings):
    """``[{'label': 'Invoices', 'actions': ['view', 'add']}, …]``, one line per kind of record."""
    order = ('view', 'add', 'change', 'delete')

    def place(perm):
        action = perm.codename.partition('_')[0]
        return (perm.content_type.app_label, perm.content_type.model,
                order.index(action) if action in order else len(order), perm.codename)

    lines, names = {}, {}
    for perm in sorted(permissions, key=place):
        action, _, model_name = perm.codename.partition('_')
        kind = perm.content_type
        if action in order and model_name == kind.model:
            model = kind.model_class()
            fallback = str(model._meta.verbose_name_plural) if model else model_name
            key, label = (kind.app_label, model_name), strings.get(f'model_{model_name}') or fallback
            names.setdefault(label, set()).add(key)
            lines.setdefault(key, (label, kind.app_label, []))[2].append(strings.get(f'client_can_{action}') or action)
        else:
            label = strings.get(f'perm_{perm.codename}') or perm.name
            lines.setdefault(('', label), (label, '', []))
    return [
        # Two apps of the project may call their records the same.
        {'label': f'{label} [{_app_name(app_label, strings)}]' if len(names.get(label, ())) > 1 else label, 'actions': actions}
        for label, app_label, actions in lines.values()
    ]


def _app_name(app_label, strings):
    try:
        return strings.get(f'app_{app_label}') or str(apps.get_app_config(app_label).verbose_name)
    except LookupError:
        return app_label


def _people_of(app):
    """Whoever is signed in to ``app``, or has approved it a moment ago."""
    from ..models import ClientGrant

    waiting = ClientGrant.objects.filter(
        app=app, used_at=None, expires_at__gt=timezone.now(), app__is_active=True, user__is_active=True)
    return {row.user_id: row.user for rows in (live_sign_ins().filter(app=app), waiting.select_related('user'))
            for row in rows}


def tell_of_new_permissions(app, permission_pks):
    """``app`` was given more: its sign-ins have it at once, so their people are told (off the request)."""
    if _people_of(app):
        pks = sorted(permission_pks)
        dispatch_mail_task('dlux.tasks.tell_app_permissions', [app.pk, pks], lambda: deliver_new_permissions(app.pk, pks))


def deliver_new_permissions(app_pk, permission_pks):
    """In the worker, or in this process after the save."""
    from ..models import ClientApp

    app = ClientApp.objects.filter(pk=app_pk).first()
    added = list(app.permissions.filter(pk__in=permission_pks).select_related('content_type')) if app else []
    if not added:
        return
    told = {}
    for user in _people_of(app).values():
        # An administrator caused this: it is written in the reader's language, not theirs.
        language = get_current_language_code(SimpleNamespace(user=user))
        if language not in told:
            strings = get_strings(language)
            told[language] = strings, _in_one_line(added, strings)
        strings, text = told[language]
        tell_account(user, 'app_more', strings=strings, app=app.name, permissions=text)


def _in_one_line(permissions, strings):
    comma = strings.get('list_separator') or ', '
    lines = [f"{line['label']} ({comma.join(line['actions'])})" if line['actions'] else line['label']
             for line in permissions_in_words(permissions, strings)]
    return comma.join(lines[:NAMED_IN_A_NOTICE]) + (' …' if len(lines) > NAMED_IN_A_NOTICE else '')
