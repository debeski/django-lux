"""What an app may do, in words, and telling its people when that grows.

A linked device has the abilities its app has at this moment, so one that is ticked later
works at once for people who approved the app before. They are told.
"""

from types import SimpleNamespace

from ..client_api import known
from ..translations import get_current_language_code, get_strings
from ..utils.mail import dispatch_mail_task
from .account_notices import tell_account

NAMED_IN_A_NOTICE = 20


def in_words(abilities, strings):
    """One line for each: ``{'name', 'label', 'writes', 'takes'}``. ``takes`` is for the administrator."""
    return [{
        'name': ability.full_name, 'label': strings.get(ability.text_key) or ability.full_name,
        'writes': ability.writes, 'takes': ', '.join(ability.permissions),
    } for ability in abilities]


def _people_of(app):
    """Whoever is signed in to ``app``, or has approved it a moment ago."""
    from ..models import ClientGrant, LinkedDevice

    waiting = ClientGrant.objects.filter(used_at=None, approved_at__isnull=False).still_good()
    return {row.user_id: row.user for rows in (LinkedDevice.objects.signed_in(), waiting) for row in rows.filter(app=app)}


def give(app, names):
    """The one place that changes what a linked app may do: ``(added, taken away)``.

    ``names`` replaces the list. A name the project does not declare any more stays only if the
    app had it: the ability may be back with the next release.
    """
    before = set(app.abilities or ())
    wanted = [ability.full_name for ability in known(names)]
    after = wanted + sorted(name for name in before & set(names) if name not in wanted)
    added, taken = sorted(set(after) - before), sorted(before - set(after))
    app.abilities = after
    if app.pk and (added or taken):
        app.save(update_fields=['abilities'])
    if app.pk and added and _people_of(app):
        dispatch_mail_task('dlux.tasks.tell_app_abilities', [app.pk, added], lambda: tell_of_new(app.pk, added))
    return added, taken


def tell_of_new(app_pk, names):
    """In the worker, or in this process after the save."""
    from ..models import ClientApp

    app = ClientApp.objects.filter(pk=app_pk).first()
    added = known(set(names) & set(app.abilities)) if app else []
    if not added:
        return
    told = {}
    for user in _people_of(app).values():
        # An administrator caused this: it is written in the reader's language, not theirs.
        language = get_current_language_code(SimpleNamespace(user=user))
        if language not in told:
            strings = get_strings(language)
            lines = [line['label'] for line in in_words(added, strings)]
            comma = strings.get('list_separator') or ', '
            told[language] = strings, comma.join(lines[:NAMED_IN_A_NOTICE]) + (' …' if len(lines) > NAMED_IN_A_NOTICE else '')
        strings, text = told[language]
        tell_account(user, 'app_more', strings=strings, app=app.name, abilities=text)
