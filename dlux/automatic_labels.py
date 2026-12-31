"""Second labels that DjangoLux adds by itself, for fields on "Automatic".

Only what a word list knows for certain, and never in place of a person's text, an emptied one included.
Contract: docs/second-labels.md, "Automatic".
"""
from collections import Counter

from django.db import router, transaction

from .second_labels import (
    _KEYS_AT_ONCE, AUTOMATIC, FOR_CORRECTION, TURNED, _by_owner, _correct, _key, _letters, _now, _table, _type, asleep, counts, digest, fields_on,
    fits, forget_read, language_in_words, language_names, original_language, owner, site_words, surely_in, told,
)
from .translations import get_current_language_code, get_strings
from .translations.words import sure_texts
from .utils.activity_log import log_user_action
from .utils.users import visible_rows

#: The preview looks at so many records, and shows so many examples and unknown texts.
MOST_LOOKED_AT, SHOWN = 100_000, 20


class _Known:
    """What the word lists of ``settings``, ``{name: setting}``, know. Each text is looked up once."""

    def __init__(self, settings):
        self.settings, self.languages, self.own, self._found = settings, list(language_names()), site_words(), {}

    def texts(self, name, original):
        """``(source, {language: text})`` for an ``original`` of the field ``name``. One without a letter has none, whatever the lists say."""
        if not _letters(original):
            return '', {}
        if (name, original) not in self._found:
            if len(self._found) > 50_000:
                self._found.clear()
            self._found[name, original] = sure_texts(
                original, self.languages, self.settings[name].get('lists'), self.own, self._sources(name, original))
        return self._found[name, original]

    def _sources(self, name, original):
        main = self.settings[name]['main']
        if self.turned(name, original):
            return told(original, main, self.languages)[1]
        surely = main or surely_in(original, self.languages)
        return [surely] if surely else ()

    def turned(self, name, original):
        """Is an ``original`` of the field ``name`` in another language than the main one?"""
        return told(original, self.settings[name]['main'], self.languages)[0] == TURNED


def _renew(holder, originals, known, store=True, new=False, lacking=None):
    """Bring the automatic texts of records in line with ``originals``, ``{(key, name): original}`` of the table ``holder``.

    A known text is added, or put in place of another automatic one; one whose original changed goes where nothing is known.
    Returns ``{(key, name): 'person', 'there', 'unknown' or 'changed'}``. ``new``: the records have no texts yet.
    ``lacking``, a Counter, gets how many have no text in their main language: ``filled`` get one here, ``marked`` stay without.
    """
    where, rows = {'content_type': _type(holder)}, {}
    table = _table().objects.filter(**where)
    if not new:
        there = table.filter(object_id__in={key for key, _name in originals}, field_name__in={name for _key, name in originals})
        for row in there.values('text', 'by_person', *FOR_CORRECTION):
            if (row['object_id'], row['field_name']) in originals:
                rows.setdefault((row['object_id'], row['field_name']), {})[row['language']] = row
    said, more, others, gone, stay = {}, [], {}, [], []
    for (key, name), original in originals.items():
        source, texts = known.texts(name, original)
        its, main = rows.get((key, name), {}), known.settings[name]['main']
        stay += its.values()
        its = {language: row for language, row in its.items() if not asleep(main, language, original)}
        said[key, name] = 'person' if any(row['by_person'] for row in its.values()) else 'there' if its else 'unknown'
        for language, text in texts.items():
            row, now = its.get(language), {'text': text, 'original_digest': digest(original), 'original_language': source}
            if row is None:
                more.append(_table()(**where, object_id=key, field_name=name, language=language, by_person=False, **now))
            elif not row['by_person'] and (row['text'] != text or not fits(row['original_digest'], original)):
                others.setdefault(tuple(now.items()), []).append(row['pk'])
            else:
                continue
            said[key, name] = 'changed'
        for language, row in its.items():
            if not row['by_person'] and language not in texts and not fits(row['original_digest'], original):
                gone.append(row['pk'])
                said[key, name] = 'unknown' if said[key, name] == 'there' else said[key, name]
        if lacking is not None and known.turned(name, original):
            row = its.get(main)
            if not (row and row['text'] and fits(row['original_digest'], original)):
                lacking['filled' if main in texts and not (row and row['by_person']) else 'marked'] += 1
    if store:
        # Asked again with the write: a person may have been there meanwhile.
        automatic = table.filter(by_person=False)
        _table().objects.bulk_create(more, ignore_conflicts=True)
        for now, keys in others.items():
            automatic.filter(pk__in=keys).update(**dict(now), outdated=False, updated_at=_now())
        if gone:
            automatic.filter(pk__in=gone).delete()
        written = {*gone, *(key for keys in others.values() for key in keys)}
        _correct((row for row in stay if row['pk'] not in written), lambda key, name: originals[key, name], holder)
        if more or written:
            forget_read()
    return said


def renew_record(record, settings, new=False):
    """The automatic texts of a ``record`` that was just saved; ``settings`` are those of its fields on Automatic."""
    known = _Known(settings)
    for (holder, key), names in _by_owner(type(record), settings).items():
        key = _key(holder, getattr(record, key))
        _renew(holder, {(key, name): str(getattr(record, name) or '') for name in names}, known, new=new)


def is_known(model, name, original, language):
    """Do the word lists of the field ``name`` of ``model`` have one text in ``language`` for ``original``?"""
    return language in _Known(fields_on(model)).texts(name, str(original or ''))[1]


def go_through(model, name, setting, store=False, most=None, progress=None, user=None):
    """Look at every record of ``model``, the trash too, and with ``store`` give it the texts that are known for its field ``name``.

    ``{'records', 'person', 'there', 'unknown', 'changed', 'turned', 'filled', 'marked', 'examples', 'texts', 'more'}``. ``turned``: the original
    is not in the main language of the field; of those without a text in it ``filled`` get one and ``marked`` do not. ``examples``: ``[(original, text), …]``,
    ``texts``: the unknown ones, the most frequent first, as ``[(text, how often), …]``; ``more``: there are more than ``most`` records.
    Both name texts only of records that ``user`` may see, where one is given. The numbers count all.
    """
    known, counted, unknown, examples, lacking = _Known({name: setting}), Counter(), Counter(), {}, Counter()
    rows = getattr(model, 'all_objects', model._base_manager).order_by('pk')
    total = rows.count() if progress else 0
    last, looked_at, more = None, 0, False
    while True:
        if most and looked_at >= most:
            more = rows.filter(pk__gt=last).exists()
            break
        page = list((rows if last is None else rows.filter(pk__gt=last)).values_list('pk', name)[:_KEYS_AT_ONCE])
        if not page:
            break
        last, looked_at = page[-1][0], looked_at + len(page)
        originals = {(str(pk), name): text for pk, text in page if _letters(text)}
        with transaction.atomic(using=router.db_for_write(_table())):
            said = _renew(model, originals, known, store=store, lacking=lacking)
        counted['turned'] += sum(known.turned(name, text) for text in originals.values())
        if store and (changed := [key for (key, _name), what in said.items() if what == 'changed']):
            # Who saved after the page was read has another original now, and maybe lost the text for it to the earlier one.
            now = {(str(pk), name): text or '' for pk, text in rows.filter(pk__in=changed).values_list('pk', name)}
            if other := {place: text for place, text in now.items() if text != originals[place]}:
                with transaction.atomic(using=router.db_for_write(_table())):
                    _renew(model, other, known)
        named = {place for place, what in said.items() if what in ('unknown', 'changed')}
        if user is not None and named:
            seen = visible_rows(user, model).filter(pk__in=[pk for pk, _text in page if (str(pk), name) in named]).order_by()
            named = {(str(pk), name) for pk in seen.values_list('pk', flat=True)}
        for place, what in said.items():
            counted[what] += 1
            if place not in named:
                continue
            if what == 'unknown' and not store:
                unknown[' '.join(originals[place].split())] += 1
            elif what == 'changed' and len(examples) < SHOWN:
                examples.setdefault(originals[place], next(iter(known.texts(name, originals[place])[1].values())))
        if progress:
            progress(100 * looked_at / max(total, looked_at))
    return {
        'records': sum(counted[what] for what in ('person', 'there', 'unknown', 'changed')),
        **{what: counted[what] for what in ('person', 'there', 'unknown', 'changed', 'turned')}, **{what: lacking[what] for what in ('filled', 'marked')},
        'examples': list(examples.items()), 'texts': unknown.most_common(SHOWN), 'more': more}


def preview(model, name, user=None):
    """What ``fill()`` would do with the first records of ``model``, and the language that each unknown text is in, for ``user`` to read."""
    setting, languages = automatic_setting(model, name), list(language_names())
    if setting is None:
        return None
    found = go_through(model, name, setting, most=MOST_LOOKED_AT, user=user)
    page, main = get_current_language_code(), setting['main']
    found['texts'] = [(text, often, not main and surely_in(text, languages) or original_language(text, page, main)) for text, often in found['texts']]
    return {**found, 'language': main and language_in_words(main, get_strings())}


def automatic_setting(model, name):
    """The setting of the field ``name``, one that ``model`` itself holds, while it is on Automatic. Else None."""
    setting = fields_on(model).get(name)
    return setting if setting and setting['mode'] == AUTOMATIC and owner(model, name)[0] is model else None


def fill(request, model, name, progress=None):
    """Give every record of ``model`` the texts that are known for its field ``name``; what ``_logged()`` says."""
    setting = automatic_setting(model, name)
    filled = go_through(model, name, setting, store=True, progress=progress)['changed'] if setting else 0
    return _logged(request, 'SECOND_LABELS_FILLED', model, name, filled)


def take_away(request, model, name):
    """Delete the automatic texts of the field ``name`` of ``model``, and none of a person; what ``_logged()`` says."""
    using = router.db_for_write(_table())
    rows = _table().objects.filter(content_type=_type(model), field_name=name, by_person=False)
    # Without a signal for each row, which nobody waits for: nothing hangs on a text, and the log gets one entry.
    taken = rows._raw_delete(using)
    forget_read()
    return _logged(request, 'SECOND_LABELS_TAKEN', model, name, taken)


def _logged(request, action, model, name, count):
    """``{'count', 'numbers'}``: how many records it reached, and how many texts the field has now."""
    if count:
        # The number stands under the field, so whatever hides the field hides it.
        log_user_action(request, action, model_name=str(model._meta.verbose_name), model_key=model._meta.label_lower, details={name: count})
    return {'count': count, 'numbers': counts().get((model._meta.label_lower, name), {})}
