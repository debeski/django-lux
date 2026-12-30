"""The rules between settings steps, in one place.

A rule reads the row as it will be stored, whole, and names the steps whose save it runs for.
It either changes a few keys (``changes``, which it has to declare) or refuses the save with
a message on a field of the step (``refuses``). The form asks the rules while it validates, and
``settings_save`` asks them again on the locked row. The first setup saves every step, so all
of them run there.
"""

from dataclasses import dataclass, field
from typing import Any, Callable

from django.utils.module_loading import import_string

from .constants import SETUP_STEP_SLUGS
from .normalizers import (
    email_config_fingerprint,
    normalize_auth_config,
    normalize_email_config,
    normalize_language_catalog,
)
from .settings_keys import value_at
from .signin import PROVIDERS, SECRET_KEYS, normalize_signin_config


@dataclass(frozen=True)
class Refusal:
    field: str
    message_key: str
    message: str


@dataclass(frozen=True)
class SettingsRule:
    name: str
    steps: frozenset
    run: Callable
    changes: tuple = ()


@dataclass
class RuleContext:
    """What a rule may ask beside the row: whether mail works, and what the page had locked."""

    steps: frozenset
    mail_ready: Callable[[Any], bool]
    setup: bool = False
    locked: frozenset = frozenset()
    # The row as it was before this save, to tell a switch that is turned on from one that stays on.
    before: Any = None
    # Columns a settings file sets: they stand as the file has them.
    from_file: frozenset = frozenset()


@dataclass
class Outcome:
    changes: dict = field(default_factory=dict)
    refusals: list = field(default_factory=list)


# The switches nobody can use without working mail, and the column of each.
NEEDS_MAIL = {'public_registration_enabled': 'registration_config', 'email_2fa': 'auth_config'}


def _dict(value):
    return value if isinstance(value, dict) else {}


def _offered_default_language(row, context, outcome):
    """The default language is one the site offers; after its removal English takes over, or the first one left."""
    languages = _dict(row.language_config).get('languages') or normalize_language_catalog()
    if (row.default_language or 'en') not in languages:
        outcome.changes[('default_language',)] = 'en' if 'en' in languages else next(iter(languages), 'en')


def _main_language_of_second_texts(row, context, outcome):
    """With another default language the second texts of fields keep the main language that they had."""
    if context.setup:
        return
    offered = Outcome()
    _offered_default_language(row, context, offered)
    # By name: what holds the texts reads the settings.
    tables = import_string('dlux.second_labels.keep_main_language')(context.before, row, offered.changes.get(('default_language',)))
    if tables is not None:
        outcome.changes[('tables_config',)] = tables


def _allowed_default_theme(row, context, outcome):
    allowed = _dict(row.theme_config).get('allowed_themes')
    if allowed and (row.default_theme or 'light') not in allowed:
        outcome.refusals.append(Refusal(
            'default_theme', 'error_default_theme_not_allowed', 'The default theme must stay among the allowed themes.'))


def _allowed_default_fonts(row, context, outcome):
    """A language whose font is no longer allowed takes the first allowed one."""
    typography = _dict(row.typography_config)
    allowed, chosen = typography.get('allowed_fonts'), typography.get('default_fonts')
    if allowed and isinstance(chosen, dict) and any(slug not in allowed for slug in chosen.values()):
        outcome.changes[('typography_config', 'default_fonts')] = {
            language: slug if slug in allowed else allowed[0] for language, slug in chosen.items()
        }


def _consent_has_a_policy(row, context, outcome):
    """Nobody can be asked to agree to a policy that is not there."""
    registration = _dict(row.registration_config)
    if not registration.get('registration_require_consent') or 'registration_require_consent' in context.locked:
        return
    if not any(registration.get(key) for key in (
        'terms_url', 'privacy_policy_url', 'terms_text', 'privacy_policy_text',
    )):
        outcome.refusals.append(Refusal(
            'registration_require_consent', 'error_consent_needs_policy',
            'Add a terms or privacy policy, as a URL or pasted text, before requiring agreement.'))


def _was_on(context, column, *path):
    """Whether the row had this switch on before the save. In the first setup nothing was on yet."""
    if context.before is None or context.setup:
        return False
    value, found = value_at(getattr(context.before, column), path)
    return bool(found and value)


def _mail_waits(row, context):
    """Email is switched off, not broken: the Email step says what stops, and the switches wait for it."""
    return 'email' in context.steps and normalize_email_config(_dict(row.email_config))['switched_off']


def _mail_switches_need_mail(row, context, outcome):
    """Notifications stop going out by mail when mail stops working, and cannot be switched to it
    before it works. The Notifications step alone leaves a switch that was on already."""
    if 'notification_config' in context.from_file or _mail_waits(row, context):
        return
    mail = _dict(_dict(row.notification_config).get('email'))
    on = [
        name for name in ('enabled', 'default')
        if mail.get(name) and ('email' in context.steps or not _was_on(context, 'notification_config', 'email', name))
    ]
    if on and not context.mail_ready(row.email_config):
        outcome.changes.update({('notification_config', 'email', name): False for name in on})


def _sign_up_and_codes_need_mail(row, context, outcome):
    """Public registration and emailed two-factor codes lock people out without working mail.

    Turning one on is refused, and so is a mail connection that leaves one without mail. The
    Access & Security step may leave one on that was on before, so that everything else there,
    and turning it off, can still be saved. Switching email off is allowed: it is a choice, made
    with the list of what stops beside it.
    """
    switched_on = [
        name for name, column in NEEDS_MAIL.items()
        if _dict(getattr(row, column)).get(name) and ('email' in context.steps or not _was_on(context, column, name))
    ]
    if not switched_on or context.mail_ready(row.email_config) or not context.setup and _mail_waits(row, context):
        return
    if context.setup:
        key, message = 'email_required_in_setup', (
            'This needs working email. Fill in the Email Service step, or switch this off for now.')
    else:
        key, message = 'email_required_for_features', (
            'Public registration and email 2FA need working email delivery. '
            'Finish the Email step and send a test email first.')
    fields = switched_on if 'security' in context.steps else ['email_config_enabled']
    outcome.refusals.extend(Refusal(name, key, message) for name in fields)


RULES = (
    SettingsRule('offered_default_language', frozenset({'languages'}), _offered_default_language,
                 changes=(('default_language',),)),
    SettingsRule('main_language_of_second_texts', frozenset({'languages'}), _main_language_of_second_texts,
                 changes=(('tables_config',),)),
    SettingsRule('allowed_default_theme', frozenset({'appearance'}), _allowed_default_theme),
    SettingsRule('allowed_default_fonts', frozenset({'appearance'}), _allowed_default_fonts,
                 changes=(('typography_config', 'default_fonts'),)),
    SettingsRule('consent_has_a_policy', frozenset({'security'}), _consent_has_a_policy),
    SettingsRule('mail_switches_need_mail', frozenset({'email', 'notifications'}), _mail_switches_need_mail,
                 changes=(('notification_config', 'email', 'enabled'), ('notification_config', 'email', 'default'))),
    SettingsRule('sign_up_and_codes_need_mail', frozenset({'email', 'security'}), _sign_up_and_codes_need_mail),
)


def rules_for(steps):
    return tuple(rule for rule in RULES if rule.steps & frozenset(steps))


def keys_changed_by_rules(steps):
    """The keys of other steps, and its own, that a save of ``steps`` may change through a rule."""
    return tuple(dict.fromkeys(key for rule in rules_for(steps) for key in rule.changes))


def run_rules(row, context):
    """What the rules of ``context.steps`` say about ``row``, which they only read."""
    outcome = Outcome()
    for rule in rules_for(context.steps):
        found = Outcome()
        rule.run(row, context, found)
        undeclared = set(found.changes) - set(rule.changes)
        if undeclared:
            raise ValueError(f'The settings rule {rule.name} changes keys it does not declare: {sorted(undeclared)}')
        outcome.changes.update(found.changes)
        outcome.refusals.extend(found.refusals)
    return outcome


EVERY_STEP = frozenset(SETUP_STEP_SLUGS)


def password_guarded(row):
    """The settings whose change needs the current password: the mail connection, "Forgot password?"
    and the stored sign-in secrets. It holds for every address that saves, not for certain steps."""
    signin = normalize_signin_config(_dict(row.extra_config).get('signin'))
    return (
        email_config_fingerprint(normalize_email_config(_dict(row.email_config))),
        normalize_auth_config(_dict(row.auth_config))['forgot_password_enabled'],
        *(signin[provider][SECRET_KEYS[provider]] for provider in PROVIDERS),
    )
