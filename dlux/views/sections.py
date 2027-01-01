import inspect
import logging
from contextlib import contextmanager, nullcontext

from django import forms
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import router, transaction
from django.db.models import ProtectedError, RestrictedError
from django.http import Http404, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import render, redirect, get_object_or_404
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import conditional_escape
from django.utils.module_loading import import_string
from django.views import View
from crispy_forms.helper import FormHelper
from django_tables2 import RequestConfig

from .. import second_labels
from ..utils.authorization import hidden_fields as fields_hidden_from
from ..forms.builders import build_settings_toggle_field
from ..notifications import crud_message, notify
from ..utils import (
    is_scope_enabled,
    discover_section_models,
    resolve_model_by_name,
    resolve_form_class_for_model,
    has_related_records,
    collect_related_objects,
    get_model_classes,
    _get_m2m_through_defaults,
    _create_minimal_instance_from_post,
    can_manage_target_user,
    can_modify_target_user,
    get_user_scope,
    setup_filter_helper,
    _build_generic_filter_class,
    set_field_attrs,
    has_submit_button,
    is_framework_table,
    user_has_model_permission,
    user_has_section_manage_permission,
    user_has_section_view_permission,
    user_matches_permission_token,
    resolve_detail_field_label,
)
from ..utils.common import has_dlux_scope, read_json
from ..utils.discovery import hide_form_fields
from ..utils.markup import PlainSubmit
from ..utils.row_lock import locked
from ..utils.save_order import order_field
from ..system.constants import SETUP_STEP_COUNT
from ..translations import get_strings

User = get_user_model()
logger = logging.getLogger('dlux')
SECTION_FOOTER_BOOLEAN_NAMES = {'active', 'enabled', 'is_active', 'is_enabled'}


def _section_permission_denied(*, json_response=False):
    if json_response:
        return JsonResponse({'success': False, 'error': 'Permission denied'}, status=403)
    raise PermissionDenied


def _section_error(key, status):
    return JsonResponse({'success': False, 'error': get_strings().get(key)}, status=status)


def _notify_section_error(request, key, action):
    s = get_strings()
    notify.error(
        s.get(key),
        request=request,
        action=action,
        category='sections',
        metadata={'message_key': key},
    )


def _compact_section_form_fields(form):
    """Ensure textarea fields in section forms have compact 2-row height."""
    if not form or not hasattr(form, 'fields'):
        return
    for field in form.fields.values():
        if isinstance(field.widget, forms.Textarea):
            if field.widget.attrs.get('rows') in (None, 10, '10'):
                field.widget.attrs['rows'] = 2


def _manage_sections_url_from_params(params):
    url = reverse('manage_sections')
    if params:
        return f"{url}?{params.urlencode()}"
    return url


def _section_form_add_url(request, model_param):
    params = request.GET.copy()
    if model_param:
        params['model'] = model_param
    for key in ('id', 'page'):
        if key in params:
            del params[key]
    params['form'] = 'add'
    return _manage_sections_url_from_params(params)


def _section_form_cancel_url(request, model_param=None):
    params = request.GET.copy()
    if model_param:
        params['model'] = model_param
    for key in ('id', 'form', 'page'):
        if key in params:
            del params[key]
    return _manage_sections_url_from_params(params)


def _section_form_action_url(request, model_param):
    params = request.GET.copy()
    if model_param:
        params['model'] = model_param
    if 'page' in params:
        del params['page']
    return _manage_sections_url_from_params(params)


def _section_form_mode_label(ui_strings, instance, verbose_name):
    if instance and getattr(instance, 'pk', None):
        return f"{ui_strings.get('edit_label', 'Edit')} {instance}"
    return f"{ui_strings.get('add_label', 'Add')} {verbose_name}"


def _section_field_opted_into_footer(field):
    if any(bool(getattr(field, attr, False)) for attr in ('dlux_footer', 'footer', 'on_footer')):
        return True
    marker = field.widget.attrs.get('data-dlux-footer')
    return str(marker).strip().lower() in {'1', 'true', 'yes', 'on'}


def _is_section_footer_boolean(field_name, field):
    if not isinstance(field, forms.BooleanField):
        return False
    return field_name.lower() in SECTION_FOOTER_BOOLEAN_NAMES or _section_field_opted_into_footer(field)


def _section_form_actions_html(save_label, cancel_label, cancel_href=None):
    safe_save_label = conditional_escape(save_label)
    safe_cancel_label = conditional_escape(cancel_label)
    save_button = f"""
        <button type="submit" class="dlux-form-action dlux-form-action-primary" aria-label="{safe_save_label}" title="{safe_save_label}">
            <span class="dlux-form-action-icon"><i class="bi bi-check-lg" aria-hidden="true"></i></span>
            <span class="visually-hidden">{safe_save_label}</span>
        </button>
    """

    if cancel_href:
        safe_cancel_href = conditional_escape(cancel_href)
        cancel_button = f"""
            <a href="{safe_cancel_href}" class="dlux-form-action dlux-form-action-neutral" aria-label="{safe_cancel_label}" title="{safe_cancel_label}" data-dlux-section-cancel>
                <span class="dlux-form-action-icon"><i class="bi bi-x-lg" aria-hidden="true"></i></span>
                <span class="visually-hidden">{safe_cancel_label}</span>
            </a>
        """
        return f'<div class="dlux-form-actions">{save_button}{cancel_button}</div>'

    return f'<div class="dlux-form-actions">{save_button}</div>'


def _declared_section_footer_fields(form):
    names = []
    for bound_field in getattr(form, 'dlux_footer_bound_fields', ()) or ():
        name = getattr(bound_field, 'name', '')
        if name in form.fields and name not in names:
            names.append(name)
    return names


def _append_section_form_footer(form, footer_fields, cancel_url, save_label, cancel_label, *, include_actions=True):
    if getattr(form, '_dlux_section_footer_attached', False):
        return
    from crispy_forms.layout import Div, Layout

    from dlux.utils.markup import FinishedHTML

    if getattr(form.helper, 'layout', None) is None:
        form.helper.layout = Layout()
    footer_items = [
        build_settings_toggle_field(
            form, field_name,
            css_class="dlux-section-form-footer-toggle",
            fill_height=False,
        )
        for field_name in footer_fields
    ]
    if include_actions:
        footer_items.append(FinishedHTML(_section_form_actions_html(save_label, cancel_label, cancel_url)))
    if not footer_items:
        return
    form.helper.layout.fields.append(Div(*footer_items, css_class="dlux-section-form-footer"))
    form._dlux_section_footer_attached = True
    form._dlux_section_footer_has_actions = include_actions


def _normalize_section_model_token(value):
    raw = str(value or '').strip().lower()
    if not raw:
        return ''
    return raw


def _scope_filtered_modal_queryset(model, user):
    """The set the dynamic modal may resolve an object from.

    Scope first, then whatever the project registered — see `dlux.access`. Row
    ownership is not something dlux models, but this is the one lookup all three
    of edit, view and delete route through, so it is the place a project needs
    to reach. It used to reach it by wrapping this function from outside.
    """
    from ..access import apply_modal_queryset_filters
    from ..utils import restrict_log_rows

    queryset = restrict_log_rows(user, model, _scope_only_modal_queryset(model, user))
    return apply_modal_queryset_filters(queryset, user)


def _place_and_deletion(record):
    """What "Save order" and a deletion write in ``record`` while others have its window open, as this request read it."""
    names = {'deleted_at', 'deleted_by_id', getattr(order_field(type(record))[0], 'attname', None)}
    columns = [field.attname for field in record._meta.concrete_fields if field.attname in names]
    return {'pk': record.pk, **{name: getattr(record, name) for name in columns}}


class RecordGone(Http404):
    """Somebody has deleted the record that is being saved."""


def _record_gone(request, json_response=False):
    """Tells that the record to save is gone; to a person at the page, with the sections as they are by now."""
    if json_response:
        return _section_error('save_record_gone', 404)
    _notify_section_error(request, 'save_record_gone', 'section_gone')
    return redirect('manage_sections')


@contextmanager
def _one_save(record, read):
    """One transaction for a save of ``record`` and all that belongs to it, such as its texts in the other languages.

    ``read`` is what ``_place_and_deletion()`` said before the form changed the record, None for a new one, which
    nobody else can save. The row is locked until everything is stored. The save writes every column, so those of
    ``read`` get what they hold by now, unless this request changed them. Raises ``RecordGone`` when somebody has
    deleted the row meanwhile.
    """
    if read is None:
        yield
        return
    using = router.db_for_write(type(record), instance=record)
    with transaction.atomic(using=using):
        now = locked(type(record)._base_manager.using(using).filter(pk=read['pk'])).values(*read).first()
        if now is None or (now.get('deleted_at') and not read['deleted_at']):
            raise RecordGone
        for name in read.keys() - {'pk'}:
            if getattr(record, name) == read[name]:
                setattr(record, name, now[name])
        yield


def _section_rows(model, user):
    """The rows of a section model that ``user`` may read: the model's own manager, then the project's row filters."""
    from ..access import apply_modal_queryset_filters

    return apply_modal_queryset_filters(model._default_manager.all(), user)


def _scope_only_modal_queryset(model, user):
    queryset = model._default_manager.all()
    if not is_scope_enabled() or getattr(user, 'is_superuser', False):
        return queryset
    try:
        model._meta.get_field('scope')
    except Exception:
        return queryset
    user_scope = get_user_scope(user)
    if user_scope is None:
        return queryset.none()
    return queryset.filter(scope=user_scope)


def _definition_matches_model_token(definition, token):
    if not definition or not token:
        return False
    model = definition['model']
    candidates = {
        _normalize_section_model_token(definition.get('model_name')),
        _normalize_section_model_token(model._meta.label_lower),
        _normalize_section_model_token(model.__name__),
    }
    return token in candidates


def _get_section_registry():
    sections_by_token = {}
    subsections_by_token = {}
    subsection_fields_by_parent = {}

    for definition in discover_section_models(app_name=None, include_children=False):
        model = definition['model']
        section_tokens = {
            _normalize_section_model_token(definition['model_name']),
            _normalize_section_model_token(model._meta.label_lower),
            _normalize_section_model_token(model.__name__),
        }
        for token in section_tokens:
            if token:
                sections_by_token[token] = definition

        field_map = {}
        for subsection in definition.get('subsections', []):
            child_model = subsection['model']
            child_tokens = {
                _normalize_section_model_token(subsection['model_name']),
                _normalize_section_model_token(child_model._meta.label_lower),
                _normalize_section_model_token(child_model.__name__),
            }
            for token in child_tokens:
                if token:
                    subsections_by_token.setdefault(token, subsection)
            field_map[subsection['related_field']] = subsection

        for token in section_tokens:
            if token:
                subsection_fields_by_parent[token] = field_map

    return sections_by_token, subsections_by_token, subsection_fields_by_parent


def _resolve_allowed_section_definition(model_name):
    token = _normalize_section_model_token(model_name)
    sections_by_token, _, _ = _get_section_registry()
    return sections_by_token.get(token)


def _resolve_allowed_subsection_definition(model_name, parent_model_name=None, parent_field=None):
    token = _normalize_section_model_token(model_name)
    if not token:
        return None

    sections_by_token, subsections_by_token, subsection_fields_by_parent = _get_section_registry()
    parent_token = _normalize_section_model_token(parent_model_name)
    if parent_token:
        parent_definition = sections_by_token.get(parent_token)
        if not parent_definition:
            return None

        field_map = subsection_fields_by_parent.get(parent_token, {})
        if parent_field:
            subsection = field_map.get(parent_field)
            if subsection and _definition_matches_model_token(subsection, token):
                return subsection
            return None

        for subsection in field_map.values():
            if _definition_matches_model_token(subsection, token):
                return subsection
        return None

    return subsections_by_token.get(token)


# Section Management — Main dynamic CRUD view for all section and subsection models
@login_required
def core_models_view(request):
    """
    Manages section models dynamically discovered from the app.
    Uses ?model= query param with session fallback for tab persistence.
    """
    if request.method == 'POST':
        if not user_has_section_manage_permission(request.user):
            return _section_permission_denied()
    elif not user_has_section_view_permission(request.user):
        return _section_permission_denied()

    section_models = discover_section_models(app_name=None, include_children=False)
    
    models_map = {sm['model_name']: sm for sm in section_models}
    
    default_model = section_models[0]['model_name'] if section_models else None
    model_param = request.GET.get('model') or request.session.get('last_active_model', default_model)
    
    if model_param not in models_map:
        model_param = default_model
    
    if not model_param or not models_map:
        return render(request, 'dlux/sections/manage_sections.html', {
            'error': get_strings().get('sections_none'),
        })
    
    # Store in session only when user explicitly changes tab via GET param
    if request.GET.get('model'):
        request.session['last_active_model'] = model_param
    
    selected_data = models_map[model_param]
    selected_model = selected_data['model']
    ui_strings = get_strings()
    save_label = ui_strings.get('save', 'Save')
    cancel_label = ui_strings.get('cancel', 'Cancel')
    can_manage_sections = user_has_section_manage_permission(request.user)
    
    FormClass = selected_data['form_class']
    TableClass = selected_data['table_class']
    FilterClass = selected_data['filter_class']
    
    if not FormClass or not TableClass:
        return render(request, 'dlux/sections/manage_sections.html', {
            'error': ui_strings.get('err_section_not_loaded'),
            'active_model': model_param,
            'models': [{'name': sm['model_name'], 'verbose_name_plural': sm['verbose_name_plural'], 'count': _section_rows(sm['model'], request.user).count()} for sm in section_models],
        })
    
    instance_id = request.GET.get('id')
    instance = None
    if instance_id:
        try:
            instance = _section_rows(selected_model, request.user).get(pk=instance_id)
        except selected_model.DoesNotExist:
            if request.method == 'POST':
                # Saved without its record, the form would make a new one.
                return _record_gone(request)
            instance = None

    add_url = _section_form_add_url(request, model_param)
    cancel_url = _section_form_cancel_url(request, model_param)
    form_action_url = _section_form_action_url(request, model_param)
    section_form_open = (
        can_manage_sections
        and (
            request.method == 'POST'
            or bool(instance_id)
            or request.GET.get('form') == 'add'
        )
    )
    
    subsection_field_names = set()

    read = _place_and_deletion(instance) if instance else None
    form = FormClass(request.POST or None, instance=instance)
    set_field_attrs(form, request)
    _compact_section_form_fields(form)
    form_had_submit_button = has_submit_button(form)
    # Auto-create a crispy helper if the form doesn't define one (marks it for layout generation later)
    if not hasattr(form, "helper") or form.helper is None:
        form.helper = FormHelper()
        form.helper.form_tag = False
        form._auto_helper = True
    else:
        form.helper.form_tag = False
        if (
            not form_had_submit_button
            and not _declared_section_footer_fields(form)
            and not getattr(form.helper, "inputs", None)
        ):
            form.helper.add_input(PlainSubmit("submit", save_label, css_class="btn btn-primary rounded-pill"))

    # Soft-deleted rows are handled by the scoped manager itself: it includes
    # them transparently while a superadmin has the "show soft-deleted" review
    # mode on, and hides them otherwise. No view-level branch needed.
    queryset = _section_rows(selected_model, request.user)
    # Initialised because a section model need not declare a FilterSet, and both
    # the context and the ribbon read this either way.
    filter_obj = None
    if FilterClass:
        # Retain project-defined base restrictions without adopting its fields.
        queryset = FilterClass(None, queryset=queryset).qs
    SearchFilter = _build_generic_filter_class(selected_model, keyword_only=True)
    if SearchFilter:
        filter_obj = SearchFilter(request.GET or None, queryset=queryset)
        setup_filter_helper(filter_obj, request)
        queryset = filter_obj.qs
    
    # Introspect table __init__ to see if it accepts model_name kwarg or **kwargs
    try:
        sig = inspect.signature(TableClass.__init__)
        params = sig.parameters
        accepts_model_name = (
            "model_name" in params
            or any(p.kind == p.VAR_KEYWORD for p in params.values())
        )
    except (TypeError, ValueError):
        accepts_model_name = False

    # Pass model_name to constructor if supported, otherwise inject it as an attribute
    translations = ui_strings
    if accepts_model_name:
        table = TableClass(queryset, model_name=model_param, translations=translations, request=request)
    else:
        table = TableClass(queryset, translations=translations, request=request)
        if not hasattr(table, "model_name"):
            table.model_name = model_param
    table.dlux_section_actions = True
    RequestConfig(request).configure(table)

    # Merge 'scope' into existing excludes without duplicates for non-superusers
    if is_scope_enabled() and not request.user.is_superuser:
        existing_exclude = getattr(table, "exclude", None) or ()
        merged = list(dict.fromkeys(list(existing_exclude) + ["scope"]))
        table.exclude = tuple(merged)
    
    # Handle Subsections (Child Models)
    subsection_forms = []
    subsection_selects = []
    for sub in selected_data.get('subsections', []):
        child_model_name = sub['model_name']
        related_field = sub['related_field']
        child_model = sub['model']
        if related_field in fields_hidden_from(request.user, selected_model):
            continue

        if related_field not in form.fields:
            # Use the normal manager which applies scope filtering when enabled
            form.fields[related_field] = forms.ModelMultipleChoiceField(
                queryset=child_model._default_manager.all(),
                required=False,
                label=sub['verbose_name_plural'],
                widget=forms.CheckboxSelectMultiple(),
            )
        else:
            # Field exists - ensure it has the right queryset and widget
            form.fields[related_field].queryset = child_model._default_manager.all()
            form.fields[related_field].widget = forms.CheckboxSelectMultiple()
        
        # Sync widget choices with the field's queryset so CheckboxSelectMultiple renders correctly
        form.fields[related_field].widget.choices = form.fields[related_field].choices

        form.fields[related_field].modal_target = f"addSubsectionModal_{child_model_name}"

        if instance:
            try:
                rel_manager = getattr(instance, related_field, None)
                if rel_manager is not None:
                    form.fields[related_field].initial = list(
                        rel_manager.values_list('pk', flat=True)
                    )
            except Exception:
                pass

        # Determine which subsection items are "locked" (have dependencies elsewhere)
        locked_ids = []
        if instance:
            try:
                rel_manager = getattr(instance, related_field, None)
                if rel_manager is not None:
                    # Get the reverse accessor name so we can ignore the parent→child M2M itself
                    accessor = None
                    try:
                        field_obj = selected_model._meta.get_field(related_field)
                        accessor = field_obj.remote_field.get_accessor_name()
                    except Exception:
                        accessor = None

                    ignore = [accessor] if accessor else []
                    for child in rel_manager.all():
                        if has_related_records(child, ignore_relations=ignore):
                            locked_ids.append(str(child.pk))
            except Exception:
                locked_ids = []

        subsection_selects.append({
            'field': form[related_field],
            'locked_ids': locked_ids,
            'parent_model': model_param,
            'parent_id': instance.pk if instance else '',
            'parent_field': related_field,
            'child_model': child_model_name,
            'add_url': reverse('add_subsection'),
            'edit_url_template': reverse('edit_subsection', args=[0]).replace('/0/', '/{id}/'),
            'delete_url_template': reverse('delete_subsection', args=[0]).replace('/0/', '/{id}/'),
        })
        subsection_field_names.add(related_field)
        
        ChildForm = sub['form_class']
        child_form_instance = ChildForm()
        set_field_attrs(child_form_instance, request)
        _compact_section_form_fields(child_form_instance)
        
        # Override form action to generic add_subsection view
        target_url = reverse('add_subsection')
        if not hasattr(child_form_instance, 'helper') or child_form_instance.helper is None:
             child_form_instance.helper = FormHelper()
             child_form_instance.helper.form_tag = True
        else:
             child_form_instance.helper.form_tag = True
        child_form_instance.helper.form_action = f"{target_url}?model={child_model_name}&parent={model_param}"
        if not getattr(child_form_instance.helper, "inputs", None):
             child_form_instance.helper.add_input(PlainSubmit("submit", save_label, css_class="btn btn-primary rounded-pill"))

        subsection_forms.append({
            'name': child_model_name,
            'verbose_name': sub['verbose_name'],
            'form': child_form_instance
        })

    # Handle POST (after subsection fields are injected)
    if request.method == 'POST':
        if form.is_valid():
            saved_instance = form.save(commit=False)
            saved_instance._dlux_notify_source = 'generic_crud'
            saved_instance._dlux_notify_surface = 'sections'
            saved_instance._dlux_notify_route = request.resolver_match.url_name if request.resolver_match else ''
            try:
                with _one_save(saved_instance, read):
                    saved_instance.save()
                    if hasattr(form, 'save_m2m'):
                        form.save_m2m()
            except RecordGone:
                return _record_gone(request)
            # Manually set M2M subsection relations (with through_defaults for scoped through tables)
            for field_name in subsection_field_names:
                if field_name in form.cleaned_data:
                    try:
                        rel_manager = getattr(saved_instance, field_name)
                        through_defaults = _get_m2m_through_defaults(selected_model, field_name, request)
                        if through_defaults:
                            rel_manager.set(form.cleaned_data[field_name], through_defaults=through_defaults)
                        else:
                            rel_manager.set(form.cleaned_data[field_name])
                    except Exception:
                        pass
            return redirect('manage_sections')

    # For auto-generated helpers, build a custom 2-column layout.
    if getattr(form, "_auto_helper", False):
        from crispy_forms.layout import Layout, Row, Column, Field
        
        # Identify visible fields (excluding subsections which are handled separately)
        visible_fields = [
            f for f in form.fields 
            if f not in subsection_field_names 
            and not isinstance(form.fields[f].widget, forms.HiddenInput)
        ]
        footer_fields = [
            f for f in visible_fields
            if _is_section_footer_boolean(f, form.fields[f])
        ]
        grid_fields = [f for f in visible_fields if f not in footer_fields]
        
        layout_components = []
        
        hidden_fields = [
            f for f in form.fields 
            if isinstance(form.fields[f].widget, forms.HiddenInput)
        ]
        for hf in hidden_fields:
            layout_components.append(Field(hf))
            
        def chunked(iterable, n):
            return [iterable[i:i + n] for i in range(0, len(iterable), n)]
            
        field_chunks = chunked(grid_fields, 2)
        
        for chunk in field_chunks:
            row_content = [
                Column(Field(field_name), css_class="col-12 col-lg-6 dlux-section-form-field")
                for field_name in chunk
            ]
            layout_components.append(Row(*row_content, css_class="dlux-section-form-row"))

        form.helper.layout = Layout(*layout_components)
        _append_section_form_footer(form, footer_fields, cancel_url, save_label, cancel_label)
    else:
        declared_footer_fields = _declared_section_footer_fields(form)
        if declared_footer_fields:
            _append_section_form_footer(
                form, declared_footer_fields, cancel_url, save_label, cancel_label,
                include_actions=not form_had_submit_button,
            )

    # The header band, same as every other dlux list screen. Two things here are
    # unlike the others: the tabs *switch model* rather than narrow a queryset,
    # so they carry no lookup and `narrow()` correctly leaves the queryset alone;
    # and the active tab may come from the session rather than the query string,
    # which `default` expresses — an absent `?model=` falls back to it.
    from ..ribbon import RibbonAction, RibbonTab, build_ribbon, build_ribbon_tabs

    ribbon_tabs = build_ribbon_tabs(
        {
            'param': 'model',
            'default': model_param,
            'items': [
                RibbonTab(
                    key=sm['model_name'],
                    label=sm['verbose_name_plural'],
                    count=_section_rows(sm['model'], request.user).count(),
                )
                for sm in section_models
            ],
        },
        request=request,
    )
    # The title stays put while the tabs change: it says what the page is, and
    # the tab already says which section is open. It used to restate the model.
    ribbon = build_ribbon(
        filter_obj,
        request=request,
        title=ui_strings.get('manage_sections', 'Section Management'),
        title_icon='bi bi-diagram-3',
        primary=['keyword'],
        advanced=[],
        tabs=ribbon_tabs,
        actions=[
            RibbonAction(
                url=add_url,
                label=ui_strings.get('add_label', 'Add'),
                icon='bi bi-plus-lg',
                css_class='btn btn-primary',
                attrs={
                    'data-dlux-section-add': 'true',
                    'aria-controls': 'manageSectionFormPanel',
                    'aria-expanded': 'true' if section_form_open and not instance_id else 'false',
                },
            )
        ] if can_manage_sections else [],
    )

    context = {
        'ribbon': ribbon,
        'active_model': model_param,
        'models': [
            {
                'name': sm['model_name'], 
                'verbose_name_plural': sm['verbose_name_plural'],
                'count': _section_rows(sm['model'], request.user).count()
            } 
            for sm in section_models
        ],
        'form': form,
        'can_manage_sections': can_manage_sections,
        'section_form_open': section_form_open,
        'section_form_mode': 'edit' if instance else 'add',
        'section_form_title': _section_form_mode_label(ui_strings, instance, selected_data['verbose_name']),
        'section_form_add_url': add_url,
        'section_form_action_url': form_action_url,
        'filter': filter_obj,
        'table': table,
        'id': instance_id,
        'hide_form_buttons': (
            getattr(form, "_auto_helper", False)
            or getattr(form, "_dlux_section_footer_has_actions", False)
            or has_submit_button(form)
        ),
        # The form's action row always carries the dismiss, so the panel header
        # does not need one of its own. This says which row already has it.
        'form_actions_in_footer': getattr(form, '_dlux_section_footer_has_actions', False),
        'cancel_url': cancel_url,
        'verbose_name': selected_data['verbose_name'],
        'verbose_name_plural': selected_data['verbose_name_plural'],
        'subsection_forms': subsection_forms, # subsection forms for modals (kept outside main form)
        'subsection_selects': subsection_selects,
        'has_subsections': len(subsection_selects) > 0,
    }
    # Read by sections/js/manage_sections.js and the context-menu section manager.
    context['section_data'] = {
        'model': model_param,
        'editUrlTemplate': f"{reverse('manage_sections')}?model={model_param}&id={{id}}",
        'deleteUrl': reverse('delete_section'),
        'detailsUrl': reverse('get_section_details'),
        'hasSubsections': context['has_subsections'],
        'formMode': context['section_form_mode'],
        'formOpen': bool(section_form_open),
        'unsavedMessage': ui_strings.get('unsaved_changes_confirm', 'Discard unsaved section changes?'),
        'csrf': get_token(request),
    }

    return render(request, 'dlux/sections/manage_sections.html', context)

# Section Management — AJAX: adds a new subsection (child model) via modal
@login_required
def add_subsection(request):
    """
    Generic view to handle adding a new Subsection (child model) via modal.
    Expects ?model=child_model_name&parent=parent_model_name
    """
    is_ajax = (
        request.headers.get('x-requested-with') == 'XMLHttpRequest'
        or request.META.get('HTTP_X_REQUESTED_WITH') == 'XMLHttpRequest'
    )

    if not user_has_section_manage_permission(request.user):
        return _section_permission_denied(
            json_response=is_ajax
        )

    child_model_name = request.GET.get('model')
    parent_model_name = request.GET.get('parent')
    parent_id = request.GET.get('parent_id')
    parent_field = request.GET.get('parent_field')
    
    if parent_field:
        parent_definition = _resolve_allowed_section_definition(parent_model_name)
        if parent_definition and parent_field in fields_hidden_from(request.user, parent_definition['model']):
            return _section_permission_denied(json_response=is_ajax)

    if not child_model_name:
        _notify_section_error(request, 'err_subsection_id_missing', 'subsection_model_missing')
        return redirect('manage_sections')

    subsection_definition = _resolve_allowed_subsection_definition(
        child_model_name,
        parent_model_name=parent_model_name,
        parent_field=parent_field,
    )
    if not subsection_definition:
        if is_ajax:
            return _section_error('err_subsection_not_found', 404)
        _notify_section_error(request, 'err_subsection_not_found', 'subsection_not_found')
        return redirect('manage_sections')
    model = subsection_definition['model']
        
    # Resolve Form Class (consistent with discovery logic)
    form_class = resolve_form_class_for_model(model)
    
    if request.method == 'POST':
        form = form_class(request.POST)
        if form.is_valid():
            instance = form.save(commit=False)
            instance._dlux_notify_source = 'generic_crud'
            instance._dlux_notify_surface = 'subsection_modal'
            instance._dlux_notify_route = request.resolver_match.url_name if request.resolver_match else ''
            instance._dlux_notify_flash = False
            # created_by/updated_by auto-populated by ScopedModel.save()
            instance.save()

            if parent_model_name and parent_id and parent_field:
                try:
                    parent_definition = _resolve_allowed_section_definition(parent_model_name)
                    if parent_definition:
                        parent_model = parent_definition['model']
                        parent_instance = _section_rows(parent_model, request.user).get(pk=parent_id)
                        try:
                            rel_manager = getattr(parent_instance, parent_field)
                            through_defaults = _get_m2m_through_defaults(parent_model, parent_field, request)
                            if through_defaults:
                                rel_manager.add(instance, through_defaults=through_defaults)
                            else:
                                rel_manager.add(instance)
                        except Exception:
                            pass
                except Exception:
                    pass
            
            if is_ajax:
                return JsonResponse({'success': True, 'id': instance.pk, 'name': str(instance)})
                
            notify.success(crud_message(instance, 'create'), request=request, obj=instance, action='subsection_create', category='sections', persist=False)
        else:
            if is_ajax:
                return JsonResponse({'success': False, 'error': form.errors.as_text()})
            notify.error(f"{get_strings().get('err_subsection_add_failed')} {model._meta.verbose_name}.", request=request, action='subsection_create_invalid', category='sections')
    
    redirect_url = reverse('manage_sections')
    if parent_model_name:
        redirect_url += f"?model={parent_model_name}"
        
    return redirect(redirect_url)


# Section Management — AJAX: edits a subsection (child model) by pk
@login_required
def edit_subsection(request, pk):
    """
    Edit a subsection (child model) by pk.
    Expects ?model=child_model_name&parent=parent_model_name
    """
    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'
    if not user_has_section_manage_permission(request.user):
        return _section_permission_denied()

    child_model_name = request.GET.get('model', 'subaffiliate')
    parent_model_name = request.GET.get('parent', 'affiliate')
    
    subsection_definition = _resolve_allowed_subsection_definition(
        child_model_name,
        parent_model_name=parent_model_name,
    )
    if not subsection_definition:
        _notify_section_error(request, 'err_subsection_not_found', 'subsection_not_found')
        return redirect('manage_sections')
    model = subsection_definition['model']
    try:
        instance = _section_rows(model, request.user).get(pk=pk)
    except model.DoesNotExist:
        if request.method == 'POST':
            return _record_gone(request, json_response=is_ajax)
        _notify_section_error(request, 'err_subsection_not_found', 'subsection_not_found')
        return redirect('manage_sections')
    
    # Resolve Form Class (consistent with discovery logic)
    form_class = resolve_form_class_for_model(model)
    
    if request.method == 'POST':
        read = _place_and_deletion(instance)
        form = form_class(request.POST, instance=instance)
        if form.is_valid():
            saved = form.save(commit=False)
            saved._dlux_notify_source = 'generic_crud'
            saved._dlux_notify_surface = 'subsection_modal'
            saved._dlux_notify_route = request.resolver_match.url_name if request.resolver_match else ''
            saved._dlux_notify_flash = False
            # created_by/updated_by auto-populated by ScopedModel.save()
            try:
                with _one_save(saved, read):
                    saved.save()
            except RecordGone:
                return _record_gone(request, json_response=is_ajax)
            
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'success': True, 'id': saved.pk, 'name': str(saved)})
                
            notify.success(crud_message(saved, 'update'), request=request, obj=saved, action='subsection_update', category='sections', persist=False)
        else:
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'success': False, 'error': form.errors.as_text()})
            notify.error(f"{get_strings().get('err_subsection_edit_failed')} {model._meta.verbose_name}.", request=request, action='subsection_update_invalid', category='sections')
    
    redirect_url = reverse('manage_sections')
    if parent_model_name:
        redirect_url += f"?model={parent_model_name}"
    return redirect(redirect_url)


# Section Management — AJAX: deletes a subsection with related-record safety check
@login_required
def delete_subsection(request, pk):
    """
    Delete a subsection (child model) by pk.
    Checks for related records before deletion.
    """
    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'
    if not user_has_section_manage_permission(request.user):
        return _section_permission_denied()

    child_model_name = request.GET.get('model', 'subaffiliate')
    parent_model_name = request.GET.get('parent', 'affiliate')
    
    subsection_definition = _resolve_allowed_subsection_definition(
        child_model_name,
        parent_model_name=parent_model_name,
    )
    if not subsection_definition:
        _notify_section_error(request, 'err_subsection_not_found', 'subsection_not_found')
        return redirect('manage_sections')
    model = subsection_definition['model']
    try:
        instance = _section_rows(model, request.user).get(pk=pk)
    except model.DoesNotExist:
        if is_ajax:
            return _section_error('err_subsection_not_found', 404)
        _notify_section_error(request, 'err_subsection_not_found', 'subsection_not_found')
        return redirect('manage_sections')
    
    if request.method == 'POST':
        related_objects = collect_related_objects(
            instance,
            ignore_relations=['affiliates', 'affiliatedepartment_set'], user=request.user,
        )
        if related_objects:
            s = get_strings()
            if is_ajax:
                return JsonResponse({
                    'success': False,
                    'error': s.get('err_cannot_delete_related'),
                    'related': related_objects,
                })
            notify.error(
                s.get('err_cannot_delete_related'),
                request=request,
                obj=instance,
                action='subsection_delete_blocked',
                category='sections',
                metadata={'message_key': 'err_cannot_delete_related'},
            )
        else:
            message = crud_message(instance, 'delete')
            instance._dlux_notify_source = 'generic_crud'
            instance._dlux_notify_surface = 'subsection_modal'
            instance._dlux_notify_route = request.resolver_match.url_name if request.resolver_match else ''
            instance._dlux_notify_flash = False
            instance.delete()
            if is_ajax:
                return JsonResponse({'success': True})
            notify.success(message, request=request, action='subsection_delete', category='sections', persist=False)
    
    redirect_url = reverse('manage_sections')
    if parent_model_name:
        redirect_url += f"?model={parent_model_name}"
    return redirect(redirect_url)


# Section Management — AJAX: deletes a main section model by pk
@login_required
def delete_section(request):
    """
    Delete a section (main model) by pk via AJAX.
    Returns JSON response.
    """
    if not user_has_section_manage_permission(request.user):
        return _section_permission_denied(json_response=True)

    if request.method != 'POST':
        return _section_error('err_invalid_method', 405)
    
    try:
        data = read_json(request.body)
        model_name = data.get('model')
        pk = data.get('pk')
    except ValueError:
        return _section_error('err_section_request', 400)
    
    if not model_name or not pk:
        return _section_error('err_section_request', 400)
    
    section_definition = _resolve_allowed_section_definition(model_name)
    if not section_definition:
        return _section_error('err_section_not_found', 404)
    model = section_definition['model']
    
    try:
        instance = _section_rows(model, request.user).get(pk=pk)
    except model.DoesNotExist:
        return _section_error('err_section_item_not_found', 404)
    
    # Use generic helper to find WHAT is related
    related_objects = collect_related_objects(instance, user=request.user)
    
    if related_objects:
        return JsonResponse({
            'success': False, 
            'error': get_strings().get('err_cannot_delete_related'),
            'related': related_objects # Structured dict of blocking items
        }, status=200)
    
    message = crud_message(instance, 'delete')
    try:
        instance._dlux_notify_source = 'context_menu'
        instance._dlux_notify_surface = 'section_delete'
        instance._dlux_notify_route = request.resolver_match.url_name if request.resolver_match else ''
        instance.delete()
    except ProtectedError:
        logger.exception("Protected delete blocked for section %s pk=%s", model_name, pk)
        # Fallback if collect_related_objects missed something
        return _section_error('err_cannot_delete_related', 200)
    except Exception:
        logger.exception("Unexpected section delete failure for %s pk=%s", model_name, pk)
        return _section_error('err_section_delete_failed', 200)
    
    return JsonResponse({'success': True, 'message': message})


# Section Management — AJAX: Smart View returns section details and related objects
@login_required
def get_section_details(request):
    """
    Get section details and related objects via AJAX (Smart View).
    Returns JSON with fields and related lists.
    """
    if not user_has_section_view_permission(request.user):
        return _section_permission_denied(json_response=True)

    try:
        model_name = request.GET.get('model')
        pk = request.GET.get('pk')
        
        if not model_name or not pk:
            return _section_error('err_section_request', 400)
        
        section_definition = _resolve_allowed_section_definition(model_name)
        if not section_definition:
            return _section_error('err_section_not_found', 404)
        model = section_definition['model']
        
        try:
            instance = _section_rows(model, request.user).get(pk=pk)
        except model.DoesNotExist:
            return _section_error('err_section_item_not_found', 404)
        
        fields_data = {}
        exclude_fields = ['id', 'created_at', 'updated_at', 'created_by', 'updated_by', 'deleted_at', 'deleted_by', 'scope', 'polymorphic_ctype', 'password']
        hidden = fields_hidden_from(request.user, model)
        exclude_fields += hidden
        
        for field in model._meta.fields:
            if field.name not in exclude_fields:
                try:
                    val = getattr(instance, field.name)
                    if hasattr(instance, f"get_{field.name}_display"):
                         val = getattr(instance, f"get_{field.name}_display")()
                    else:
                        val = second_labels.shown(request.user, instance, field.name, val)
                    label = resolve_detail_field_label(instance, field, request=request)
                    fields_data[str(label)] = str(val) if val is not None else ""
                except:
                    pass

        related_objects = {name: rows for name, rows in collect_related_objects(instance, user=request.user).items() if rows}
        
        return JsonResponse({
            'success': True,
            'title': second_labels.text_of(request.user, instance),
            'fields': fields_data,
            'related': related_objects
        })
    except Exception:
        logger.exception("Unexpected section details failure")
        return JsonResponse({
            'success': False,
            'error': 'Unable to load section details.',
        }, status=500)


# Dynamic Modal CRUD — Universal class-based view for managing any model via AJAX modals
class DynamicModalManagerView(LoginRequiredMixin, View):
    """
    Universal Class-based View for managing any model via AJAX Modals.
    Returns JSON with rendered HTML for list and form.
    """
    model = None
    form_class = None  # Optional: override the form discovered by get_model_classes
    show_table = True  # Set False to render form-only (no table/filter)
    show_form = True   # Set False to render table-only (no form)
    template_name = None  # Optional: override the default combined template

    # Stacked manager mode: one route, three surfaces (list -> form/detail),
    # each drawn under its own Ribbon and each replacing the modal's contents
    # rather than the page behind it. The route must not take a pk in its path:
    # a record is addressed as `?id=<pk>`, and a new one as `?action=add`.
    manager = False
    manager_title = ''
    manager_subtitle = ''
    manager_icon = ''
    manager_add_label = ''

    def _get_form_kwargs(self, form_class):
        """Introspect form __init__/__new__ and pass user/request if accepted."""
        import inspect
        extra = {}

        # Check both __init__ and __new__ (UserModalForm uses __new__)
        for method in (form_class.__init__, getattr(form_class, '__new__', None)):
            if method is None:
                continue
            try:
                sig = inspect.signature(method)
            except (ValueError, TypeError):
                continue

            params = sig.parameters
            accepts_var_kwargs = any(
                param.kind == inspect.Parameter.VAR_KEYWORD
                for param in params.values()
            )

            # Pass user if explicitly named as a parameter
            if 'user' in params or accepts_var_kwargs:
                extra.setdefault('user', self.request.user)

            # Pass request ONLY when explicitly named (not via **kwargs to avoid breaking forms)
            if 'request' in params:
                extra.setdefault('request', self.request)

        return extra

    def _resolve_route_name(self):
        match = getattr(self.request, 'resolver_match', None)
        return getattr(match, 'url_name', None)

    def _resolve_manager_surface(self):
        """Which of the manager's three surfaces this request asks for."""
        if not self.manager:
            return ''
        pk = self.kwargs.get('pk') or self.request.GET.get('id')
        has_record = bool(pk and pk != 'new')
        if has_record and self.request.GET.get('action') == 'view':
            return 'detail'
        if has_record or self.request.GET.get('action') == 'add':
            return 'form'
        return 'list'

    def _resolve_modal_surface(self, model):
        action = self.request.GET.get('action')
        show_table = self.show_table if action != 'view' else False
        show_form = self.show_form if action != 'view' else False

        if self.manager:
            surface = self._resolve_manager_surface()
            return action, surface == 'list', surface == 'form'

        if self._is_system_settings_model(model):
            show_table = False
            show_form = True

        return action, show_table, show_form

    def _should_refresh_parent_after_save(self, model, form):
        if self._should_add_more_after_save(form):
            return False
        # A manager modal is self-contained: a save returns to its own list.
        if self.manager:
            return False
        explicit = getattr(form, 'refresh_parent', None)
        if explicit is not None:
            return bool(explicit)
        _, show_table, _ = self._resolve_modal_surface(model)
        return not show_table

    def _saved_model_key(self, model, obj, form):
        """The model whose tables may be redrawn without a page load, or ``''``.

        A form that needs the whole page again sets ``refresh_parent = 'page'``.
        Someone editing their own account does too: their name and what they may
        see are all over the page.
        """
        from ..patches import model_refresh_key

        target_user = self._resolve_target_user(model, obj)
        if (getattr(form, 'refresh_parent', None) == 'page' or self._is_system_settings_model(model)
                or (target_user is not None and target_user.pk == self.request.user.pk)):
            return ''
        return model_refresh_key(model)

    def _should_add_more_after_save(self, form):
        """Whether to reopen a fresh form after a successful save.

        Read the VALUE of `save_add_more`, never merely its presence. The modal
        submits with `new FormData(form)`, which never carries the clicked submit
        button's name — and `syncModalFooter()` moves the action bar out of the
        form anyway — so the only way this key reaches the server is a hidden
        input that is present on every submit, including a plain Save. Testing
        presence therefore made every save behave as "save and add more".
        """
        posted = getattr(self.request, 'POST', {})
        explicit = posted.get('save_add_more') if hasattr(posted, 'get') else None
        return bool(getattr(form, 'add_more', False) or str(explicit or '').strip())

    def _is_user_model(self, model):
        return bool(model and issubclass(model, User))

    def _is_profile_model(self, model):
        return bool(
            model
            and model._meta.app_label == 'dlux'
            and model._meta.model_name == 'profile'
        )

    def _resolve_target_user(self, model, instance=None):
        if instance is None:
            return None
        if self._is_user_model(model):
            return instance
        if self._is_profile_model(model):
            return getattr(instance, 'user', None)
        return None

    def _user_modal_access(self, target_user, *, mutating, creating=False):
        actor = self.request.user
        if not mutating:
            return can_manage_target_user(actor, target_user)
        if target_user is not None and target_user.pk == getattr(actor, 'pk', None):
            return can_manage_target_user(actor, target_user)
        required = 'auth.add_user' if creating else 'auth.change_user'
        if not user_matches_permission_token(actor, required):
            return False
        return can_modify_target_user(actor, target_user)

    def _has_special_modal_access(self, model, instance=None, *, mutating=False):
        route_name = self._resolve_route_name()
        if self._is_system_settings_model(model):
            return self.request.user.is_superuser

        if route_name == 'modal_profile_edit':
            return bool(instance and instance.pk == self.request.user.pk)
        if route_name in {'modal_user', 'modal_user_edit', 'modal_user_permissions'} or self._is_user_model(model):
            return self._user_modal_access(instance, mutating=mutating, creating=instance is None)

        target_user = self._resolve_target_user(model, instance=instance)
        if target_user is not None:
            return self._user_modal_access(target_user, mutating=mutating)

        return None

    def _is_undeclared_account_surface(self, model, *, show_form):
        """Whether a user or profile would open on an auto-built form, table or detail.

        Those carry every column, including the superuser flag, the password hash,
        the scope and the 2FA switches. Accounts open only through a view that names
        its own form or, without a form, its own template.
        """
        if not (self._is_user_model(model) or self._is_profile_model(model)):
            return False
        return not (self.form_class if show_form else self.template_name)

    def _guard_model_access(self, model, instance=None, *, show_table=False, show_form=False, action=None):
        if self._is_undeclared_account_surface(model, show_form=show_form):
            return False
        # A view that names its model has decided what it shows, and one that names its form
        # or template has as far as that goes.
        if not (self.model or (self.form_class if show_form else self.template_name)) and is_framework_table(model):
            return False
        mutating = bool(show_form) or action in {'add', 'change', 'delete'}
        special_access = self._has_special_modal_access(model, instance=instance, mutating=mutating)
        if special_access is not None:
            return special_access

        required_actions = set()
        if show_table or action == 'view' or (not show_form and not show_table):
            required_actions.add('view')
        if show_form:
            required_actions.add('change' if instance else 'add')

        return all(self._has_model_action_permission(model, perm_action) for perm_action in required_actions)

    def _has_model_action_permission(self, model, action):
        if getattr(model, 'is_section', False):
            if action == 'view':
                return user_has_section_view_permission(self.request.user)
            if action in {'add', 'change', 'delete'}:
                return user_has_section_manage_permission(self.request.user)
        return user_has_model_permission(self.request.user, model, action)

    def _build_manager_ribbon(self, model, surface, instance=None):
        """The manager modal's own header: title, description and its actions.

        The list carries Add; a record's form and detail carry Back, and detail
        also carries Edit. Both navigate inside the modal — `data-dlux-modal-nav`
        loads a surface without disturbing the list the modal came from, and
        `dynamic-back-btn` returns to it.
        """
        from ..ribbon import build_action, build_ribbon

        request = self.request
        s = get_strings()
        base_url = request.path
        manager_title = self.manager_title or str(model._meta.verbose_name_plural)
        add_label = self.manager_add_label or s.get('btn_add_new', 'Add')
        specs = []

        if surface == 'list':
            title = manager_title
            subtitle = self.manager_subtitle
            if self._has_model_action_permission(model, 'add'):
                specs.append({
                    'label': add_label,
                    'icon': 'bi bi-plus-lg',
                    'css_class': 'btn btn-success rounded-pill',
                    'attrs': {'data-dlux-modal-nav': '', 'data-url': f'{base_url}?action=add'},
                })
        else:
            title = second_labels.text_of(request.user, instance) if instance else add_label
            subtitle = manager_title
            if surface == 'detail' and instance and self._has_model_action_permission(model, 'change'):
                specs.append({
                    'label': s.get('btn_edit', 'Edit'),
                    'icon': 'bi bi-pencil-square',
                    'css_class': 'btn btn-primary rounded-pill',
                    'attrs': {'data-dlux-modal-nav': '', 'data-url': f'{base_url}?id={instance.pk}'},
                })
            specs.append({
                'label': s.get('back_to_list', 'Back to List'),
                'icon': 'bi bi-arrow-left',
                'css_class': 'btn btn-outline-secondary rounded-pill dlux-back-link dynamic-back-btn',
            })

        actions = [action for action in (build_action(spec, request=request) for spec in specs) if action]
        return build_ribbon(
            None,
            request=request,
            title=title,
            subtitle=subtitle,
            title_icon=self.manager_icon,
            actions=actions,
        )

    def _window_form(self, model, classes):
        """The form class. A System Settings window holds only the step in its address."""
        form_class = self.form_class or classes['form']
        if self._is_system_settings_model(model):
            # By name: a step lists pages and tables, and those come from the views.
            window_form = import_string('dlux.forms.settings_steps.settings_window_form')
            return window_form(self._get_wizard_initial_step(model), form_class)
        return form_class

    def _build_form(self, form_class, *args, **kwargs):
        """
        Safely instantiate a form, injecting user/request only when accepted.
        Falls back to instantiation without extra kwargs if they cause errors.
        """
        extra_kwargs = self._get_form_kwargs(form_class)
        merged = {**kwargs, **extra_kwargs}
        try:
            form = form_class(*args, **merged)
        except TypeError:
            # Form doesn't accept the extra kwargs — retry without them
            form = form_class(*args, **kwargs)
        hide_form_fields(form, self.request.user)
        _compact_section_form_fields(form)
        from ..files.forms import apply_document_file_fields

        apply_document_file_fields(form)
        return form

    def get_model(self):
        if self.model:
            return self.model
        
        app_label = self.kwargs.get('app_label')
        model_name = self.kwargs.get('model_name')
        if app_label and model_name:
            try:
                return apps.get_model(app_label, model_name)
            except (LookupError, ValueError):
                pass
        
        model_name = self.request.GET.get('model')
        if model_name:
            return resolve_model_by_name(model_name)
        return None

    def _is_system_settings_model(self, model):
        return bool(model and model._meta.app_label == 'dlux' and model.__name__ == 'SystemSettings')

    @staticmethod
    def _ask_for_password(form):
        """Not the form again: it would come back without the secrets typed into it."""
        from ..forms.settings_password import password_question

        return password_question(form.password_refusal, status=200)

    @staticmethod
    def _window_refused(form):
        """Not the form again: what was typed stays in the window, to be taken over by hand."""
        return JsonResponse({'success': False, 'error': form.window_refusal}, status=409)

    def _get_record(self, model, pk):
        """The record the window is about; System Settings has one row, whatever the address says."""
        rows = _scope_filtered_modal_queryset(model, self.request.user)
        if self._is_system_settings_model(model):
            return rows.first()
        return get_object_or_404(rows, pk=pk) if pk and pk != 'new' else None

    def _get_wizard_initial_step(self, model):
        if not self._is_system_settings_model(model):
            return None

        raw_step = self.request.GET.get('step')
        try:
            step = int(raw_step)
        except (TypeError, ValueError):
            return None

        if 0 <= step < SETUP_STEP_COUNT:
            return step
        return None

    def get(self, request, *args, **kwargs):
        model = self.get_model()
        if not model:
            return JsonResponse({'error': 'Model not found'}, status=404)

        pk = kwargs.get('pk') or request.GET.get('id')
        instance = self._get_record(model, pk)

        action, show_table, show_form = self._resolve_modal_surface(model)
        if not self._guard_model_access(model, instance=instance, show_table=show_table, show_form=show_form, action=action):
            return JsonResponse({'error': 'Permission denied'}, status=403)

        classes = get_model_classes(model._meta.model_name, app_label=model._meta.app_label)
        if not classes:
            return JsonResponse({'error': 'Failed to resolve classes'}, status=500)

        table = None
        f = None
        
        if show_table:
            queryset = _scope_filtered_modal_queryset(model, request.user)
            if classes['filter']:
                f = classes['filter'](request.GET, queryset=queryset)
                from dlux.utils import setup_filter_helper
                setup_filter_helper(f, request)
                queryset = f.qs

            # A modal has no room for the footer toolbar, and its paging links
            # would navigate the page underneath, so the modal table renders
            # unpaginated with no footer.
            table = classes['table'](queryset, request=request, dlux_show_footer=False)
            # Marker for templates to know it's a modal context
            table.is_dynamic_modal = True
            if self.manager:
                # Rows address the manager's own surfaces, so opening one stays
                # inside this modal instead of reaching for the record fallback.
                table.dlux_modal_manager_url = request.path
                if getattr(model, 'is_section', False):
                    table.dlux_section_actions = True

            RequestConfig(request, paginate=False).configure(table)

        form = None
        if show_form:
            form = self._build_form(self._window_form(model, classes), instance=instance)
        
        context = {
            'model': model,
            'table': table,
            'form': form,
            'filter': f,
            'instance': instance,
            'object': instance,  # Django convention alias
            'DLUX_STRINGS': get_strings(),
            'hide_form_buttons': getattr(form, "_auto_helper", False) or has_submit_button(form),
            'wizard_initial_step': self._get_wizard_initial_step(model),
            # Sticky-forms markers. Create only: refilling an existing record
            # from a different one would be data loss. Template variables cannot
            # read `_meta` (leading underscore), so resolve them here.
            'sticky_app_label': '' if instance else model._meta.app_label,
            'sticky_model_name': '' if instance else model._meta.model_name,
        }

        # Auto-merge model-defined modal context (convention: get_modal_context)
        if instance and hasattr(instance, 'get_modal_context'):
            extra = instance.get_modal_context()
            if isinstance(extra, dict):
                context.update(extra)
            if isinstance(instance, apps.get_model('dlux', 'ActivityLog')) and context.get('related_object') is not None:
                from ..api.introspection import readable_record
                context['related_object'] = readable_record(request.user, context['related_object'])
        
        tpl = self.template_name

        if self.manager:
            surface = self._resolve_manager_surface()
            context['ribbon'] = self._build_manager_ribbon(model, surface, instance=instance)
            if surface == 'detail':
                from dlux.utils import _build_generic_detail_context
                context['auto_detail_fields'] = _build_generic_detail_context(instance, request)
            if not tpl:
                tpl = 'dlux/helpers/modal_manager.html'

        # 6. Fallback to AutoDetail View if form/table are disabled and no template is provided
        if not show_form and not show_table and not tpl:
            if instance is None:
                return JsonResponse({'error': 'Record not found'}, status=404)
            from dlux.utils import _build_generic_detail_context
            context['auto_detail_fields'] = _build_generic_detail_context(instance, request)
            tpl = 'dlux/helpers/dynamic_modal_detail.html'
            
        if not tpl:
            tpl = 'dlux/helpers/dynamic_modal_combined.html'
            
        html = render_to_string(tpl, context, request=request)
        # As \uXXXX escapes, Arabic takes three times the bytes.
        return JsonResponse({'html': html}, json_dumps_params={'ensure_ascii': False})

    def post(self, request, *args, **kwargs):
        model = self.get_model()
        if not model:
            return JsonResponse({'error': 'Model not found'}, status=404)

        try:
            instance = self._get_record(model, kwargs.get('pk') or request.GET.get('id'))
        except Http404:
            return _section_error('save_record_gone', 404)

        if not self._guard_model_access(model, instance=instance, show_form=True):
            return JsonResponse({'error': 'Permission denied'}, status=403)

        classes = get_model_classes(model._meta.model_name, app_label=model._meta.app_label)
        form_class = self._window_form(model, classes)
        # Read before the form binds: validation already puts the new upload on the instance.
        from ..files.forms import document_file_names
        from ..files.registry import document_file_fields

        previous_files = document_file_names(instance) if instance else {
            spec.field_name: '' for spec in document_file_fields(model)
        }
        read = _place_and_deletion(instance) if instance else None
        form = self._build_form(form_class, request.POST, request.FILES, instance=instance)
        if hasattr(form, 'refuse_window') and form.refuse_window():
            return self._window_refused(form)

        if form.is_valid():
            from ..files.forms import record_document_file_uploads

            try:
                # Registered document files keep the record and its file history in one transaction.
                with transaction.atomic() if previous_files else nullcontext():
                    # Forms with handles_save=True manage their own save cycle
                    if getattr(form, 'handles_save', False):
                        obj = form.save(commit=True)
                    else:
                        obj = form.save(commit=False)
                        obj._dlux_notify_source = 'generic_crud'
                        obj._dlux_notify_surface = 'dynamic_modal'
                        obj._dlux_notify_route = request.resolver_match.url_name if request.resolver_match else ''
                        # created_by/updated_by auto-populated by ScopedModel.save()

                        # Scope forced for non-superusers
                        if is_scope_enabled() and has_dlux_scope(type(obj)):
                            user_scope = getattr(getattr(request.user, 'profile', None), 'scope', None)
                            if user_scope and not request.user.is_superuser:
                                obj.scope = user_scope

                        with _one_save(obj, read):
                            obj.save()
                            form.save_m2m()
                    if previous_files:
                        record_document_file_uploads(obj, previous_files, user=request.user)
            except ValidationError:
                if getattr(form, 'password_refusal', ''):
                    return self._ask_for_password(form)
                if getattr(form, 'window_refusal', ''):
                    return self._window_refused(form)
                if not form.errors:
                    raise
                # Refused on the row as it is by now: the form names the reason below.
            except RecordGone:
                return _section_error('save_record_gone', 404)
            except ValueError as exc:
                if not previous_files:
                    raise
                logger.warning('Document file save failed; database changes rolled back.', exc_info=True)
                return JsonResponse({'success': False, 'error': str(exc)}, status=400)
            else:
                answer = {
                    'success': True,
                    'refresh_parent': self._should_refresh_parent_after_save(model, form),
                    'add_more': self._should_add_more_after_save(form),
                    'saved_model': self._saved_model_key(model, obj, form),
                }
                if hasattr(form, 'refuse_window'):
                    answer['settings_mark'] = form.stored_mark
                return JsonResponse(answer)
        
        if getattr(form, 'password_refusal', ''):
            return self._ask_for_password(form)

        context = {
            'model': model,
            'form': form,
            'instance': instance,
            'DLUX_STRINGS': get_strings(),
            'hide_form_buttons': getattr(form, "_auto_helper", False) or has_submit_button(form),
            'wizard_initial_step': self._get_wizard_initial_step(model),
            # Sticky-forms markers. Create only: refilling an existing record
            # from a different one would be data loss. Template variables cannot
            # read `_meta` (leading underscore), so resolve them here.
            'sticky_app_label': '' if instance else model._meta.app_label,
            'sticky_model_name': '' if instance else model._meta.model_name,
        }
        if self._is_system_settings_model(model):
            logger.warning(
                "SystemSettings modal validation failed on step %s: %s",
                request.GET.get('step'),
                form.errors.get_json_data(),
            )
        tpl = 'dlux/helpers/dynamic_modal_combined.html'
        if self.manager:
            context['ribbon'] = self._build_manager_ribbon(model, 'form', instance=instance)
            tpl = 'dlux/helpers/modal_manager.html'
        html = render_to_string(tpl, context, request=request)
        # What was typed is drawn again, and half of an emoji in it would stop the answer.
        html = html.encode('utf-8', 'replace').decode('utf-8')
        return JsonResponse({'success': False, 'html': html}, json_dumps_params={'ensure_ascii': False})


# Dynamic Modal CRUD — Generic AJAX delete with related-object protection
class DynamicModalDeleteView(LoginRequiredMixin, View):
    """
    Generic view for deleting records via AJAX inside dynamic modals.
    Checks for related object protection.
    """
    model = None

    def post(self, request, *args, **kwargs):
        model_class = self.model
        if not model_class:
            app_label = kwargs.get('app_label')
            model_name = kwargs.get('model_name')
            if app_label and model_name:
                try:
                    model_class = apps.get_model(app_label, model_name)
                except (LookupError, ValueError):
                    pass
            
            if not model_class:
                model_name = request.GET.get('model')
                model_class = resolve_model_by_name(model_name)
        
        pk = kwargs.get('pk')
        if not model_class or not pk:
            return JsonResponse({'error': 'Missing parameters'}, status=400)
        if (
            issubclass(model_class, User)
            or (
                model_class._meta.app_label == 'dlux'
                and model_class._meta.model_name == 'systemsettings'
            )
            or (not self.model and is_framework_table(model_class))
        ):
            return JsonResponse({'error': 'Permission denied'}, status=403)
        if getattr(model_class, 'is_section', False):
            can_delete = user_has_section_manage_permission(request.user)
        else:
            can_delete = user_has_model_permission(request.user, model_class, 'delete')
        if not can_delete:
            return JsonResponse({'error': 'Permission denied'}, status=403)
            
        instance = get_object_or_404(_scope_filtered_modal_queryset(model_class, request.user), pk=pk)
        
        # Protection check (Generic helper from utils)
        related = collect_related_objects(instance, user=request.user)
        if related:
            return JsonResponse({
                'success': False, 
                'error': get_strings().get('delete_error_related'),
                'related': related,
            })
            
        name = str(instance)
        instance._dlux_notify_source = 'generic_crud'
        instance._dlux_notify_surface = 'dynamic_modal_delete'
        instance._dlux_notify_route = request.resolver_match.url_name if request.resolver_match else ''
        try:
            with transaction.atomic():
                instance.delete()
        except ValidationError as refusal:
            # The model says no, and why.
            return JsonResponse({'success': False, 'error': ' '.join(refusal.messages)})
        except (ProtectedError, RestrictedError):
            return JsonResponse({'success': False, 'error': get_strings().get('delete_error_related')})

        return JsonResponse({'success': True, 'message': f"Deleted {name}"})
