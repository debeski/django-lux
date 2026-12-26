"""Row and field access hooks a project can add without patching dlux.

Django permissions are model-level ("can view invoices"). Which *rows* a user
may see is the project's business — ownership, territory, department — and dlux
does not model it. What dlux owns is the choke points: the dynamic modal
resolves the object it is about to show, edit or delete through one queryset,
and scope filtering is applied there.

Before this, a project needing ownership had to reach into
`dlux.views.sections` and wrap that helper by hand. That worked, but it meant
importing `dlux.views` from `AppConfig.ready()` — which triggers section
discovery, a database query during startup — so the patch had to be deferred to
the first request instead. A registry avoids both: this module imports nothing,
so registering is cheap and safe at app-init.

    # myapp/apps.py
    def ready(self):
        from dlux.access import register_modal_queryset_filter
        from myapp.access import apply_ownership

        register_modal_queryset_filter(apply_ownership)

A filter is called as `filter(queryset, user)` and must return a queryset. It
runs *after* scope filtering, so it narrows an already-scoped set and can never
widen one — a filter that returns something larger than it was given still
cannot reveal a row from another scope, because that row was gone before it was
called.

A model names the fields that not everybody who may view a record may see:

    class Product(models.Model):
        dlux_field_permissions = {'cost': 'catalog.change_product'}

Every general reader of records leaves such a field out for a user without the
permission; ``hidden_fields(user, model)`` is the one question they all ask.
"""

from functools import lru_cache

_MODAL_QUERYSET_FILTERS = []


def register_modal_queryset_filter(filter_fn):
    """Narrow the queryset the dynamic modal resolves its object from.

    Registering the same callable twice is a no-op, so an `AppConfig.ready()`
    that runs more than once — which Django permits — does not stack filters.
    """
    if not callable(filter_fn):
        raise ValueError('dlux.access: a modal queryset filter must be callable')
    if filter_fn not in _MODAL_QUERYSET_FILTERS:
        _MODAL_QUERYSET_FILTERS.append(filter_fn)
    return filter_fn


def unregister_modal_queryset_filter(filter_fn):
    """Remove a registered filter (mainly for tests)."""
    try:
        _MODAL_QUERYSET_FILTERS.remove(filter_fn)
    except ValueError:
        pass


def get_modal_queryset_filters():
    return tuple(_MODAL_QUERYSET_FILTERS)


def apply_modal_queryset_filters(queryset, user):
    """Run every registered filter over `queryset`, in registration order.

    A filter that raises fails closed: no row is visible, because the filter is
    the only thing that knows whose a row is. The error is logged and the page
    stays up.
    """
    import logging

    logger = logging.getLogger('dlux')

    for filter_fn in _MODAL_QUERYSET_FILTERS:
        try:
            narrowed = filter_fn(queryset, user)
        except Exception:
            logger.exception(
                'dlux.access: modal queryset filter %r raised; showing no rows.',
                getattr(filter_fn, '__name__', filter_fn),
            )
            return queryset.none()
        if narrowed is not None:
            queryset = narrowed
    return queryset


@lru_cache(maxsize=None)
def field_permissions(model):
    """``{field name: tokens}`` of ``model``: whoever has any one of the tokens may see the field.

    Declarations add up along the class's parents, so a proxy or a child cannot lose
    one by declaring its own. A translated field takes its language columns with it.
    """
    from django.conf import settings

    declared = {}
    for cls in reversed(model.__mro__):
        for name, tokens in (vars(cls).get('dlux_field_permissions') or {}).items():
            declared[name] = (tokens,) if isinstance(tokens, str) else tuple(tokens or ())
    if declared:
        names = {field.name for field in model._meta.get_fields()}
        languages = [code.replace('-', '_') for code, _label in settings.LANGUAGES]
        for base in getattr(model, 'translated_fields', None) or ():
            if base in declared:
                for name in {f'{base}_{code}' for code in languages} & names:
                    declared.setdefault(name, declared[base])
    return declared


def hidden_fields(user, model):
    """The names of the fields of ``model`` that ``user`` may not see.

    A field declared without any token is hidden from everybody.
    """
    declared = field_permissions(model)
    if not declared:
        return frozenset()
    from .utils.authorization import user_has_any_permission_tokens

    return frozenset(
        name for name, tokens in declared.items()
        if not user_has_any_permission_tokens(user, tokens)
    )


def hides_lookup(hidden, path):
    """Does ``path``, a table accessor or a filter lookup, start at one of the ``hidden`` fields?"""
    name = str(path or '').replace('.', '__').split('__')[0]
    return name in hidden or name.removeprefix('t_') in hidden or name.removesuffix('_id') in hidden


@lru_cache(maxsize=1)
def declaring_models():
    """The models of the project that name a field in ``dlux_field_permissions``."""
    from django.apps import apps

    return tuple(model for model in apps.get_models() if field_permissions(model))


def _hidden_in_log(user, model_key):
    from django.apps import apps

    if not declaring_models():
        return frozenset()
    try:
        return hidden_fields(user, apps.get_model(model_key))
    except (LookupError, ValueError, TypeError, AttributeError):
        # No model to ask (accounts, older entries): any model's hidden name counts.
        return frozenset().union(*(hidden_fields(user, model) for model in declaring_models()))


def is_log_model(model):
    from django.apps import apps

    return issubclass(model, apps.get_model('dlux', 'ActivityLog'))


def visible_log_details(user, model_key, details):
    """``details`` of a log entry or a notice about ``model_key`` without the values of hidden fields."""
    if not isinstance(details, dict) or not details:
        return details
    hidden = _hidden_in_log(user, model_key)
    return {name: value for name, value in details.items() if name not in hidden} if hidden else details


_PERMISSION_VISIBILITY_FILTERS = []


def register_permission_visibility_filter(filter_fn):
    """Hide permissions from the group/user permission editors while a feature is off.

    ``filter_fn()`` runs each time a permission form is built and returns a ``Q`` over
    ``Permission`` naming what to hide (``None`` hides nothing). Hiding is display-only:
    the forms keep every hidden permission a group or user already holds on save, so
    turning the feature back on restores them unchanged. Registering the same callable
    twice is a no-op, and like the modal filters this module imports nothing, so it is
    safe to call from ``AppConfig.ready()``.
    """
    if not callable(filter_fn):
        raise ValueError('dlux.access: a permission visibility filter must be callable')
    if filter_fn not in _PERMISSION_VISIBILITY_FILTERS:
        _PERMISSION_VISIBILITY_FILTERS.append(filter_fn)
    return filter_fn


def unregister_permission_visibility_filter(filter_fn):
    """Remove a registered filter (mainly for tests)."""
    try:
        _PERMISSION_VISIBILITY_FILTERS.remove(filter_fn)
    except ValueError:
        pass


def hidden_permission_ids():
    """Ids of the permissions the registered visibility filters hide right now."""
    if not _PERMISSION_VISIBILITY_FILTERS:
        return set()
    import logging

    from django.contrib.auth.models import Permission
    from django.db.models import Q

    logger = logging.getLogger('dlux')
    hidden = Q(pk__in=[])
    for filter_fn in tuple(_PERMISSION_VISIBILITY_FILTERS):
        try:
            condition = filter_fn()
        except Exception:
            logger.exception(
                'dlux.access: permission visibility filter %r raised; hiding nothing for it.',
                getattr(filter_fn, '__name__', filter_fn),
            )
            continue
        if condition is not None:
            hidden |= condition
    return set(Permission.objects.filter(hidden).values_list('id', flat=True))
