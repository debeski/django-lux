"""Second labels in a form: which inputs take one, what they carry to the browser, and what comes back.

Every ModelForm has it, through ``dlux.patches``. An input that takes one carries
``data-dlux-second-labels``, for ``helpers/second_label/js/main.js``; a text that somebody gave comes back
as ``<input>--second-<language>`` and is stored by the record's ``save()``. Contract: docs/second-labels.md.
"""
import json

from django import forms
from django.core.exceptions import ValidationError
from django.forms.models import BaseModelForm

from ..automatic_labels import is_known
from ..middleware import get_current_user
from ..second_labels import (
    AUTOMATIC, RIGHT, TURNED, asleep, digest, exchanged, fields_on, fits, hand_over, language_in_words, language_names, language_of,
    languages_kept, longest,
    site_languages, stored, surely_in, tidy, told,
)
from ..translations import get_strings
from ..utils.authorization import hidden_fields

MARK = 'data-dlux-second-labels'


def _record_of(form, name):
    """The record that holds the field ``name``: the form's own, or the one that ``dlux_second_records`` of the form names,
    ``{name: attribute of its record}``."""
    beside = getattr(form, 'dlux_second_records', None) or {}
    return getattr(form.instance, beside[name], None) if name in beside else form.instance


def _settings_of(form):
    """``{name: setting}``: the fields of the form's record that can have a second text and that the signed-in person sees."""
    if not isinstance(form, BaseModelForm) or getattr(form, 'dlux_second_labels', None) is False or getattr(form, 'instance', None) is None:
        return {}
    found = form.__dict__.get('_dlux_second_settings')
    if found is None:
        user, found = get_current_user(), {}
        if user is not None and user.is_authenticated and len(language_names()) > 1:
            model, beside = type(form.instance), getattr(form, 'dlux_second_records', None) or ()
            places = [(name, model) for name in fields_on(model)] + [
                (name, type(record)) for name in beside if (record := _record_of(form, name)) is not None]
            found = {name: setting for name, holder in places
                     if (setting := fields_on(holder).get(name)) and name not in hidden_fields(user, holder)}
        form._dlux_second_settings = found
    return found


def takes_second(form, name, widget=None, attrs=None):
    """Does the input of ``name`` take a second text? Asked when it is drawn, and again when a text comes back.

    ``attrs`` are those that only its drawing gives it.
    """
    if name not in _settings_of(form) or name not in form.fields:
        return False
    field, options = form.fields[name], form._meta
    of_the_form = options.fields is None or name in options.fields or name in (getattr(form, 'dlux_second_records', None) or ())
    if field.disabled or not of_the_form or name in (options.exclude or ()):
        return False
    widget = widget or field.widget
    attrs = {**widget.attrs, **(attrs or {})}
    if not isinstance(widget, (forms.TextInput, forms.Textarea)) or getattr(widget, 'input_type', 'text') != 'text' or attrs.get(MARK) == 'off':
        return False
    if any(attrs.get(state, False) not in (False, None) for state in ('readonly', 'disabled')):
        return False
    # The project has an input of its own for the other language.
    codes = [code.replace('-', '_') for code in language_names()]
    return not any(f'{name}{join}{code}' in form.fields for join in ('_', '__') for code in codes)


def given_texts(form, name):
    """``{language: text}`` that came with the form for ``name``. An original without a letter has none."""
    if not form.is_bound or not takes_second(form, name) or not language_of(form[name].data, 'en'):
        return {}
    start, model, main = f'{form.add_prefix(name)}--second-', type(_record_of(form, name)), _settings_of(form)[name]['main']
    given = {language: tidy(model, name, form.data[start + language]) for language in language_names() if start + language in form.data}
    # Beside an original in the main language there is none to take out: one that is kept shows nowhere.
    return {language: text for language, text in given.items() if text or not asleep(main, language, form[name].data)}


def _written_for(form, name, language):
    """The original that a text was given for, where the field was changed after it: ``<input>--second-<language>-of``. Else None."""
    text = form.data.get(f'{form.add_prefix(name)}--second-{language}-of')
    return None if text is None or fits(digest(text), form[name].data) else text


def _refused(form, name, given):
    """The language of ``given`` in which no text is taken: the main one where the original is in it. Without a main language the
    original's own, unless a text is there already and can be changed."""
    if main := _settings_of(form)[name]['main']:
        return main if given.get(main) and asleep(main, main, form[name].data) else ''
    language = surely_in(form[name].data, language_names())
    if not given.get(language):
        return ''
    return '' if stored(get_current_user(), [_record_of(form, name)], [name], language) else language


def _changed(old, new):
    return bool(old) and not fits(digest(old), new)


def _changed_places(old, new, given):
    """Did only the places change: is the earlier original ``old`` among the texts ``given`` beside ``new``?"""
    return _changed(old, new) and any(text and fits(digest(text), old) for text in given)


def _originals(form):
    """What a saved record holds in its fields with a main language, before the form puts in what came."""
    records = {name: _record_of(form, name) for name, setting in _settings_of(form).items() if setting['main']}
    return {name: getattr(record, name) for name, record in records.items()
            # A new record may have a key already, and holds what the model or the view put in.
            if record is not None and record.pk is not None and not record._state.adding and takes_second(form, name)}


def _look_after_earlier(form, originals, given):
    """The earlier ``originals``: a text beside one stays right where it only went to another language, and one that was in the main
    language is kept as a text where another took its place, so that one press brings it back. Not where Automatic knows the text for the new one."""
    languages = language_names()
    for name, old in originals.items():
        record, main, new = _record_of(form, name), _settings_of(form)[name]['main'], form.cleaned_data.get(name)
        if _changed_places(old, new, [text for (its, _language), text in given.items() if its == name]):
            exchanged(record, name, old)
        if (name, main) in given or told(old, main, languages)[0] != RIGHT or told(new, main, languages)[0] != TURNED:
            continue
        there = stored(get_current_user(), [record], [name], main).get((0, name, main))
        added = _settings_of(form)[name]['mode'] == AUTOMATIC and not (there and there['by_person']) and is_known(type(record), name, new, main)
        if not added and not (there and there['text'] and fits(there['original_digest'], new)):
            hand_over(record, name, main, old, old)


def take_texts(form, originals):
    """Hand what came with the valid ``form`` to its record. ``originals``: see ``_originals()``."""
    given, languages = {}, language_names()
    for name in _settings_of(form):
        texts = given_texts(form, name)
        refused = _refused(form, name, texts)
        rules = forms.CharField(required=False, max_length=longest(type(_record_of(form, name)), name))
        for language, text in texts.items():
            if language == refused:
                form.add_error(name, get_strings()['second_label_own_language'].format(language=language_in_words(language, get_strings())))
                continue
            try:
                given[name, language] = rules.clean(text)
            except ValidationError as error:
                form.add_error(name, [f'{languages[language]}: {message}' for message in error.messages])
    if not form.errors:
        _look_after_earlier(form, originals, given)
        for (name, language), text in given.items():
            hand_over(_record_of(form, name), name, language, text, _written_for(form, name, language))


def mark(bound, attrs, widget):
    """Add to ``attrs``, of one drawing of the field ``bound``, how it takes a second text and which are there."""
    form, name = bound.form, bound.name
    if MARK in attrs or not takes_second(form, name, widget, attrs):
        return
    texts = {language: {'stored': True, 'text': row['text'], 'by_person': row['by_person'], **_stands(bound, row['original_digest'])}
             for (its, language), row in _stored_for(form, name).items() if its == name}
    # What somebody just gave goes before what is stored: the form came back with an error.
    for language, text in given_texts(form, name).items():
        original = _written_for(form, name, language)
        texts[language] = {
            'stored': language in texts, 'text': text, 'by_person': True, 'fits': original is None, 'touched': True,
            **({} if original is None else {'of': original})}
    mode, main, record = _settings_of(form)[name]['mode'], _settings_of(form)[name]['main'], _record_of(form, name)
    new = mode == AUTOMATIC and record._state.adding
    if new and not texts and not main:
        return  # Nothing shows before the record is there.
    more = {}
    if main:
        more = {**_earlier(bound, main, texts), **({'new': True} if new else {})}
    strings = get_strings()
    languages = {code: {'name': language['name'], 'said': language_in_words(code, strings), 'dir': language['dir']}
                 for code, language in site_languages().items()}
    attrs[MARK] = json.dumps({
        'mode': mode, 'model': record._meta.label_lower, 'field': name, 'longest': longest(type(record), name), 'languages': languages,
        'main': main, 'texts': texts, **more}, ensure_ascii=False)


def _earlier(bound, main, texts):
    """In a form that came back: ``{'was': the original of the record}`` where that is in the ``main`` language and what was typed is not.
    Sets ``texts`` right, where the original only changed places with one of them."""
    if not bound.form.is_bound or not (old := bound.initial):
        return {}
    if _changed_places(old, bound.value(), [one['text'] for one in texts.values() if one.get('touched')]):
        its = {language: one['text'] for language, one in texts.items() if one.get('of') == str(old) and not one.get('touched')}
        for language in languages_kept(bound.value(), main, its):
            texts[language].update(fits=True)
            del texts[language]['of']
    if told(old, main, language_names())[0] != RIGHT or not _changed(old, bound.value()):
        return {}
    if main in texts and not texts[main]['fits'] and not texts[main].get('touched'):
        del texts[main]  # Kept from an original before this one.
    return {'was': str(old)}


def _stands(bound, made):
    """Does a stored text with the digest ``made`` fit what the input is drawn with? In a refused form that is another original than the record's;
    ``of`` is the one the form started with, where the text belongs to that."""
    if fits(made, bound.value()):
        return {'fits': True}
    return {'fits': False, **({'of': str(bound.initial or '')} if fits(made, bound.initial) else {})}


def _stored_for(form, name):
    """``{(name, language): row}`` of the record that holds ``name``. The rows of a formset are read together."""
    if (record := _record_of(form, name)) is not form.instance:
        return {(its, language): row for (_place, its, language), row in stored(get_current_user(), [record], [name]).items()}
    if form.instance.pk is None:
        return {}
    if '_dlux_second_rows' not in form.__dict__:
        formset = getattr(form, '_dlux_formset', None)
        together = {id(one): one for one in (form, *(formset.initial_forms if formset is not None else ()))}
        for one in together.values():
            one._dlux_second_rows = {}
        there = [one for one in together.values() if one.instance.pk is not None and type(one.instance) is type(form.instance)]
        for (place, name, language), row in stored(get_current_user(), [one.instance for one in there]).items():
            there[place]._dlux_second_rows[name, language] = row
    return form._dlux_second_rows


# --- the patches of dlux.patches ------------------------------------------------

def patch_forms():
    """Once, from ``apply_scoped_patches()``."""
    from django.forms.boundfield import BoundField
    from django.forms.formsets import BaseFormSet

    if getattr(BoundField.build_widget_attrs, '_dlux_second_labels', False):
        return
    build_widget_attrs, has_changed = BoundField.build_widget_attrs, BoundField._has_changed
    post_clean, construct_form = BaseModelForm._post_clean, BaseFormSet._construct_form

    def _build_widget_attrs(self, attrs, widget=None):
        attrs = build_widget_attrs(self, attrs, widget)
        mark(self, attrs, widget or self.field.widget)
        return attrs

    def _has_changed(self):
        # A formset stores no row in which nothing changed.
        return has_changed(self) or bool(given_texts(self.form, self.name))

    def _post_clean(self):
        originals = _originals(self)
        post_clean(self)
        take_texts(self, originals)

    def _construct_form(self, i, **kwargs):
        form = construct_form(self, i, **kwargs)
        form._dlux_formset = self
        return form

    _build_widget_attrs._dlux_second_labels = True
    BoundField.build_widget_attrs, BoundField._has_changed = _build_widget_attrs, _has_changed
    BaseModelForm._post_clean, BaseFormSet._construct_form = _post_clean, _construct_form
