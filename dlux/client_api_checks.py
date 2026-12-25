"""System checks for what a project says about linked apps (``docs/client-apps.md``)."""

from django.apps import apps
from django.conf import settings
from django.core.checks import Error, Warning, register
from django.db import models
from django.urls import get_resolver

from . import client_api
from .client_api import SIGNED_IN, abilities, mark_of


def _marks(patterns):
    """The marks of every view the site has an address for."""
    for pattern in patterns:
        if hasattr(pattern, 'url_patterns'):
            yield from _marks(pattern.url_patterns)
        elif mark := mark_of(pattern.callback):
            yield mark


@register()
def check_abilities(app_configs=None, **kwargs):
    found, problems = client_api._declared()
    messages = [
        Error(problem, hint="Until this is fixed, no app is given the abilities of this file.", id="dlux.E301")
        for problem in problems
    ]
    try:
        marks = list(_marks(get_resolver().url_patterns))
    except Exception:
        # Django's own URL checks report this one.
        return messages
    unknown = {name for mark in marks if mark.needs != SIGNED_IN for name in mark.needs if name not in found}
    messages += [
        Error(
            f"client_api(needs={name!r}): no app_abilities.py declares this ability, so the view refuses everybody.",
            id="dlux.E302",
        ) for name in sorted(unknown)
    ]
    return messages


@register()
def check_ability_texts(app_configs=None, **kwargs):
    from .translations import get_strings

    missing = []
    for language in dict(getattr(settings, 'LANGUAGES', ())) if abilities() else ():
        if language not in ('ar', 'en'):
            continue
        strings = get_strings(language)
        missing += [f'{ability.text_key} ({language})' for ability in abilities().values() if not strings.get(ability.text_key)]
    return [
        Warning(
            f"Abilities without a text: {', '.join(missing)}. People would read the bare name when they allow an app.",
            hint="Add each to the app's translations.py as a phrase with a verb, such as 'See your files'.",
            id="dlux.W303",
        )
    ] if missing else []


@register()
def check_links_to_devices(app_configs=None, **kwargs):
    """A device is signed out by deleting its row. Whatever points at it must go along without a question."""
    from .models.client_apps import relations_to

    messages, looked_at = [], [apps.get_model('dlux', 'LinkedDevice')]
    for target in looked_at:
        for relation in relations_to(target):
            field = relation.field
            if field.many_to_many or field.null or relation.on_delete is not models.CASCADE:
                messages.append(Error(
                    f"{field.model._meta.label}.{field.name} points at {target._meta.label}, whose rows are deleted when "
                    "a device is signed out.",
                    hint="Only a row that means nothing without the device may point at it, with a required "
                         "ForeignKey(on_delete=CASCADE). A sale or a count keeps the device's name as text: "
                         "CASCADE would delete it.",
                    obj=field.model, id="dlux.E304",
                ))
            elif relation.related_model not in looked_at:
                looked_at.append(relation.related_model)
    return messages
