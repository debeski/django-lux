"""System checks for the pages a project marks with ``dlux.inplace.inplace_page``.

A page's script file runs once until the next page load. One that waits for the load of the
page to set itself up stays silent on a page that is reached in place.
"""
import re
from pathlib import Path

from django.contrib.staticfiles import finders
from django.core.checks import Tags, Warning, register
from django.template import TemplateDoesNotExist, TemplateSyntaxError
from django.template.loader import get_template

from .inplace import COMMENTS, TEMPLATE_ROOTS, is_enabled, marked_pages, marked_template

SCRIPT = re.compile(r'<script\b([^>]*)>(.*?)</script>', re.S | re.I)
PARTS = re.compile(r'{%\s*(?:extends|include|include_once|include_if_exists)\s+[\'"]([^\'"]+)[\'"]')
STATIC = re.compile(r'{%\s*(?:dlux_)?static\s+[\'"]([^\'"]+)[\'"]')
DATA_TYPE = re.compile(r'\btype\s*=\s*[\'"](?!(?:text|application)/javascript|module)[^\'"]+[\'"]', re.I)
WAITS = re.compile(r"""DOMContentLoaded|DluxDom\s*\.\s*ready\s*\(|\bwindow\.onload\b
    |(?:\bwindow\s*\.\s*|(?<![\w$.]))addEventListener\(\s*['"]load['"]
    |(?:\$|\bjQuery)\(\s*document\s*\)\s*\.\s*(?:ready\b|on\(\s*['"]ready['"])
    |(?<![\w$.])(?:\$|jQuery)\(\s*(?:async\s+)?(?:function\b|\(\s*\)\s*=>)""", re.X)
READY = re.compile(r'DluxDom\s*\.\s*(?:component|onAdded)\s*\(|dlux:page-content-loaded|\bMutationObserver\b')


def _project_scripts(name, seen):
    """``(template, attributes, body)`` of the scripts in ``name`` and what it extends or includes, without DjangoLux's own."""
    if name in seen:
        return
    seen.add(name)
    try:
        template = get_template(name).template
    except (TemplateDoesNotExist, TemplateSyntaxError):
        return
    if any(Path(template.origin.name).resolve().is_relative_to(root) for root in TEMPLATE_ROOTS):
        return
    source = COMMENTS.sub('', template.source)
    for attributes, body in SCRIPT.findall(source):
        if not DATA_TYPE.search(attributes):
            yield name, attributes, body
    for part in PARTS.findall(source):
        yield from _project_scripts(part, seen)


def _problem(file):
    """What keeps the script file from working on a page reached or left in place, as ``(id, words, hint)``."""
    path = finders.find(file)
    if not path:
        return None
    source = Path(path).read_text(encoding='utf-8', errors='replace')
    source = re.sub(r'/\*.*?\*/|(?m:^\s*//.*$)', '', source, flags=re.S)
    if WAITS.search(source) and not READY.search(source):
        return ('dlux.W501', 'sets itself up when the page loads, so it stays silent when the page is reached in place',
                'Start it with DluxDom.component(selector, start).')
    if 'beforeunload' in source and 'dlux:page-leave' not in source:
        return ('dlux.W504', 'asks before the page is left with beforeunload, which does not come when the page is left in place',
                "Cancel the event 'dlux:page-leave' while something is unsaved; the page is then left with a load, which asks.")
    return None


@register(Tags.urls)
def check_marked_pages(app_configs=None, **kwargs):
    messages = []
    templates = sorted({marked_template(view) for _address, view in marked_pages()})
    if templates and not is_enabled():
        messages.append(Warning(
            "Pages are marked with inplace_page, and in-place navigation is off.",
            hint="A project with scripts in custom_head.html or custom_scripts.html sets "
                 "DLUX_INPLACE_NAVIGATION = True once they are ready.",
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
