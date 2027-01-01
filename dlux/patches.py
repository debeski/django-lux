"""
Auto-injection patches for ScopedModel.
Applied in AppConfig.ready() to monkey-patch Django base classes so that
ANY ModelForm / FilterSet / Table whose model inherits from ScopedModel
gets automatic scope handling — zero developer effort required.
"""
import copy
import hashlib
import json
import logging

from .row_actions import build_default_actions

logger = logging.getLogger('dlux')

# Cache for issubclass checks to avoid repeated MRO lookups
_scoped_model_cache = {}
_DLUX_TABLE_TEMPLATE = 'dlux/tables/table.html'
_STOCK_TABLE_TEMPLATES = {
    '',
    None,
    'django_tables2/bootstrap.html',
    'django_tables2/bootstrap4.html',
    'django_tables2/bootstrap5.html',
    'django_tables2/semantic.html',
    'django_tables2/table.html',
}


def _is_scoped_model(model):
    """Check (with cache) if a model class inherits from ScopedModel."""
    if model is None:
        return False
    model_id = id(model)
    if model_id not in _scoped_model_cache:
        try:
            from dlux.models import ScopedModel
            _scoped_model_cache[model_id] = issubclass(model, ScopedModel)
        except (ImportError, TypeError):
            _scoped_model_cache[model_id] = False
    return _scoped_model_cache[model_id]


def _get_user_from_kwargs(kwargs):
    """
    Extract user from kwargs before subclass __init__ pops them.
    Supports both 'user' and 'request.user' patterns.
    """
    user = kwargs.get('user')
    if not user:
        request = kwargs.get('request')
        if request:
            user = getattr(request, 'user', None)
    return user


def _should_lock_scope(user):
    """
    Check if scope should be locked for this user.
    Locked means the user cannot see or change the scope field in forms.
    Only superusers are exempt from locking.
    """
    if not user or not hasattr(user, 'is_authenticated') or not user.is_authenticated:
        return False
    return not user.is_superuser


def _table_meta_value(table_meta, name, default=None):
    if table_meta is None:
        return default
    if isinstance(table_meta, type):
        meta = getattr(table_meta, 'Meta', None)
        if meta is not None and hasattr(meta, name):
            return getattr(meta, name)
        runtime_meta = getattr(table_meta, '_meta', None)
        if runtime_meta is not None and hasattr(runtime_meta, name):
            return getattr(runtime_meta, name)
        if hasattr(table_meta, name):
            value = getattr(table_meta, name)
            if not isinstance(value, property):
                return value
        return default
    if hasattr(table_meta, name):
        return getattr(table_meta, name)
    meta = getattr(table_meta, 'Meta', None)
    if meta is not None and hasattr(meta, name):
        return getattr(meta, name)
    return default


def _table_meta_explicit_value(table_meta, name, default=None):
    if table_meta is None:
        return default
    meta = getattr(table_meta, 'Meta', None) if isinstance(table_meta, type) else None
    if meta is not None and name in getattr(meta, '__dict__', {}):
        return getattr(meta, name)
    if not isinstance(table_meta, type):
        meta = getattr(table_meta, 'Meta', None)
        if meta is not None and name in getattr(meta, '__dict__', {}):
            return getattr(meta, name)
        if name in getattr(table_meta, '__dict__', {}):
            value = getattr(table_meta, name)
            if not isinstance(value, property):
                return value
    return default


def _merge_class_tokens(existing, *tokens):
    merged = [token for token in str(existing or '').split() if token]
    for token in tokens:
        if token and token not in merged:
            merged.append(token)
    return ' '.join(merged)


def _is_valid_table_density(value):
    from dlux.system.constants import TABLE_DENSITY_VALUES

    return value in TABLE_DENSITY_VALUES


def _resolve_table_density(request, table_meta):
    from dlux.system.constants import DEFAULT_TABLE_DENSITY
    from dlux.middleware import get_current_user
    from dlux.utils import get_system_config

    forced_density = _table_meta_value(table_meta, 'dlux_density')
    if _is_valid_table_density(forced_density):
        return forced_density

    user = getattr(request, 'user', None) if request is not None else None
    if user is None:
        user = get_current_user()

    if user is not None and getattr(user, 'is_authenticated', False) and hasattr(user, 'profile'):
        preferences = getattr(user.profile, 'preferences', None) or {}
        if isinstance(preferences, dict) and _is_valid_table_density(preferences.get('table_density')):
            return preferences['table_density']

    default_density = get_system_config().get('default_table_density', DEFAULT_TABLE_DENSITY)
    if _is_valid_table_density(default_density):
        return default_density

    return DEFAULT_TABLE_DENSITY


def _coerce_positive_int(value):
    try:
        coerced = int(value)
    except (TypeError, ValueError):
        return None
    if coerced <= 0:
        return None
    return coerced


def _normalize_table_page_size_options(raw_options):
    from dlux.system.constants import TABLE_PAGE_SIZE_OPTIONS

    if raw_options is None:
        return TABLE_PAGE_SIZE_OPTIONS
    if isinstance(raw_options, (str, bytes)):
        raw_options = [raw_options]
    elif not isinstance(raw_options, (list, tuple, set)):
        return TABLE_PAGE_SIZE_OPTIONS

    cleaned = []
    for value in raw_options:
        coerced = _coerce_positive_int(value)
        if coerced is not None and coerced not in cleaned:
            cleaned.append(coerced)

    return tuple(cleaned) or TABLE_PAGE_SIZE_OPTIONS


def _resolve_table_page_size_options(table_meta):
    return _normalize_table_page_size_options(_table_meta_value(table_meta, 'dlux_per_page_options'))


def _resolve_table_per_page_field(table):
    return table.prefixed_per_page_field


def _get_table_page_size_preference(request):
    if request is None:
        return None
    user = getattr(request, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', False) or not hasattr(user, 'profile'):
        return None
    preferences = getattr(user.profile, 'preferences', None) or {}
    if not isinstance(preferences, dict):
        return None
    return _coerce_positive_int(preferences.get('table_page_size'))


def _persist_table_page_size_preference(request, page_size):
    if request is None:
        return
    user = getattr(request, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', False) or not hasattr(user, 'profile'):
        return

    preferences = getattr(user.profile, 'preferences', None) or {}
    if not isinstance(preferences, dict):
        preferences = {}
    if preferences.get('table_page_size') == page_size:
        return

    from dlux.utils.preferences import change_preferences

    change_preferences(user.pk, lambda stored, _profile: stored.update(table_page_size=page_size))
    user.profile.preferences = {**preferences, 'table_page_size': page_size}


def _remember_page_size_once_drawn(request, table, size):
    """Store ``size`` as the person's choice when the page that shows it is drawn; None: nothing was chosen.

    Not before: only then is the view's own default known, and a file made from the table is no choice of rows.
    """
    if hasattr(request, 'dlux_download'):
        size = None
    wrapped = hasattr(table, '_dlux_chosen_page_size')
    if size is None and not wrapped:
        return
    table._dlux_chosen_page_size = size
    if wrapped:
        return
    before_render = table.before_render

    def before_render_and_remember(*args, **kwargs):
        if table._dlux_chosen_page_size is not None:
            _persist_table_page_size_preference(request, table._dlux_chosen_page_size)
        return before_render(*args, **kwargs)

    table.before_render = before_render_and_remember


def _resolve_table_page_size(request, table, table_meta, explicit_default=None):
    from dlux.system.constants import DEFAULT_TABLE_PAGE_SIZE

    options = getattr(table, 'dlux_per_page_options', None) or _resolve_table_page_size_options(table_meta)
    saved_preference = _get_table_page_size_preference(request)
    fallback_default = _coerce_positive_int(explicit_default)
    override = _coerce_positive_int(_table_meta_explicit_value(table_meta, 'dlux_per_page'))
    if override in options:
        return override

    per_page_field = getattr(table, 'dlux_per_page_field', None) or _resolve_table_per_page_field(table)
    requested_value = None
    if request is not None:
        requested_value = _coerce_positive_int(request.GET.get(per_page_field))
    if requested_value not in options:
        requested_value = None
    if fallback_default == requested_value:
        # A view that reads the address itself hands the wanted size back as its default.
        fallback_default = None
    from dlux.utils.page_tables import asked_page_size

    shown = asked_page_size(request, table)
    if shown in options:
        return shown  # A file of the page holds what the page showed.
    unasked = next(size for size in (saved_preference, fallback_default, DEFAULT_TABLE_PAGE_SIZE, options[0]) if size in options)
    # A link that only carries the size in force is not somebody's choice of it.
    _remember_page_size_once_drawn(request, table, requested_value if requested_value != unasked else None)
    return requested_value or unasked


def _note_page_size(request, table, size=None):
    """Leave the page size of a table on the request, for the ribbon's links back to the list; None: it has no pages."""
    if request is not None:
        sizes = request.__dict__.setdefault('dlux_page_sizes', {})
        sizes.pop(id(table), None)
        if size:
            sizes[id(table)] = (table.prefixed_per_page_field, size)


def _note_query_fields(request, table):
    """Name the query keys of a table on the request, so that the ribbon's filters keep them."""
    if request is not None:
        request.__dict__.setdefault('dlux_table_fields', {}).update(
            dict.fromkeys((table.prefixed_order_by_field, table.prefixed_per_page_field)))


def _resolve_table_column_resize_key(table, table_cls):
    try:
        model = getattr(getattr(table, '_meta', None), 'model', None)
        model_label = f"{model._meta.app_label}.{model._meta.model_name}" if model is not None else ''
    except Exception:
        model_label = ''
    try:
        column_names = list(table.columns.names())
    except Exception:
        try:
            column_names = [name for name, _column in table.columns.items()]
        except Exception:
            column_names = []
    raw_key = '|'.join([
        getattr(table_cls, '__module__', ''),
        getattr(table_cls, '__qualname__', getattr(table_cls, '__name__', '')),
        model_label,
        getattr(table, 'prefix', '') or '',
        ','.join(str(name) for name in column_names),
    ])
    return hashlib.sha1(raw_key.encode('utf-8')).hexdigest()[:20]


def model_refresh_key(model):
    """``app.model``, one key for a model and its proxies."""
    return model._meta.concrete_model._meta.label_lower


def _resolve_table_refresh_model(table_cls):
    """The model whose modal saves redraw this table in place (tables/js/refresh.js)."""
    model = _table_meta_value(table_cls, 'model')
    if not hasattr(model, '_meta') or _table_meta_value(table_cls, 'dlux_refresh_in_place', True) is False:
        return ''
    return model_refresh_key(model)


def _with_deleted_class(own):
    """A table's row ``class`` with ``row-deleted`` for a soft-deleted record, for a viewer who
    may see deletions (``soft_deleted_visible``)."""
    from django_tables2.utils import call_with_appropriate

    def row_class(record, table):
        given = call_with_appropriate(own, {'record': record, 'table': table}) if callable(own) else own
        deleted = 'row-deleted' if getattr(record, 'deleted_at', None) else ''
        return ' '.join(name for name in (given, deleted) if name)

    return row_class


def _should_enable_dlux_actions(table_meta):
    return _table_meta_value(table_meta, 'dlux_actions', True) is not False


def _should_use_dlux_table(table_meta):
    if _table_meta_value(table_meta, 'dlux_table', True) is False:
        return False
    template_name = _table_meta_value(table_meta, 'template_name')
    return template_name in _STOCK_TABLE_TEMPLATES or template_name == _DLUX_TABLE_TEMPLATE


def _clean_context_menu_actions(actions):
    cleaned = []
    for action in actions or []:
        if not isinstance(action, dict):
            continue
        if action.get('type') == 'divider':
            if not cleaned or cleaned[-1].get('type') == 'divider':
                continue
        cleaned.append(action)

    while cleaned and cleaned[-1].get('type') == 'divider':
        cleaned.pop()
    return cleaned


def _build_dlux_row_actions_column():
    """A presentational last column holding a three-dot trigger.

    The button carries no actions of its own; the shared context-menu JS reads
    the row's ``data-dlux-actions`` payload (resolved via ``closest``) when the
    button is clicked. Non-orderable and empty-headed; export is model-driven so
    this render-only column never reaches exported data.
    """
    import django_tables2 as tables
    from django.utils.safestring import mark_safe

    class _DluxRowActionsColumn(tables.Column):
        def __init__(self, **kwargs):
            kwargs.setdefault('orderable', False)
            kwargs.setdefault('verbose_name', '')
            # empty_values=() so django-tables2 always calls render() (the column
            # has no accessor, so its value is otherwise treated as empty → default).
            kwargs.setdefault('empty_values', ())
            kwargs.setdefault(
                'attrs',
                {'td': {'class': 'dlux-row-actions-cell'}, 'th': {'class': 'dlux-row-actions-cell'}},
            )
            super().__init__(**kwargs)

        def render(self, **kwargs):
            return mark_safe(
                '<button type="button" class="dlux-row-actions-trigger" '
                'aria-haspopup="menu" aria-label="Actions">'
                '<i class="bi bi-three-dots-vertical" aria-hidden="true"></i>'
                '</button>'
            )

    return _DluxRowActionsColumn()


# ──────────────────────────────────────────────────────────
# 1. ModelForm patch
# ──────────────────────────────────────────────────────────

def _patch_modelform_init():
    """Patch ModelForm.__init__ to auto-inject and manage scope."""
    from django import forms as django_forms

    _original_init = django_forms.ModelForm.__init__

    def _patched_init(self, *args, **kwargs):
        # Peek at user BEFORE subclass __init__ might pop it
        user = _get_user_from_kwargs(kwargs)

        # Call the full MRO chain (subclass → ModelForm → BaseForm)
        _original_init(self, *args, **kwargs)

        # Related pickers must never offer soft-deleted rows, even while a
        # superadmin's "show soft-deleted" review mode relaxes the manager for
        # reads. Explicitly filter any ScopedModel-backed choice field. Runs for
        # every form, not just ScopedModel forms.
        try:
            for _field in getattr(self, 'fields', {}).values():
                _qs = getattr(_field, 'queryset', None)
                if _qs is not None and hasattr(getattr(_qs, 'model', None), 'deleted_at'):
                    _field.queryset = _qs.filter(deleted_at__isnull=True)
        except Exception:
            pass

        # Fallback: check if subclass stored user on self
        if not user:
            from dlux.middleware import get_current_user
            user = get_current_user()

        # Determine model
        meta = getattr(self, 'Meta', None) or getattr(type(self), 'Meta', None)
        model = getattr(meta, 'model', None)
        if not _is_scoped_model(model):
            return

        # Respect explicit exclude
        form_meta = getattr(self, '_meta', None)
        if form_meta and form_meta.exclude and 'scope' in form_meta.exclude:
            return

        # Auto-inject scope field if not present
        if not hasattr(self, 'fields'):
            return

        if 'scope' not in self.fields:
            try:
                scope_model_field = model._meta.get_field('scope')
                form_field = scope_model_field.formfield()
                if form_field is None:
                    # ScopeForeignKey.formfield() returned None, build manually
                    from dlux.models import Scope
                    form_field = django_forms.ModelChoiceField(
                        queryset=Scope.objects.all(),
                        required=False,
                        label=scope_model_field.verbose_name,
                    )
                self.fields['scope'] = form_field

                # Set initial from instance (editing)
                if self.instance and self.instance.pk:
                    self.fields['scope'].initial = getattr(self.instance, 'scope_id', None)

                # Ensure save compatibility: add 'scope' to _meta.fields
                if form_meta and form_meta.fields is not None:
                    self._meta = copy.copy(form_meta)
                    if isinstance(self._meta.fields, tuple):
                        self._meta.fields = self._meta.fields + ('scope',)
                    else:
                        self._meta.fields = list(self._meta.fields) + ['scope']
            except Exception:
                logger.debug("dlux: Could not auto-inject scope into %s", type(self).__name__)
                return

        # ── Visibility logic ──
        from dlux.utils import is_scope_enabled
        scope_enabled = is_scope_enabled()
        lock_scope = _should_lock_scope(user)

        if not scope_enabled or lock_scope:
            if lock_scope and user:
                self.fields['scope'].initial = getattr(getattr(user, 'profile', None), 'scope', None)
            self.fields['scope'].disabled = True
            self.fields['scope'].widget = django_forms.HiddenInput()
            self.fields['scope'].required = False

        # ── Universal Translation Logic ──
        from dlux.translations import get_strings, lazy_translator
        from .utils import get_system_config
        config = get_system_config()
        s = get_strings(overrides=config.get('translations'))

        # Model-qualified labels let one form give a field a distinct label
        # (form_{model}_{field} / label_{model}_{field}) before the generic keys —
        # opt-in and backward compatible (matches the table-header scheme).
        form_model_name = ''
        try:
            meta = getattr(self, '_meta', None)
            model = getattr(meta, 'model', None) if meta else None
            form_model_name = (model._meta.model_name or '') if model else ''
        except Exception:
            form_model_name = ''

        for name, field in self.fields.items():
            # ── Auto-Scope Logic ──
            # If the field is a ModelChoiceField and uses a ScopedManager, refresh its queryset
            # so that ScopedManager.get_queryset() is re-evaluated with the current user.
            if isinstance(field, (django_forms.ModelChoiceField, django_forms.ModelMultipleChoiceField)):
                try:
                    # Refresh the queryset to trigger ScopedManager filtering with the current user context
                    if hasattr(field.queryset.model, 'objects') and hasattr(field.queryset.model.objects, 'apply_scoping'):
                        field.queryset = field.queryset.model.objects.apply_scoping(field.queryset)
                    else:
                        # Calling .all() on a ScopedManager queryset will re-trigger our filtering
                        field.queryset = field.queryset.all()
                except Exception:
                    pass

            # ── Universal Translation Logic ──
            # Try prefixes: 1. label_[name], 2. label_[raw_label], 3. [name], 4. [raw_label]
            raw_label = str(field.label) if field.label else name

            keys = []
            if form_model_name:
                keys += [f"form_{form_model_name}_{name}", f"label_{form_model_name}_{name}"]
            keys += [f"label_{name}", f"label_{raw_label}", name, raw_label]
            for k in keys:
                if k in s:
                    field.label = lazy_translator(k, raw_label)
                    break

    django_forms.ModelForm.__init__ = _patched_init


# ──────────────────────────────────────────────────────────
# 2. FilterSet patch
# ──────────────────────────────────────────────────────────

def _patch_filterset_init():
    """Patch FilterSet.__init__ to auto-inject and manage scope filter."""
    try:
        import django_filters
    except ImportError:
        return
    from dlux.middleware import get_current_request
    from dlux.utils.page_tables import note_filterset

    _original_init = django_filters.FilterSet.__init__

    def _patched_init(self, *args, **kwargs):
        _original_init(self, *args, **kwargs)
        note_filterset(getattr(self, 'request', None) or get_current_request(), self)

        # Determine model
        meta = getattr(type(self), 'Meta', None) or getattr(type(self), '_meta', None)
        model = getattr(meta, 'model', None)
        if not _is_scoped_model(model):
            return

        if not hasattr(self, 'filters'):
            return

        # Auto-inject scope filter if not present
        if 'scope' not in self.filters:
            try:
                from dlux.models import Scope
                from dlux.translations import get_strings
                self.filters['scope'] = django_filters.ModelChoiceFilter(
                    queryset=Scope.objects.all(),
                    field_name='scope',
                    label=get_strings().get('filter_scope'),
                )
            except Exception:
                return

        # ── Visibility logic: remove if disabled or user is locked ──
        from dlux.utils import is_scope_enabled
        scope_enabled = is_scope_enabled()

        request = getattr(self, 'request', None) or kwargs.get('request')
        user = getattr(request, 'user', None) if request else None
        if not user:
            from dlux.middleware import get_current_user
            user = get_current_user()

        lock_scope = bool(user and _should_lock_scope(user))

        if not scope_enabled or lock_scope:
            if 'scope' in self.filters:
                del self.filters['scope']

        # ── Universal Translation Logic ──
        from dlux.translations import get_strings, lazy_translator
        from .utils import get_system_config
        config = get_system_config()
        s = get_strings(overrides=config.get('translations'))

        from django import forms
        from django_filters import ModelChoiceFilter, ModelMultipleChoiceFilter
        for name, filt in self.filters.items():
            # ── Auto-Scope Logic ──
            # If the filter is a ModelChoiceFilter, refresh its queryset
            if isinstance(filt, (ModelChoiceFilter, ModelMultipleChoiceFilter)):
                try:
                    # Refresh the queryset to trigger ScopedManager filtering with the current user context
                    target_qs = filt.extra.get('queryset')
                    if target_qs is not None and hasattr(target_qs.model, 'objects') and hasattr(target_qs.model.objects, 'apply_scoping'):
                        filt.extra['queryset'] = target_qs.model.objects.apply_scoping(target_qs)
                    elif target_qs is not None:
                        filt.extra['queryset'] = target_qs.all()
                    
                    if hasattr(filt, 'field') and hasattr(filt.field, 'queryset'):
                         filt.field.queryset = filt.field.queryset.all()
                except Exception:
                    pass

            # ── Universal Translation Logic ──
            # Try prefixes: 1. label_[name], 2. label_[raw_label], 3. [name], 4. [raw_label]
            raw_label = str(filt.label) if filt.label else name
            
            keys = [f"label_{name}", f"label_{raw_label}", name, raw_label]
            for k in keys:
                if k in s:
                    filt.label = lazy_translator(k, raw_label)
                    break

    django_filters.FilterSet.__init__ = _patched_init


def _patch_filterset_search():
    """A search with several words, in every FilterSet: see ``dlux.utils.word_search``."""
    try:
        from django_filters.filterset import BaseFilterSet
    except ImportError:
        return
    from .middleware import get_current_request
    from .utils.word_search import filter_by_words

    original = BaseFilterSet.filter_queryset
    if getattr(original, '_dlux_words', False):
        return

    def filter_queryset(self, queryset):
        return filter_by_words(self, queryset, original, getattr(self, 'request', None) or get_current_request())

    filter_queryset._dlux_words = True
    BaseFilterSet.filter_queryset = filter_queryset


def _patch_view_pages():
    """A list view with ``paginate_by`` cuts pages of its own beside those of its table."""
    from django.http import Http404
    from django.views.generic.list import MultipleObjectMixin

    from .utils.word_search import page_of_near

    original = MultipleObjectMixin.paginate_queryset
    if getattr(original, '_dlux_words', False):
        return

    def paginate_queryset(self, queryset, page_size):
        if not hasattr(self, 'get_table'):
            return original(self, queryset, page_size)
        return page_of_near(queryset, lambda rows: original(self, rows, page_size), Http404)

    paginate_queryset._dlux_words = True
    MultipleObjectMixin.paginate_queryset = paginate_queryset


# ──────────────────────────────────────────────────────────
# 3. Table patch
# ──────────────────────────────────────────────────────────

def _changes_column(column, path, user):
    """``column``, which shows what a log entry or a notice keeps of another record, without hidden values."""
    from django_tables2 import A
    from django_tables2.utils import call_with_appropriate
    from dlux.utils.authorization import visible_changes

    column = copy.deepcopy(column)
    draw = column.render

    def render(**kwargs):
        holder, name = A(path).penultimate(kwargs['record'], quiet=True)
        kwargs['value'] = visible_changes(user, holder, name, kwargs['value'])
        return call_with_appropriate(draw, kwargs)

    column.render, column.orderable = render, False
    return column


def _without_hidden_columns(table_cls, model, request, args, kwargs):
    """Leave the columns out of ``kwargs`` that show a hidden field, and the ways to sort by one. Returns ``args``."""
    from dlux.middleware import get_current_user
    import django_tables2 as tables
    from django.db.models import QuerySet
    from dlux.utils.authorization import (
        _hidden_in_log, hides_order, hides_path, in_visible_order, leads_to_changes, order_tells,
        without_hidden_order,
    )

    user = getattr(request, 'user', None) or get_current_user()
    if not _hidden_in_log(user, None):
        return args  # Nothing in the project is hidden from this person.
    rows = args[0] if args else kwargs.get('data')
    given = rows
    if hasattr(rows, '__next__'):
        rows = list(rows)
    if not hasattr(model, '_meta'):
        listed = getattr(rows, 'data', rows)
        model = getattr(rows, 'model', None) or (type(listed[0]) if isinstance(listed, (list, tuple)) and listed else None)
    if hasattr(model, '_meta'):
        extra = dict(kwargs.get('extra_columns') or ())
        columns = {**getattr(table_cls, 'base_columns', {}), **extra}
        hidden = []
        annotations = rows.query.annotations if isinstance(rows, QuerySet) else {}

        def sorts_by_hidden(path):
            name = str(path).lstrip('-').replace('.', '__')
            # An annotation of the view stands before a field of that name.
            return order_tells(user, rows, name) if name.split('__')[0] in annotations else hides_order(user, model, path)

        for name, column in columns.items():
            path = getattr(column, 'accessor', None) or name
            if column is None:
                continue
            if hides_path(user, model, path):
                hidden.append(name)
            elif leads_to_changes(model, path):
                extra[name] = _changes_column(column, path, user)
            elif isinstance(column, tables.ManyToManyColumn):
                extra[name] = copy.deepcopy(column)
                extra[name].filter = lambda rows, shown=column.filter: without_hidden_order(user, shown(rows))
            elif any(sorts_by_hidden(by) for by in getattr(column, 'order_by', None) or (path,)):
                # A column that stays may still sort by a hidden field.
                extra[name] = copy.deepcopy(column)
                extra[name].orderable = False
        if hidden:
            kwargs['exclude'] = (*(kwargs.get('exclude', _table_meta_value(table_cls, 'exclude', ()) or ()) or ()), *hidden)
        if extra:
            kwargs['extra_columns'] = list(extra.items())
        rows = in_visible_order(user, rows)
    if rows is not given:
        if args:
            return (rows, *args[1:])
        kwargs['data'] = rows
    return args


def _patch_table_init():
    """Patch Table.__init__ to auto-manage scope column and Dlux rendering."""
    try:
        import django_tables2 as tables
    except ImportError:
        return

    if getattr(tables.Table.__init__, '_dlux_table_init_wrapped', False):
        return
    _original_init = tables.Table.__init__

    def _patched_init(self, *args, **kwargs):
        # ── Pop dlux-specific kwargs before forwarding to django-tables2 ──
        # Views/tables may pass these custom kwargs which Table.__init__ doesn't accept.
        _dlux_translations = kwargs.pop('translations', None)
        request = kwargs.pop('request', None)
        model_name = kwargs.pop('model_name', None)
        show_footer = kwargs.pop('dlux_show_footer', None)

        # Determine model BEFORE calling original (need to modify kwargs)
        table_cls = type(self)
        model = _table_meta_value(table_cls, 'model')

        if _is_scoped_model(model):
            from dlux.utils import is_scope_enabled
            scope_enabled = is_scope_enabled()

            if not scope_enabled:
                # Add 'scope' to exclude
                exclude = kwargs.get('exclude', _table_meta_value(table_cls, 'exclude', ()) or ())
                if isinstance(exclude, list):
                    exclude = tuple(exclude)
                if 'scope' not in exclude:
                    kwargs['exclude'] = exclude + ('scope',)
            else:
                # Auto-add scope column if not already defined on the class
                has_scope_col = hasattr(table_cls, 'scope') or (
                    'scope' in (_table_meta_value(table_cls, 'fields', ()) or ())
                )
                if not has_scope_col:
                    extra = list(kwargs.get('extra_columns', []))
                    # Don't add if already in extra_columns
                    if not any(name == 'scope' for name, _ in extra):
                        from dlux.translations import current_strings
                        extra.append(('scope', tables.Column(verbose_name=current_strings().get('tbl_scope'))))
                        kwargs['extra_columns'] = extra

        # Audit + soft-delete columns. Excluded by default; ADDED here (as
        # extra_columns) when the viewer is permitted, so they appear on every
        # DluxTable — including project tables with an explicit Meta.fields that
        # never lists audit columns. Only added for models that actually have the
        # field and where it isn't already a declared column.
        deletion_ok = False
        try:
            from django.utils import timezone as _tz  # noqa: F401 (import guard)
            from dlux.utils.authorization import audit_fields_visible, soft_deleted_visible
            from dlux.system.constants import audit_column_names, deletion_column_names
            gate_user = getattr(request, 'user', None)
            audit_ok = audit_fields_visible(gate_user)
            deletion_ok = soft_deleted_visible(gate_user)
            audit_cols = audit_column_names()
            deletion_cols = deletion_column_names()
            wanted = [
                *(audit_cols if audit_ok else ()),
                *(deletion_cols if deletion_ok else ()),
            ]
            # The rule has to cut both ways. This block only ever ADDED columns, so
            # a table that declares an audit column itself — in Meta.fields or as a
            # declared column — was skipped on the way in and never excluded on the
            # way out: the column stayed visible whatever the setting said. Only
            # auto-generated tables hid correctly, because crud.py had already put
            # these in Meta.exclude for them.
            own_cols = getattr(table_cls, 'dlux_own_columns', ())
            unwanted = [
                *(() if audit_ok else (name for name in audit_cols if name not in own_cols)),
                *(() if deletion_ok else deletion_cols),
            ]
            if (wanted or unwanted) and model is not None:
                declared = set(getattr(table_cls, 'base_columns', {}) or {})
                declared |= set(_table_meta_value(table_cls, 'fields', ()) or ())
                extra = list(kwargs.get('extra_columns', []))
                have = {name for name, _ in extra}
                # Ensure these are not excluded (Meta or a prior branch may list them).
                exclude = kwargs.get('exclude', _table_meta_value(table_cls, 'exclude', ()) or ())
                exclude = tuple(exclude) if isinstance(exclude, (list, tuple)) else ()
                for _name in wanted:
                    if _name in declared or _name in have:
                        continue
                    try:
                        _mf = model._meta.get_field(_name)
                    except Exception:
                        continue
                    if _name in exclude:
                        exclude = tuple(x for x in exclude if x != _name)
                    _label = getattr(_mf, 'verbose_name', _name)
                    if _name in ('created_at', 'updated_at', 'deleted_at'):
                        extra.append((_name, tables.DateTimeColumn(verbose_name=_label, format='Y-m-d H:i')))
                    else:
                        extra.append((_name, tables.Column(verbose_name=_label, default='—')))
                    have.add(_name)
                # Hide the ones this viewer may not see, however they got there —
                # a declared column, a Meta.fields entry, or an extra_column added
                # earlier in this __init__. `exclude` removes a column whatever
                # declared it, which is the only handle that works for all three.
                for _name in unwanted:
                    extra = [(n, c) for n, c in extra if n != _name]
                    have.discard(_name)
                    if _name not in exclude:
                        exclude = exclude + (_name,)
                kwargs['extra_columns'] = extra
                kwargs['exclude'] = exclude
        except Exception:
            pass

        # Fields hidden from this viewer (`dlux_field_permissions`), whatever the column is
        # called: a column shows a field through its accessor, also one of a related record.
        # A table that names no model has the one of its rows.
        from dlux.access import declaring_models
        if declaring_models():
            if kwargs.get('extra_columns'):
                kwargs['extra_columns'] = list(kwargs['extra_columns'])
            args = _without_hidden_columns(table_cls, model, request, args, kwargs)

        # Dedicated row-actions column (three-dot trigger). Appended last so it
        # sits at the end of the table. Mode-driven: 'column' or 'both'. Must be
        # added before _original_init since extra_columns is consumed there.
        try:
            if _should_use_dlux_table(table_cls) and _should_enable_dlux_actions(table_cls):
                from .utils import get_system_config
                _row_actions_style = get_system_config().get('row_actions_style') or 'context'
                if _row_actions_style in ('column', 'both'):
                    extra = list(kwargs.get('extra_columns', []))
                    if not any(name == 'dlux_row_actions' for name, _ in extra):
                        extra.append(('dlux_row_actions', _build_dlux_row_actions_column()))
                        kwargs['extra_columns'] = extra
        except Exception:
            pass

        # The order of the rows is given at the end, by `dlux.utils.table_order`: django-tables2
        # drops a name that is no column.
        orders_rows, given_order = _should_use_dlux_table(table_cls), None
        if orders_rows:
            given_order = args[1] if len(args) > 1 else kwargs.pop('order_by', None)
            if len(args) > 1:
                args = (args[0], (), *args[2:])
            else:
                kwargs['order_by'] = ()

        from dlux.tables import DluxTable
        if isinstance(self, DluxTable):
            from dlux.middleware import get_current_user
            from dlux.utils.second_label_lists import show_in_page_language

            show_in_page_language(self, {**self.base_columns, **dict(kwargs.get('extra_columns') or ())},
                                  getattr(request, 'user', None) or get_current_user())

        _original_init(self, *args, **kwargs)

        # Framework-owned rendering path: adopt the Dlux template unless
        # the table explicitly points at a non-stock custom template or opts out.
        if _should_use_dlux_table(table_cls):
            try:
                self.template_name = _DLUX_TABLE_TEMPLATE
            except Exception:
                pass
            try:
                self._meta.template_name = _DLUX_TABLE_TEMPLATE
            except Exception:
                pass

        self.request = request
        if model_name:
            self.model_name = model_name
        self.dlux_density_locked = _is_valid_table_density(_table_meta_value(table_cls, 'dlux_density'))
        self.dlux_density = _resolve_table_density(request, table_cls)
        self.dlux_table_enabled = bool(_should_use_dlux_table(table_cls))
        self.dlux_per_page_options = _resolve_table_page_size_options(table_cls)
        self.dlux_per_page_field = _resolve_table_per_page_field(self)
        self.dlux_per_page = _resolve_table_page_size(request, self, table_cls)
        self.dlux_resizable_columns = _table_meta_value(table_cls, 'dlux_resizable_columns', True) is not False
        self.dlux_column_resize_key = _resolve_table_column_resize_key(self, table_cls)
        self.dlux_refresh_model = _resolve_table_refresh_model(table_cls)
        if show_footer is None:
            show_footer = _table_meta_value(table_cls, 'dlux_show_footer', True)
        # The footer owns every paging control, so a table without one must not
        # paginate: its later pages would have nothing left to reach them.
        self.dlux_show_footer = show_footer is not False
        self.dlux_marks_deleted = deletion_ok

        if self.dlux_table_enabled:
            try:
                self.attrs['class'] = _merge_class_tokens(
                    self.attrs.get('class', ''),
                    'table',
                    'table-hover',
                    'align-middle',
                    'dlux-data-table',
                )
            except Exception:
                pass

        if self.dlux_table_enabled and _should_enable_dlux_actions(table_cls):
            try:
                from .utils import get_system_config
                _row_actions_style = get_system_config().get('row_actions_style') or 'context'
                # Copy so we never mutate a row_attrs dict shared on the table class.
                self.row_attrs = dict(getattr(self, 'row_attrs', None) or {})
                # Right-click / long-press is wired via data-dlux-context; omit it
                # in pure 'column' mode so the three-dot button is the only trigger
                # (actively drop any marker baked into the table class).
                if _row_actions_style in ('context', 'both'):
                    self.row_attrs.setdefault('data-dlux-context', 'true')
                else:
                    self.row_attrs.pop('data-dlux-context', None)
                if 'data-dlux-actions' not in self.row_attrs:
                    def _default_actions(record, table=self):
                        try:
                            if hasattr(table, 'get_dlux_base_actions'):
                                base_actions = table.get_dlux_base_actions(record) or []
                            else:
                                base_actions = build_default_actions(table, record)
                            actions = base_actions
                            if hasattr(table, 'get_dlux_row_actions'):
                                actions = table.get_dlux_row_actions(record, copy.deepcopy(base_actions))
                                if actions is None:
                                    actions = base_actions
                            if table.request and getattr(table.request, 'user', None):
                                from .utils import filter_context_actions
                                actions = filter_context_actions(table.request.user, actions)
                            actions = _clean_context_menu_actions(actions)
                            return json.dumps(actions)
                        except Exception:
                            return "[]"

                    self.row_attrs['data-dlux-actions'] = _default_actions
            except Exception:
                pass

        if self.dlux_table_enabled and deletion_ok:
            self.row_attrs = dict(getattr(self, 'row_attrs', None) or {})
            self.row_attrs['class'] = _with_deleted_class(self.row_attrs.get('class', ''))

        # ── Universal Translation Logic ──
        from dlux.translations import get_strings, lazy_translator
        from .utils import get_system_config
        config = get_system_config()
        s = get_strings(overrides=config.get('translations'))

        # Model-qualified header keys let one table give a column a *distinct*
        # header without disturbing the shared generic key: e.g. the User table's
        # `is_active` reads `tbl_user_is_active` if defined, else falls back to the
        # generic `tbl_is_active`. Opt-in — define the qualified key to override.
        model_name = ''
        try:
            model_name = (self._meta.model._meta.model_name or '') if getattr(self._meta, 'model', None) else ''
        except Exception:
            model_name = ''

        # django-tables2: Translate column headers using a lazy proxy
        for name, column in self.columns.items():
            # BoundColumn.verbose_name is read-only, so we must patch the underlying Column object's verbose_name.
            # The underlying Column is shared across requests, so we wrap the string inside a Django lazy proxy
            # that translates dynamically using the current thread's language at render time.

            raw_vname = str(column.header) if column.header else name

            keys = []
            if model_name:
                keys += [f"tbl_{model_name}_{name}", f"label_{model_name}_{name}"]
            keys += [f"tbl_{name}", f"label_{name}", f"tbl_{raw_vname}", f"label_{raw_vname}", raw_vname]

            for k in keys:
                if k in s:
                    # Found a valid translation key. Wrap it in a lazy translator and attach to the underlying column.
                    column.column.verbose_name = lazy_translator(k, raw_vname)
                    break

        from .utils.table_columns import apply_table_column_overlay
        sorting = apply_table_column_overlay(self, config.get('tables_config'))
        if orders_rows:
            from .utils.table_order import apply_default_order
            if _table_meta_value(table_cls, 'dlux_default_order', True) is False:
                sorting = ()
            # Before the personal columns: a column that somebody hides for himself still counts.
            from dlux.middleware import get_current_user
            apply_default_order(self, sorting, given_order, user=getattr(request, 'user', None) or get_current_user(),
                                extra_columns=kwargs.get('extra_columns') or ())
        from .utils.user_table_columns import apply_user_table_columns
        apply_user_table_columns(self, config.get('tables_config'))

        # django-tables2: Translate context menu actions inside row_attrs
        if hasattr(self, 'row_attrs') and 'data-dlux-actions' in self.row_attrs:
            orig_actions = self.row_attrs['data-dlux-actions']
            if callable(orig_actions):
                def _translated_actions(record):
                    import json
                    try:
                        raw_json = orig_actions(record)
                        if not raw_json:
                            return raw_json
                        actions = json.loads(raw_json)
                        for act in actions:
                            if 'label' in act and isinstance(act['label'], str):
                                # Translate the label using the resolved translation dictionary `s`
                                act['label'] = str(s.get(act['label'], act['label']))
                        return json.dumps(actions)
                    except Exception:
                        return orig_actions(record)
                self.row_attrs['data-dlux-actions'] = _translated_actions

        if request is not None and self.dlux_table_enabled and not getattr(self, '_dlux_request_configured', False):
            try:
                tables.RequestConfig(request, paginate=self.dlux_show_footer).configure(self)
            except Exception:
                pass

    _patched_init._dlux_table_init_wrapped = True
    tables.Table.__init__ = _patched_init


def _patch_table_order():
    """A header click, however it reaches the rows, goes through ``dlux.utils.table_order``."""
    try:
        from django_tables2.data import TableListData, TableQuerysetData
    except ImportError:
        return
    for data_class in (TableQuerysetData, TableListData):
        original = data_class.order_by
        if getattr(original, '_dlux_table_order', False):
            continue

        def order_by(self, aliases, original=original):
            from dlux.utils.table_order import order_by_click

            if not order_by_click(self, aliases):
                original(self, aliases)

        order_by._dlux_table_order = True
        data_class.order_by = order_by


def _patch_table_date_cells():
    """Mark date cells, so a narrow table never breaks a line inside a date."""
    try:
        import django_tables2 as tables
    except ImportError:
        return
    original = tables.Table.get_column_class_names
    if getattr(original, '_dlux_date_cells', False):
        return

    def get_column_class_names(self, classes_set, bound_column):
        names = original(self, classes_set, bound_column)
        if isinstance(bound_column.column, (tables.DateColumn, tables.DateTimeColumn)):
            names = {*names, 'dlux-date-cell'}
        return names

    get_column_class_names._dlux_date_cells = True
    tables.Table.get_column_class_names = get_column_class_names


def _patch_requestconfig_configure():
    try:
        import django_tables2 as tables
    except ImportError:
        return

    from .utils.page_tables import note_table
    from .utils.table_order import keep_view_order, sort_by_address, visibility_changed

    _django_tables2_configure = tables.RequestConfig.configure

    def _original_configure(self, table):
        return sort_by_address(self, table, _django_tables2_configure)

    def _patched_configure(self, table):
        table_cls = type(table)
        request = getattr(self, 'request', None)
        if getattr(table, 'request', None) is None:
            table.request = request
        _note_query_fields(request, table)
        note_table(request, table)

        table.dlux_per_page_options = getattr(table, 'dlux_per_page_options', None) or _resolve_table_page_size_options(table_cls)
        table.dlux_per_page_field = getattr(table, 'dlux_per_page_field', None) or _resolve_table_per_page_field(table)

        original_paginate = getattr(self, 'paginate', None)
        if original_paginate is False and getattr(table, 'dlux_show_footer', True) is not False:
            keep_view_order(table)
        if original_paginate is False or getattr(table, 'dlux_show_footer', True) is False:
            table._dlux_request_configured = True
            _note_page_size(request, table)
            self.paginate = False
            try:
                return _original_configure(self, table)
            finally:
                self.paginate = original_paginate

        if original_paginate in (None, True):
            paginate = {}
        elif isinstance(original_paginate, dict):
            paginate = dict(original_paginate)
        else:
            paginate = {}

        table.dlux_per_page = _resolve_table_page_size(
            request,
            table,
            table_cls,
            explicit_default=paginate.get('per_page'),
        )
        paginate['per_page'] = table.dlux_per_page
        _note_page_size(request, table, table.dlux_per_page)

        self.paginate = paginate
        table._dlux_request_configured = True
        # RequestConfig rereads per_page after its defaults; pass the validated
        # size without changing the request shared with other tables or views.
        original_request = self.request
        self.request = copy.copy(request)
        self.request.GET = request.GET.copy()
        self.request.GET[table.prefixed_per_page_field] = str(table.dlux_per_page)
        try:
            return _original_configure(self, table)
        finally:
            self.paginate = original_paginate
            self.request = original_request
            table.request = original_request

    tables.RequestConfig.configure = _patched_configure

    def _telling(change):
        def changed(self, name):
            change(self, name)
            visibility_changed(self._table, name)
        return changed

    columns = tables.columns.BoundColumns
    columns.hide, columns.show = _telling(columns.hide), _telling(columns.show)


# ──────────────────────────────────────────────────────────
# 4. Global gettext patch
# ──────────────────────────────────────────────────────────

def _patch_django_gettext():
    """Patch Django's gettext, gettext_lazy, and pgettext to check DLUX_STRINGS first."""
    import django.utils.translation as translation
    from django.utils.functional import lazy
    
    _original_gettext = translation.gettext
    _original_pgettext = translation.pgettext
    
    def _patched_gettext(message):
        try:
            from dlux.translations import current_strings
            dlux_strings = current_strings()
            
            if message in dlux_strings:
                return dlux_strings[message]
                
            slug_key = str(message).lower().replace(' ', '_')
            if slug_key in dlux_strings:
                return dlux_strings[slug_key]
        except Exception:
            pass
        return _original_gettext(message)
        
    def _patched_pgettext(context, message):
        try:
            from dlux.translations import current_strings
            dlux_strings = current_strings()
            
            context_key = f"{context}_{message}".lower().replace(' ', '_')
            if context_key in dlux_strings:
                return dlux_strings[context_key]
                
            if message in dlux_strings:
                return dlux_strings[message]
                
            slug_key = str(message).lower().replace(' ', '_')
            if slug_key in dlux_strings:
                return dlux_strings[slug_key]
        except Exception:
            pass
        return _original_pgettext(context, message)

    translation.gettext = _patched_gettext
    if hasattr(translation, 'ugettext'):
        translation.ugettext = _patched_gettext
    
    translation.gettext_lazy = lazy(_patched_gettext, str)
    if hasattr(translation, 'ugettext_lazy'):
        translation.ugettext_lazy = lazy(_patched_gettext, str)
    
    translation.pgettext = _patched_pgettext
    translation.pgettext_lazy = lazy(_patched_pgettext, str)

# ──────────────────────────────────────────────────────────
# 5. Model Meta proxy patch
# ──────────────────────────────────────────────────────────

def _patch_model_meta():
    """Wrap model._meta.verbose_name and verbose_name_plural with lazy translators."""
    from django.apps import apps
    from dlux.translations import lazy_translator
    
    for model in apps.get_models():
        meta = model._meta
        
        singular_key = f"model_{meta.model_name}"
        plural_key = f"models_{meta.model_name}"

        # verbose_name: prefer the singular key, fall back to the plural key,
        # then the raw name — so a model translated with only one key still
        # resolves everywhere.
        raw_vn = str(meta.verbose_name) if meta.verbose_name else meta.model_name
        meta.verbose_name = lazy_translator(singular_key, raw_vn, fallback_keys=[plural_key])

        # verbose_name_plural: prefer the plural key, fall back to the singular
        # key, then the raw plural name (matches resolve_model_label order).
        raw_vnp = str(meta.verbose_name_plural) if meta.verbose_name_plural else f"{raw_vn}s"
        meta.verbose_name_plural = lazy_translator(plural_key, raw_vnp, fallback_keys=[singular_key])


# ──────────────────────────────────────────────────────────
def _patch_modelform_save_lookup():
    """Save a record a `DluxLookupField` invented, just before its parent.

    The field hands back an *unsaved* instance for a name that matched nothing,
    because validating a form must never write — a form failing a later rule
    would otherwise leave the record behind. Something has to write it before
    the parent is saved, though, or assigning it raises. Doing that here rather
    than in a mixin is what keeps a project's form free of a `save()` override:
    the field is declared, and nothing else is.
    """
    from django import forms as django_forms

    _original_save = django_forms.BaseModelForm.save

    def _patched_save(self, commit=True):
        pending = []
        for name, field in getattr(self, 'fields', {}).items():
            if not hasattr(field, 'create'):
                continue
            value = self.cleaned_data.get(name)
            if value is not None and getattr(value, 'pk', True) is None:
                pending.append((name, value))
        for name, value in pending:
            # Logged and recorded like any other create — a record appearing is
            # worth an audit trail — but not flashed at the actor. Adding it was
            # a side effect of saving this form, not a second thing they did,
            # and a banner for it reads as one.
            if not hasattr(value, '_dlux_notify_flash'):
                value._dlux_notify_flash = False
            value.save()
            self.cleaned_data[name] = value
            setattr(self.instance, name, value)
        return _original_save(self, commit=commit)

    if not getattr(django_forms.BaseModelForm.save, '_dlux_lookup_wrapped', False):
        _patched_save._dlux_lookup_wrapped = True
        django_forms.BaseModelForm.save = _patched_save


def _patch_blank_choice_label():
    """Django 6.1's ``- Select an option -`` in the viewer's language.

    Django reads ``django.db.models.fields.BLANK_CHOICE_LABEL`` each time a
    select is built and lets an app's ``ready()`` replace it. Its own ``ar``
    catalogue has no entry, so the strings table supplies ``blank_choice_label``.
    A label a project already replaced is left alone.
    """
    from django.db.models import fields
    from django.utils import translation
    from django.utils.functional import lazy

    original = getattr(fields, 'BLANK_CHOICE_LABEL', None)
    if original is None or getattr(original, '_dlux_blank_label', False):
        return
    with translation.override('en'):
        if str(original) != '- Select an option -':
            return

    def resolve():
        from dlux.translations import current_strings
        try:
            label = current_strings().get('blank_choice_label')
        except Exception:
            label = None
        return str(label or original)

    replacement = lazy(resolve, str)()
    try:
        replacement._dlux_blank_label = True
    except AttributeError:
        pass
    fields.BLANK_CHOICE_LABEL = replacement


# Entry point
# ──────────────────────────────────────────────────────────

_scoped_patches_applied = False


def apply_scoped_patches():
    """Apply all scope auto-injection patches once. AppConfig.ready() calls it, again when the installed apps are swapped."""
    global _scoped_patches_applied
    if _scoped_patches_applied:
        return
    _scoped_patches_applied = True
    _patch_modelform_init()
    _patch_modelform_save_lookup()
    from .forms.second_labels import patch_forms
    patch_forms()
    _patch_filterset_init()
    _patch_filterset_search()
    _patch_view_pages()
    _patch_table_init()
    _patch_table_order()
    _patch_table_date_cells()
    _patch_requestconfig_configure()
    logger.debug("dlux: Scope auto-injection patches applied.")

def apply_global_translation_patches():
    """Apply global monkey-patches for translations."""
    _patch_django_gettext()
    _patch_model_meta()
    _patch_blank_choice_label()
    logger.debug("dlux: Global translation patches applied.")
