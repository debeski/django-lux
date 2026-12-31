"""What the pill under a field offers: a text for it in another language (docs/second-labels.md, "Suggestions").

The text that somebody types is private: it comes by POST, stays out of error reports, and nothing here logs it.
"""
from collections import Counter

from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_POST

from .. import second_labels
from ..search import _readable
from ..translations import get_current_language_code
from ..translations.words import likely_answer, sure_answer
from ..utils.authorization import hidden_fields, may_with_records
from ..utils.ratelimit import within_limit

MAX_LENGTH = 200
A_MINUTE = 60
# How many texts of other records are read for one answer, how many at once, and how many visible ones are enough.
READ, AT_ONCE, ENOUGH = 5000, 500, 20


def _of_other_records(user, model, name, language, text, sources):
    """What people wrote most often for the same original in records that ``user`` may see. Else the other way round: the original
    beside which most of them wrote ``text``."""
    if not may_with_records(user, model, 'view'):
        return ''
    link = second_labels.owner(model, name)[1]
    return _most_often(user, model, link, second_labels.written_for(model, name, language, text)) or _most_often(
        user, model, link, second_labels.written_as(model, name, sources, text), name, language)


def _most_often(user, model, link, written, original='', language=''):
    """The answer that most of ``written``, ``(record key, answer)``, give, of the newest that ``user`` may see. With ``original`` the
    answer is that field of the record, where it is in ``language`` and still what the digest in place of the answer was made of."""
    found = Counter()
    for at in range(0, READ, AT_ONCE):
        rows = list(written[at:at + AT_ONCE])
        keys = {model._meta.get_field(link).to_python(key) for key, _answer in rows}
        seen = {str(key): its for key, its in _readable(user, model).filter(**{f'{link}__in': keys}).values_list(link, original or link)} if keys else {}
        found.update(seen[key] if original else answer for key, answer in rows if key in seen and (not original or (
            second_labels.fits(answer, seen[key]) and second_labels.language_of(seen[key], language) == language)))
        if len(rows) < AT_ONCE or found.total() >= ENOUGH:
            break
    return found.most_common(1)[0][0] if found else ''


def _sources(text, language, main, languages):
    """The languages that ``text`` may be in, the likely one first. None where it takes no text in ``language``."""
    if not main:
        source = second_labels.language_of(text, get_current_language_code(), other_than=language)
        taken = source and language != second_labels.surely_in(text, languages)
        return [source, *(code for code in languages if code not in (source, language))] if taken else None
    how, its = second_labels.told(text, main, languages)
    if how == second_labels.UNSURE:
        its = [code for code in (main, *(code for code in languages if code != main)) if code != language]
    return None if language in its or not second_labels.language_of(text, main) else its


def suggestion(user, model, name, language, text):
    """A text in ``language`` for ``text``, typed into the field ``name`` of ``model``. '' where nothing is known, or ``user`` may not ask."""
    setting, languages = second_labels.fields_on(model).get(name), second_labels.language_names()
    # Everybody may write their own name and signature.
    of_a_person = model._meta.label_lower == 'dlux.profile' or second_labels.is_person_name(model, name)
    may_ask = setting and (of_a_person or may_with_records(user, model, 'add', 'change')) and name not in hidden_fields(user, model)
    if not may_ask or language not in languages or len(text) > MAX_LENGTH or '\0' in text or not (sources := _sources(text, language, setting['main'], languages)):
        return ''
    sure = sure_answer(text, sources, language, setting.get('lists'), second_labels.site_words())
    if setting['mode'] == second_labels.AUTOMATIC:
        # Of itself it asks nothing. Only a text that stands in the wrong language brings the pill there.
        turned = second_labels.told(text, setting['main'], languages)[0] == second_labels.TURNED
        return sure if turned and language == setting['main'] else ''
    if setting['mode'] != second_labels.SUGGEST:
        return ''
    return (_of_other_records(user, model, name, language, text, sources) or sure
            or ('' if second_labels.is_person_name(model, name) else likely_answer(text, sources, language)))


@sensitive_post_parameters('text')
@never_cache
@login_required
@require_POST
@sensitive_variables()
def suggest_second_label(request):
    """``{"text": …}`` for the posted ``model``, ``field``, ``language`` and ``text``. Every "no" is an empty text, without a reason."""
    given = {key: request.POST.get(key, '') for key in ('model', 'field', 'language', 'text')}
    text = ''
    try:
        model = apps.get_model(given['model'])
    except (LookupError, ValueError):
        model = None
    if model is not None and within_limit(f'second-label:{request.user.pk}', A_MINUTE):
        text = suggestion(request.user, model, given['field'], given['language'], given['text'].strip())
    # The same words again are no other language.
    return JsonResponse({'text': '' if text == given['text'].strip() else text})
