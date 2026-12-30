"""Telling people what changed in how their account is signed in to.

Always in-app, and by email whenever the site can send mail: these are the
messages that show an owner what somebody else did.
"""

import logging
import time
from types import SimpleNamespace

from ..links import profile_address

logger = logging.getLogger('dlux')


def strings_for(user):
    """The texts in the reader's language, for a notice that somebody else's request causes."""
    from ..translations import get_current_language_code, get_strings

    return get_strings(get_current_language_code(SimpleNamespace(user=user)))


def tell_account(user, key, *, addresses=(), strings=None, **values):
    """Send ``account_notice_<key>_title`` and ``_message`` to ``user``, and to ``addresses`` (default: the account's)."""
    from ..notifications import notify
    from ..translations import get_strings
    from ..utils import email_flow_ready, email_switched_off, get_email_service_status, note_held_mail, queue_dlux_mail
    from .password_reset import reset_email_system_name

    try:
        strings = strings or get_strings()
        title = strings.get(f'account_notice_{key}_title')
        message = strings.get(f'account_notice_{key}_message').format(**values)
        notify.warning(
            message, title=title, category='security', action=f'account_{key}',
            # Also when an administrator of another scope did it.
            recipients=[user], any_scope=True, to=[], persist=True, flash=False, email=False, include_actor=True,
            target_url=profile_address('devices' if key.startswith('app') else 'security'),
            event_key=f'account_{key}:{user.pk}:{time.time()}',
        )
        recipients = list(dict.fromkeys(str(a).strip().lower() for a in (addresses or [user.email]) if str(a or '').strip()))
        if recipients and email_flow_ready(get_email_service_status()):
            body = strings.get('account_notice_mail_body').format(
                system=reset_email_system_name(), username=user.get_username(), message=message)
            # One message each: the old and the new address must not see one another.
            for address in recipients:
                queue_dlux_mail(title, body, [address], feature='account_notice')
        elif recipients and email_switched_off():
            note_held_mail('account_notice')
    except Exception:
        logger.warning('Could not tell the account about a change (%s)', key, exc_info=True)
