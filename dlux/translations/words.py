"""What a short text is in another language: the word lists, and the texts of the pages.

A project adds to them in the ``translations.py`` of its apps, beside ``DLUX_STRINGS``::

    DLUX_LABELS = [('Head Office', 'المقر الرئيسي'), {'en': 'Branch', 'ar': 'الفرع', 'fr': 'Agence'}]
    DLUX_LABEL_LISTS = {'towns': {'name': {'en': 'Towns', 'ar': 'المدن'}, 'labels': [('Tripoli', 'طرابلس')]}}

A pair is English and Arabic. ``DLUX_LABELS`` stands in the general list, before DjangoLux's own
(``dlux.translations.labels``). The site's own words, of the settings, come before them all. Contract: docs/second-labels.md, "Word lists".
"""
import logging
from collections import Counter
from functools import lru_cache
from importlib import import_module

from django.apps import apps

from ..lookup import normalize
from . import labels
from .runtime import _discover_and_merge_translations

logger = logging.getLogger('dlux')

GENERAL = 'general'


def _entries(raw):
    """``raw``, pairs or dicts by language, as dicts."""
    return [_words(one if isinstance(one, dict) else _pair(one)) for one in raw]


def _pair(one):
    if isinstance(one, str):  # Two letters would pass for a pair.
        raise TypeError('a word stands where a pair belongs')
    return dict(zip(('en', 'ar'), one, strict=True))


def _words(by_language):
    if not all(isinstance(text, str) for text in by_language.values() if text):
        raise TypeError('a text is expected for each language')
    return dict(by_language)


def _written(module):
    """``(key, list)``: what a project wrote, whatever its shape."""
    lists = getattr(module, 'DLUX_LABEL_LISTS', None) or {}
    yield from (lists if isinstance(lists, dict) else {'DLUX_LABEL_LISTS': lists}).items()
    if general := getattr(module, 'DLUX_LABELS', None):
        yield GENERAL, {'labels': general}


def _modules():
    """``(name, module)`` of each ``translations.py`` of the project, and last DjangoLux's own labels."""
    for app in apps.get_app_configs():
        if app.name != 'dlux':
            try:
                yield app.name, import_module(f'{app.name}.translations')
            except ImportError:
                continue
            except Exception as error:
                logger.warning('The word lists of %s were not read: %s', app.name, error)
    yield 'dlux', labels


@lru_cache(maxsize=1)
def _lists():
    """``{key: (names, layers)}``. Each of the ``layers`` is ``(entries, source or None for every one)``; the first that has a text answers."""
    found = {GENERAL: ({}, [])}
    project = {}
    for app, module in _modules():
        for key, one in _written(module):
            try:
                names, entries = _words(one.get('name') or {}), _entries(one.get('labels') or ())
            except (AttributeError, TypeError, ValueError) as error:
                logger.warning('The word list "%s" of %s was not read: %s', key, app, error)
                continue
            kept, layers = found.setdefault(key, ({}, []))
            for language, name in names.items():
                kept.setdefault(language, name)
            if app == 'dlux':
                layers.append((entries, None))
            elif key in project:
                project[key].extend(entries)
            else:
                project[key] = entries
                layers.append((entries, None))
    found[GENERAL][1].extend([
        (_entries(labels.ENGLISH_ONLY), 'en'), (_entries(pair for pairs in labels.LABELS.values() for pair in pairs), None)])
    return found


def word_lists(strings, language):
    """``[{'key', 'label'}]``: the lists that a field can ask, the general one first."""
    return [{'key': key, 'label': strings.get('second_label_list_general', 'General') if key == GENERAL else names.get(language) or names.get('en') or key}
            for key, (names, _layers) in _lists().items()]


@lru_cache(maxsize=None)
def _answers(key, source, target):
    """``{text: answer}`` of one list. '' where a layer gives a text two answers: that is none."""
    found = {}
    for entries, only_from in _lists().get(key, ({}, ()))[1]:
        for text, answer in _of_entries(entries, source, target).items() if only_from in (None, source) else ():
            found.setdefault(text, answer)
    return found


def _of_entries(entries, source, target):
    its = {}
    for entry in entries:
        if entry.get(source) and entry.get(target):
            its.setdefault(normalize(entry[source]), {}).setdefault(normalize(entry[target]), entry[target])
    return {text: next(iter(answers.values())) if len(answers) == 1 else '' for text, answers in its.items()}


def site_entries(own):
    """The site's own words, a text of ``tables_config.label_words``, as dicts by language."""
    codes, *lines = [line.split('\t') for line in own.split('\n')]
    return [dict(zip(codes, line)) for line in lines]


@lru_cache(maxsize=32)
def _site_answers(own, source, target):
    return _of_entries(site_entries(own), source, target)


def sure_answer(text, sources, target, lists=None, own=''):
    """The one answer that is known for ``text``, or '': from the site's ``own`` words, then from the word ``lists``.

    ``sources``: the languages it may be in, the likely one first.
    """
    text = normalize(text)
    for source in sources if own else ():
        if (answer := _site_answers(own, source, target).get(text)) is not None:
            return answer
    return next((answer for key in ((GENERAL,) if lists is None else lists) for source in sources
                 if (answer := _answers(key, source, target).get(text))), '')


def sure_texts(text, languages, lists=None, own='', sources=()):
    """``(source, {language: text})``: what is known without a doubt for ``text`` in the other ``languages``, whoever looks.

    ``sources``: the languages that it may be in, where that is known. With several of them only what all say counts.
    """
    said = {source: {target: answer for target in languages if target != source and (answer := sure_answer(text, [source], target, lists, own))}
            for source in sources or languages}
    said = {source: its for source, its in said.items() if its}
    found = {}
    for target in languages:
        answers = {normalize(answer): answer for its in said.values() if (answer := its.get(target))}
        if target not in said and target not in sources and len(answers) == 1 and normalize(text) not in answers:
            found[target] = next(iter(answers.values()))
    return next(iter(said), ''), found


@lru_cache(maxsize=None)
def _page_answers(source, target):
    tables, found = _discover_and_merge_translations(), {}
    own, other = tables.get(source) or {}, tables.get(target) or {}
    for key, text in own.items():
        if isinstance(text, str) and isinstance(answer := other.get(key), str) and answer:
            found.setdefault(normalize(text), Counter())[answer] += 1
    return {text: answers.most_common(1)[0][0] for text, answers in found.items()}


def likely_answer(text, sources, target):
    """What the pages of DjangoLux and of the project say most often for ``text``, or ''. Not sure: "Open" is a command there and a state elsewhere."""
    text = normalize(text)
    return next((answer for source in sources if (answer := _page_answers(source, target).get(text))), '')


def forget_words():
    """Read the lists again, for a test that changes them."""
    for cached in (_lists, _answers, _site_answers, _page_answers):
        cached.cache_clear()
