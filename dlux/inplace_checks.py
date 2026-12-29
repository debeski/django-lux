"""System checks for the pages a project marks with ``dlux.inplace.inplace_page``.

A page's script file runs once until the next page load. One that waits for the load of the
page to set itself up stays silent on a page that is reached in place.
"""
import re
from pathlib import Path

from django.core.checks import Tags, Warning, register
from django.template import TemplateDoesNotExist, TemplateSyntaxError
from django.template.loader import get_template

from .inplace import marked_template, mode, ready_pages
from .inplace_scripts import DATA_TYPE, SCRIPT, asks_only_at_load, keeps_working, stays_silent

PARTS = re.compile(r'{%\s*(?:extends|include|include_once|include_if_exists)\s+[\'"]([^\'"]+)[\'"]')
# By whatever tag a project names its files.
STATIC = re.compile(r'{%\s*\w+\s+[\'"]([^\'"]+\.m?js)[\'"]')
TEMPLATE_ROOT = Path(__file__).resolve().parent / 'templates'
COMMENTS = re.compile(r'{#.*?#}|{%\s*comment\b.*?%}.*?{%\s*endcomment\s*%}|<!--.*?-->', re.S)
# What a project adds to every page.
PROJECT_INCLUDES = ('dlux/includes/custom_head.html', 'dlux/includes/custom_scripts.html')


def _project_scripts(name, seen):
    """``(template, attributes, body)`` of the scripts in ``name`` and what it extends or includes, without DjangoLux's own."""
    if name in seen:
        return
    seen.add(name)
    try:
        template = get_template(name).template
    except (TemplateDoesNotExist, TemplateSyntaxError):
        return
    if Path(template.origin.name).resolve().is_relative_to(TEMPLATE_ROOT):
        return
    source = COMMENTS.sub('', template.source)
    for attributes, body in SCRIPT.findall(source):
        if not DATA_TYPE.search(attributes):
            yield name, attributes, body
    for part in PARTS.findall(source):
        yield from _project_scripts(part, seen)


def _problem(file):
    """What keeps the script file from working on a page reached or left in place, as ``(id, words, hint)``."""
    if stays_silent(file):
        return ('dlux.W501', 'sets itself up when the page loads, so it stays silent when the page is reached in place',
                'Start it with DluxDom.component(selector, start).')
    if asks_only_at_load(file):
        return ('dlux.W504', 'asks before the page is left with beforeunload, which does not come when the page is left in place',
                "Cancel the event 'dlux:page-leave' while something is unsaved; the page is then left with a load, which asks.")
    return None


def doubtful_scripts():
    """What the project adds to every page and that may need a page load: script files, and templates with an inline one."""
    found = []
    for include in PROJECT_INCLUDES:
        for name, attributes, body in _project_scripts(include, set()):
            file = STATIC.search(attributes)
            if file and not keeps_working(file[1]):
                found.append(file[1])
            elif not file:
                found.append(f'the script in {name}')
    return list(dict.fromkeys(found))


@register(Tags.urls)
def check_marked_pages(app_configs=None, **kwargs):
    messages = []
    templates = sorted({marked_template(view) for _address, view in ready_pages()})
    if templates and mode() == 'off':
        messages.append(Warning(
            "Pages are marked with inplace_page, and in-place navigation is off.",
            hint="Choose Automatic or On in System Settings > Components, or remove DLUX_INPLACE_NAVIGATION = False.",
            id="dlux.W503"))
    reported = set()
    for page in templates:
        for name, attributes, body in _project_scripts(page, set()):
            file = STATIC.search(attributes)
            problem = file and file[1] not in reported and _problem(file[1])
            if problem:
                reported.add(file[1])
                number, words, hint = problem
                messages.append(Warning(
                    f"{file[1]} {words}. {name} brings it to {page}, which is marked with inplace_page.",
                    hint=hint, id=number))
            elif not re.search(r'\bsrc\s*=', attributes) and body.strip() and (name, 'inline') not in reported:
                reported.add((name, 'inline'))
                messages.append(Warning(
                    f"{name} holds an inline script, so {page} is never shown in place.",
                    hint="Move the script to a file.", id="dlux.W502"))
    return messages
