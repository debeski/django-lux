"""Deriving a ribbon from a FilterSet.

The point of the feature: a view that declares a `filterset_class` and nothing
else gets a correct band. Everything below is inference from what the FilterSet
already says, using the naming conventions dlux already relies on elsewhere —
`set_field_attrs` (dlux/utils/crud.py) reads the same `_gte`/`_lte` suffixes to
label a pair From/To, so the pairing here is that convention reused, not a
second one invented.
"""

from ..utils.word_search import (
    PARAMETER as MATCH_PARAMETER,
    SEARCH_NAMES,
    full_count,
    limit_text,
    match_of,
    one_row_per_record,
    searched_exactly,
)
from .spec import KIND_FIELD, KIND_RANGE, KIND_SEARCH, Ribbon, RibbonAction, RibbonField

# Filters that belong beside the search rather than behind the toggle, because
# every list that has them filters by them constantly.
PROMOTED_NAMES = ('year',)
# Both spellings occur: `date__gte` from a declared filter, `date_gte` from a
# hand-named one.
RANGE_SUFFIXES = (('__gte', '__lte'), ('_gte', '_lte'))
# Query parameters that control how the list is presented, not what it contains.
# Changing a page or a sort must not light up the Clear control — that contract
# was first fixed in the former `advanced_filter_helper` (v1.8.2 changelog) and is
# preserved across a Clear.
PRESENTATION_KEYS = ('page', 'per_page', 'sort', 'export_type', MATCH_PARAMETER)


def split_range_suffix(name):
    """('date__gte') -> ('date', 'from'); ('x') -> (None, None)."""
    for low, high in RANGE_SUFFIXES:
        if name.endswith(low):
            return name[: -len(low)], 'from'
        if name.endswith(high):
            return name[: -len(high)], 'to'
    return None, None


def _model_name(filterset):
    meta = getattr(filterset, '_meta', None)
    model = getattr(meta, 'model', None)
    return model.__name__.lower() if model is not None else ''


# django_filters generates a label from the lookup when a filter declares none.
# For a range that reads as a sentence ("Date joined is greater than or equal
# to"), and it is this marker when the field path cannot be resolved. Neither
# belongs on a ribbon control.
AUTO_LABEL_MARKER = '[invalid name]'


def _label_for(base, form, strings, model_name, fallback_field=None, allow_field_label=True):
    """Model-specific translation, then generic, then the filter namespace, then
    the field's own label.

    `filter_<name>` is in the chain because that is where dlux already keeps
    filter labels (`filter_year`, `filter_date`, `filter_all`), so a project
    that translated its filters for the old helper needs no new strings.
    """
    keys = (
        f'label_{model_name}_{base}' if model_name else None,
        f'label_{base}',
        f'filter_{base}',
    )
    for key in keys:
        if key and strings.get(key):
            return strings[key]
    if allow_field_label and fallback_field is not None:
        label = getattr(fallback_field, 'label', None)
        if label and str(label) != AUTO_LABEL_MARKER:
            return str(label)
    return base.replace('__', ' ').replace('_', ' ').strip().title()


def _pair_ranges(names, form, strings, model_name):
    """Collapse from/to siblings into one slot, keeping declaration order.

    A `_gte` with no matching `_lte` (or the reverse) stays a plain field — a
    half-range is a real filter, and dropping it would silently lose it.
    """
    bases = {}
    for name in names:
        base, direction = split_range_suffix(name)
        if base:
            bases.setdefault(base, {})[direction] = name

    slots = []
    consumed = set()
    for name in names:
        if name in consumed:
            continue
        base, direction = split_range_suffix(name)
        pair = bases.get(base) if base else None
        if pair and 'from' in pair and 'to' in pair:
            ordered = (pair['from'], pair['to'])
            consumed.update(ordered)
            slots.append(RibbonField(
                names=ordered,
                kind=KIND_RANGE,
                label=_label_for(
                    base, form, strings, model_name,
                    form.fields.get(ordered[0]), allow_field_label=False,
                ),
            ))
            continue
        consumed.add(name)
        if base:
            # A half-range: the auto-label is the same lookup sentence a full
            # range gets, but dropping to the bare base name would lose the
            # from/to sense. Suffix it the way `set_field_attrs` already does.
            sense = strings.get(f'filter_{direction}') or direction.title()
            label = '{} ({})'.format(
                _label_for(base, form, strings, model_name, allow_field_label=False),
                sense.strip(),
            )
        else:
            label = _label_for(name, form, strings, model_name, form.fields.get(name))
        slots.append(RibbonField(names=(name,), kind=KIND_FIELD, label=label))
    return slots


def _bound_value(form, name):
    if name not in form.fields:
        return None
    if form.is_bound:
        return (form.data.get(name) or '').strip() if hasattr(form.data, 'get') else None
    return None


def build_ribbon(
    filterset=None,
    *,
    request=None,
    title='',
    title_icon='',
    subtitle='',
    primary=None,
    advanced=None,
    actions=None,
    hidden=None,
    tabs=None,
    preserve_keys=(),
    clear_url='',
    layout=None,
    strings=None,
    panel_id='dlux-ribbon-advanced',
    custom_actions_key='',
    custom_actions_host='',
    action_order=None,
):
    """Build a `Ribbon` from a FilterSet, honouring any explicit overrides.

    `primary` and `advanced`, when given, are lists of filter names; a name that
    the FilterSet does not define is skipped rather than raising, so a view that
    keeps a stale name after a filter is renamed degrades to a missing control
    instead of a 500 on a list page.
    """
    from dlux.translations import get_current_language_code, get_strings

    if strings is None:
        strings = get_strings(get_current_language_code(request))
    if layout is None:
        from dlux.utils import get_system_config

        layout = get_system_config()

    # One strip or several: a caller that has only ever had one keeps passing it.
    if tabs is None:
        strips = []
    elif isinstance(tabs, (list, tuple)):
        strips = [strip for strip in tabs if strip]
    else:
        strips = [tabs]
    # Every strip's key survives a filter submit and a Clear without the view
    # restating them — which is what a hand-drawn second strip always had to do.
    for strip in strips:
        if getattr(strip, 'param', None):
            preserve_keys = tuple(preserve_keys or ()) + (strip.param,)

    from ..utils.page_tables import note_ribbon

    note_ribbon(request, getattr(getattr(filterset, '_meta', None), 'model', None), strips)

    form = getattr(filterset, 'form', None)
    resolved_actions = built_actions(actions, request)
    if custom_actions_key:
        from .tabs import configured_action_overlays_for_key, configured_custom_actions_for_key

        # Overlays first, so a button an administrator removed is gone before the
        # duplicate check runs and cannot suppress the one that replaced it.
        resolved_actions = _apply_action_overlays(
            resolved_actions,
            configured_action_overlays_for_key(custom_actions_key),
            request=request,
        )
        resolved_actions.extend(
            action
            for action in (
                build_action(spec, request=request)
                for spec in configured_custom_actions_for_key(custom_actions_key, custom_actions_host)
            )
            if action is not None
        )
    resolved_actions = _dedupe_actions_by_destination(resolved_actions)
    if action_order is None and custom_actions_key:
        from .tabs import configured_action_order_for_key
        action_order = configured_action_order_for_key(custom_actions_key, custom_actions_host)
    resolved_actions = _order_actions(resolved_actions, action_order or [])

    ribbon = Ribbon(
        form=form,
        title=title,
        title_icon=title_icon,
        subtitle=subtitle,
        actions=resolved_actions,
        strips=strips,
        nesting=layout.get('ribbon_nesting') or 'chain',
        hidden=list(hidden or []),
        clear_url=clear_url,
        panel_id=panel_id,
        strings=strings,
        layout=layout.get('ribbon_layout') or 'default',
        style=layout.get('ribbon_style') or 'accent',
        show_title=bool(layout.get('ribbon_title', True)),
        advanced_trigger=layout.get('ribbon_advanced_trigger') or 'button',
        filterset=filterset,
    )
    if form is None:
        return ribbon

    model_name = _model_name(filterset)
    all_names = [n for n in form.fields]

    if primary is not None or advanced is not None:
        chosen = [n for n in (primary or []) if n in form.fields]
        rest = [n for n in (advanced if advanced is not None else all_names)
                if n in form.fields and n not in chosen]
    else:
        chosen = [n for n in all_names if n in SEARCH_NAMES]
        chosen += [n for n in all_names if n in PROMOTED_NAMES and n not in chosen]
        rest = [n for n in all_names if n not in chosen]

    ribbon.primary = _pair_ranges(chosen, form, strings, model_name)
    ribbon.advanced = _pair_ranges(rest, form, strings, model_name)

    for slot in ribbon.primary:
        if slot.name in SEARCH_NAMES:
            slot.kind = KIND_SEARCH
            slot.placeholder = strings.get('search_placeholder') or slot.label
            # Set it on the widget rather than passing it at render time:
            # `set_field_attrs` fills a placeholder with `setdefault`, so one
            # placed here wins, and the field is never given two.
            field = form.fields.get(slot.name)
            if field is not None and slot.placeholder:
                field.widget.attrs['placeholder'] = slot.placeholder

    ribbon.advanced_active = any(
        _bound_value(form, name)
        for slot in ribbon.advanced
        for name in slot.names
    )
    # Deliberately after derivation: `set_field_attrs` folds a select's label
    # into its empty choice and blanks `field.label`, so normalising first would
    # destroy the labels the derivation reads.
    from dlux.utils.crud import set_field_attrs

    set_field_attrs(form, request, inline_labels=True)

    ribbon.has_active_filters = _has_active_filters(request, form)
    ribbon.filter_count = _filter_count(request, form, ribbon)
    if not clear_url:
        ribbon.clear_url = _clear_url(request, preserve_keys)
        ribbon.derived_clear_url = True
    if not hidden:
        ribbon.hidden = _carried_keys(request, preserve_keys)
    _add_match(ribbon, filterset, request)
    return ribbon


def _add_match(ribbon, filterset, request):
    """The switch at the first search field. The form always says the mode, so that a copied link shows everybody the same."""
    slot = next((slot for slot in ribbon.primary if slot.is_search), None)
    match = match_of(filterset, request) if slot else ''
    if match:
        slot.match = match
        ribbon.hidden = [*(pair for pair in ribbon.hidden if pair[0] != MATCH_PARAMETER), (MATCH_PARAMETER, match)]


def _carried_keys(request, preserve_keys):
    """Keys the filter form must resubmit, as hidden inputs.

    A list split by tabs carries its tab in the query string, and the ribbon is
    a GET form: without these, the first filter submission drops the reader back
    to the first tab. Presentation keys ride along for the same reason.
    """
    if request is None:
        return []
    keys = tuple(preserve_keys or ()) + PRESENTATION_KEYS
    return _kept(request, keys)


def _kept(request, keys):
    """Every value of ``keys`` in the address, as pairs. `page` is not kept: another
    filter changes what the list holds, so the old page number is meaningless."""
    return [(key, value) for key, values in request.GET.lists()
            if key in keys and key != 'page' for value in values if value]


def _filter_count(request, form, ribbon):
    """How many fields filter, without the search; the two ends of a range are one."""
    if request is None:
        return 0
    return sum(any(request.GET.get(name) for name in slot.names if name in form.fields)
               for slot in [*ribbon.primary, *ribbon.advanced] if not slot.is_search)


def _has_active_filters(request, form):
    """True when a real filter is set — presentation keys do not count."""
    if request is None:
        return False
    return any(
        key in form.fields and value
        for key, value in request.GET.items()
    )


def _clear_url(request, preserve_keys=()):
    """The list with its filters dropped but its presentation kept.

    `preserve_keys` survives a Clear too: a tab is not a filter, so clearing the
    filters must not also throw the reader back to the first tab.
    """
    if request is None:
        return ''
    import urllib.parse

    keys = tuple(preserve_keys or ()) + PRESENTATION_KEYS
    query = urllib.parse.urlencode(_kept(request, keys))
    return f'{request.path}?{query}' if query else request.path


def with_page_sizes(ribbon, request):
    """``ribbon`` with the page size in force on its links that lead back to this list.

    A view that hands out "the files of this page" reads the size from the address, where it
    is missing while the table goes by the size a person has chosen before. Asked when the
    ribbon is drawn, because the table is configured only after the ribbon was built.
    """
    sizes = {}
    for field, size in getattr(request, 'dlux_page_sizes', {}).values():
        sizes.setdefault(field, set()).add(size)
    # Two tables that share a field and differ in size: the address can only be right for one.
    sizes = {field: str(size) for field, (size, *others) in sizes.items() if not others}
    actions = getattr(ribbon, 'actions', None)
    if not sizes or not actions:
        return ribbon
    from dataclasses import replace

    urls = [_with_sizes(action.url, sizes, request) if action.is_link and not action.is_html else action.url
            for action in actions]
    if urls == [action.url for action in actions]:
        return ribbon
    return replace(ribbon, actions=[replace(action, url=url) for action, url in zip(actions, urls)])


def with_table_sorting(ribbon, request):
    """``ribbon`` whose filter form and Clear keep the sorting and size of each table on the page.

    `sort` and `per_page` are kept when the ribbon is built. A table with a prefix or with names
    of its own is known only once it is configured, and a view may have named its own hidden keys.
    """
    fields = getattr(request, 'dlux_table_fields', None)
    if not fields or getattr(ribbon, 'form', None) is None:
        return ribbon
    known = {*ribbon.field_names(), *(key for key, _value in ribbon.hidden)}
    kept = _kept(request, {key for key in fields if key not in known})
    if not kept:
        return ribbon
    from dataclasses import replace
    from urllib.parse import parse_qsl, urlencode, urlsplit

    clear_url = ribbon.clear_url
    if ribbon.derived_clear_url:
        parts = urlsplit(clear_url)
        query = parse_qsl(parts.query)
        named = {key for key, _value in query}
        clear_url = parts._replace(query=urlencode([*query, *(pair for pair in kept if pair[0] not in named)])).geturl()
    return replace(ribbon, hidden=[*ribbon.hidden, *kept], clear_url=clear_url)


def with_search_line(ribbon, request):
    """``ribbon`` with a line about a search with several words: how many records hold them all, how many miss one,
    or that the exact text was searched, and which limit was applied. The counts are those of the one table with the
    rows of the FilterSet. It is configured only after the ribbon was built."""
    filterset = getattr(ribbon, 'filterset', None)
    note = getattr(filterset, 'dlux_search', None)
    if not note:
        return ribbon
    parts, strings = [], ribbon.strings
    if len(note.words) > 1:
        from ..utils.page_tables import carries_conditions, record_count, went_through

        shown = [one for one in getattr(request, 'dlux_tables', ()) if went_through(request, one, filterset)]
        table = shown[0] if len(shown) == 1 and carries_conditions(shown[0], filterset) else None
        total = record_count(table) if table is not None and one_row_per_record(table.data.data) else 0
        if total:
            full = full_count(table)
            near = total - full if full is not None else 0
            parts.append((strings['search_count_near' if near else 'search_count'])
                         .replace('{full}', f'{total - near:,}').replace('{near}', f'{near:,}'))
    if searched_exactly(note):
        parts.append(strings['search_exact_line'])
    if note.limit:
        parts.append(limit_text(note.limit, strings))
    if not parts:
        return ribbon
    from dataclasses import replace

    return replace(ribbon, search_line=' '.join(parts))


def _with_sizes(url, sizes, request):
    from html import unescape
    from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

    from django.utils.safestring import SafeData

    text = unescape(url) if isinstance(url, SafeData) else str(url)
    parts = urlsplit(text)
    # `request.path` is decoded, a link is mostly not.
    if (text.startswith('#') or (parts.path not in ('', request.path) and unquote(parts.path) != request.path)
            or (parts.scheme and not parts.netloc) or parts.netloc not in ('', request.get_host())):
        return url
    named = dict(parse_qsl(parts.query, keep_blank_values=True))
    # The link keeps a size of its own. One that was only copied from the address may have been refused.
    missing = {field: size for field, size in sizes.items()
               if named.get(field) != size and named.get(field) in (None, request.GET.get(field))}
    if not missing:
        return url
    kept = [pair for pair in parse_qsl(parts.query, keep_blank_values=True) if pair[0] not in missing]
    return parts._replace(query=urlencode([*kept, *missing.items()])).geturl()


def build_action(spec, request=None):
    """Turn an action dict into a `RibbonAction`, or None if not permitted."""
    if isinstance(spec, RibbonAction):
        return spec
    spec = dict(spec or {})
    permission = spec.pop('permission', None)
    if permission and request is not None:
        user = getattr(request, 'user', None)
        if user is None or not user.has_perm(permission):
            return None
    permissions = spec.pop('permissions', None)
    if permissions and request is not None:
        from dlux.utils import user_has_any_permission_tokens

        user = getattr(request, 'user', None)
        if not user_has_any_permission_tokens(user, permissions, default_visible_to_all=False):
            return None
    from django.utils.safestring import mark_safe

    raw_html = spec.get('html', '')
    return RibbonAction(
        url=spec.get('url', '') or '',
        label=_action_label(spec, request),
        icon=spec.get('icon', ''),
        css_class=spec.get('css_class') or spec.get('btn_class') or 'btn btn-primary',
        type=spec.get('type') or 'button',
        attrs=dict(spec.get('attrs') or {}),
        # Developer-supplied markup from view code, not user input.
        html=mark_safe(raw_html) if raw_html else '',
    )


def built_actions(specs, request=None):
    """``specs``, dicts or ready actions, as actions; those the reader may not use are left out."""
    built = (build_action(spec, request=request) for spec in specs or ())
    return [action for action in built if action is not None]


def action_destination_key(action):
    """What a button points at, as a stable identity.

    A ribbon button *is* its destination: two buttons opening the same endpoint are
    the same button however they were declared, and whichever attribute carries it.
    That identity is what the runtime dedupes on, and what an administrator's edits
    to a code-declared button are keyed by — stable across a view reordering its
    `ribbon_actions`, which a positional key is not. A button that is raw `html`
    has no destination and is left alone.
    """
    attrs = getattr(action, 'attrs', None) or {}
    for candidate in (
        attrs.get('data-dynamic-modal'),
        # A submit button posts the page's form somewhere; that somewhere is its
        # destination just as much as an href is.
        attrs.get('formaction'),
        # dlux's own manager buttons open a modal from `data-url` through their own
        # handler rather than the dynamic-modal contract. Same endpoint, different
        # attribute — keying on the attribute would have called them different
        # buttons, which is the very pair an administrator ends up duplicating.
        attrs.get('data-url'),
        # A composite control — a start button with its own progress and download
        # link — is rendered markup, so `attrs` never reach the page. They still
        # say what the control is, which is enough to remove or restore it.
        attrs.get('data-start-url'),
        getattr(action, 'url', ''),
    ):
        endpoint = str(candidate or '').strip()
        if endpoint:
            return f'dest:{endpoint}'
    return ''


def _destination_parts(key):
    """The path of a destination key, and its parameters."""
    from urllib.parse import parse_qsl

    path, _mark, query = key.partition('?')
    return path, set(parse_qsl(query, keep_blank_values=True))


def _order_actions(actions, order):
    ranks = {key: index for index, key in enumerate(order)}
    query_orders = [(*_destination_parts(key), index) for key, index in ranks.items() if '?' in key]
    def rank(action):
        key = action_destination_key(action)
        if key in ranks:
            return ranks[key]
        if '?' in key:
            path, query = _destination_parts(key)
            matches = [(len(pairs), index) for stored, pairs, index in query_orders if stored == path and pairs and pairs <= query]
            if matches:
                return max(matches, key=lambda match: match[0])[1]
        return len(ranks)
    movable = [action for action in actions if action_destination_key(action)]
    movable.sort(key=rank)
    ordered = iter(movable)
    return [next(ordered) if action_destination_key(action) else action for action in actions]


def _overlay_of(key, overlays, request):
    """The edit stored for ``key``, also where the link carries the filters or the page of the address with it."""
    if key in overlays or '?' not in key or request is None:
        return overlays.get(key)
    path, pairs = _destination_parts(key)
    carried = {(name, value) for name, values in request.GET.lists() for value in values}
    matches = []
    for stored, overlay in overlays.items():
        stored_path, own = _destination_parts(stored)
        if stored_path == path and own <= pairs and pairs - own <= carried:
            matches.append((len(own), overlay))
    return max(matches, key=lambda match: match[0])[1] if matches else None


def _apply_action_overlays(actions, overlays, request=None):
    """Administrator edits to buttons a view declared in code.

    The same overlay model declared tab strips have: removed, renamed, re-iconed,
    and restorable by dropping the entry.
    """
    if not overlays:
        return list(actions)
    from dataclasses import replace

    kept = []
    for action in actions:
        overlay = _overlay_of(action_destination_key(action), overlays, request)
        if not isinstance(overlay, dict):
            kept.append(action)
            continue
        if overlay.get('enabled') is False:
            continue
        changes = {}
        label = _action_label(overlay, request)
        if label:
            changes['label'] = label
        icon = str(overlay.get('icon') or '').strip()
        if icon:
            changes['icon'] = icon
        # `replace`, not assignment: a view may hand the same RibbonAction back on
        # every request, and an overlay must not edit it for good.
        kept.append(replace(action, **changes) if changes else action)
    return kept


def _dedupe_actions_by_destination(actions):
    """One button per destination, whoever declared it.

    A view's own Add button, a dlux-supplied one and an administrator's can all
    end up pointing at the same manager. Showing the reader three buttons that do
    the same thing is never right, so the first declaration wins — code before
    configuration.
    """
    seen = set()
    kept = []
    for action in actions:
        key = action_destination_key(action)
        if key:
            if key in seen:
                continue
            seen.add(key)
        kept.append(action)
    return kept


def _action_label(spec, request=None):
    labels = spec.get('labels')
    if isinstance(labels, dict):
        try:
            from dlux.translations import get_current_language_code

            code = get_current_language_code(request)
        except Exception:
            code = ''
        candidates = [code]
        if '-' in code:
            candidates.append(code.split('-', 1)[0])
        candidates.extend(('en', 'ar'))
        for candidate in candidates:
            text = str(labels.get(candidate) or '').strip()
            if text:
                return text
        for text in labels.values():
            text = str(text or '').strip()
            if text:
                return text
    return spec.get('label', '')
