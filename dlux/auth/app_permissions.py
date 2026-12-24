"""What an app may do, in words, and telling its people when that grows.

Sign-ins follow the app's list as it is now, so a permission added to it reaches the
people who approved the app before. They hear about it (``dlux.signals``).
"""

from django.utils import timezone

from ..translations import get_strings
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

    lines = {}
    for perm in sorted(permissions, key=place):
        action, _, model_name = perm.codename.partition('_')
        if action in order and model_name == perm.content_type.model:
            model = perm.content_type.model_class()
            fallback = str(model._meta.verbose_name_plural) if model else model_name
            label = strings.get(f'model_{model_name}') or fallback
            lines.setdefault(label, []).append(strings.get(f'client_can_{action}') or action)
        else:
            lines.setdefault(strings.get(f'perm_{perm.codename}') or perm.name, [])
    return [{'label': label, 'actions': actions} for label, actions in lines.items()]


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
    strings = get_strings()
    comma = strings.get('list_separator') or ', '
    lines = [f"{line['label']} ({comma.join(line['actions'])})" if line['actions'] else line['label']
             for line in permissions_in_words(added, strings)]
    text = comma.join(lines[:NAMED_IN_A_NOTICE]) + (' …' if len(lines) > NAMED_IN_A_NOTICE else '')
    for user in _people_of(app).values():
        tell_account(user, 'app_more', app=app.name, permissions=text)
