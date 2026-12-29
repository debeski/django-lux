"""Whether a script keeps working on a page that is reached and left without a page load.

A script file runs once until the next page load. One that waits for that load, or that looks
for its elements as it runs, does nothing the second time its page is shown. ``keeps_working()``
says yes only when the file shows how it copes; ``dlux.inplace`` and the checks ask it.
"""
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.contrib.staticfiles import finders

OWN_FILES = Path(__file__).resolve().parent / 'static'

COMMENTS = re.compile(r'<!--.*?-->', re.S)
SCRIPT = re.compile(r'<script\b([^>]*)>(.*?)</script>', re.S | re.I)
SRC = re.compile(r'\bsrc\s*=\s*[\'"]([^\'"]*)[\'"]', re.I)
STYLE = re.compile(r'<style\b', re.I)
DATA_TYPE = re.compile(r'\btype\s*=\s*[\'"](?!(?:text|application)/javascript|module)[^\'"]+[\'"]', re.I)

CODE_COMMENTS = re.compile(r'/\*[\s\S]*?\*/|^[ \t]*//.*$', re.M)
WAITS = re.compile(r"""DOMContentLoaded|DluxDom\s*\.\s*ready\s*\(|\bwindow\.onload\b
    |(?:\bwindow\s*\.\s*|(?<![\w$.]))addEventListener\(\s*['"]load['"]
    |(?:\$|\bjQuery)\(\s*document\s*\)\s*\.\s*(?:ready\b|on\(\s*['"]ready['"])
    |(?<![\w$.])(?:\$|jQuery)\(\s*(?:async\s+)?(?:function\b|\(\s*\)\s*=>)""", re.X)
READY = re.compile(r'DluxDom\s*\.\s*(?:component|onAdded)\s*\(|dlux:page-content-loaded|\bMutationObserver\b')
LOOKS = re.compile(r'\bdocument\s*\.\s*(?:querySelector|getElement|forms\b)|(?<![\w$.])(?:\$|jQuery)\(')
# A hash that a static storage puts into the name.
HASHED = re.compile(r'\.[0-9a-f]{8,32}(?=\.\w+$)')
_paths = {}


def scripts_in(html):
    """``(src or None)`` of every script in the page that runs, in order."""
    found = []
    for attributes, _body in SCRIPT.findall(COMMENTS.sub('', html)):
        if not DATA_TYPE.search(attributes):
            src = SRC.search(attributes)
            found.append(src[1] if src else None)
    return found


def file_of(src):
    """The static file an address names, or ``None`` for any other address."""
    before = urlsplit(settings.STATIC_URL or '/static/').path
    path = unquote(urlsplit(src).path)
    return path[len(before):] if path.startswith(before) else None


def _found(name):
    if name not in _paths:
        path = finders.find(name) or finders.find(HASHED.sub('', name))
        if not path:
            return None  # Not kept: a project under development may add it.
        _paths[name] = Path(path)
    return _paths[name]


@lru_cache(maxsize=512)
def _source(path, _changed):
    return CODE_COMMENTS.sub('', path.read_text(encoding='utf-8', errors='replace'))


def _code(name):
    """``(path, source without comments)``, or ``(None, None)`` for a file that is not there."""
    path = _found(name)
    try:
        return (path, _source(path, path.stat().st_mtime_ns)) if path else (None, None)
    except OSError:
        _paths.pop(name, None)
        return None, None


def stays_silent(name):
    """Whether the file sets itself up only when a page loads."""
    _path, source = _code(name)
    return bool(source and WAITS.search(source) and not READY.search(source))


def asks_only_at_load(name):
    """Whether the file guards unsaved work with ``beforeunload`` alone."""
    _path, source = _code(name)
    return bool(source and 'beforeunload' in source and 'dlux:page-leave' not in source)


def keeps_working(name):
    """Whether the file surely works on a page reached in place; not sure is no."""
    path, source = _code(name)
    if path is None:
        return False
    if path.is_relative_to(OWN_FILES):
        return True
    if asks_only_at_load(name):
        return False
    return bool(READY.search(source)) or not (WAITS.search(source) or LOOKS.search(source))
