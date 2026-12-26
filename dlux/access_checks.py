"""System checks for the fields a model hides (``dlux_field_permissions``, ``docs/developer-guide.md``)."""

from django.core.checks import Error, Warning, register
from django.core.exceptions import FieldDoesNotExist

from .access import declaring_models, field_permissions

_TOKENS = {'is_staff', 'is_superuser'}


def _is_token(token):
    return isinstance(token, str) and (token in _TOKENS or token.startswith('__dlux_') or token.count('.') == 1)


@register()
def check_field_permissions(app_configs=None, **kwargs):
    messages = []
    for model in declaring_models():
        for name, tokens in field_permissions(model).items():
            where = f"{model._meta.label}.dlux_field_permissions[{name!r}]"
            try:
                field = model._meta.get_field(name)
            except FieldDoesNotExist:
                if name in (getattr(model, 'translated_fields', None) or ()) and any(
                        other.startswith(f'{name}_') for other in field_permissions(model)):
                    continue  # Kept in its language columns only.
                messages.append(Error(
                    f"{where}: the model has no such field, so nothing is hidden.",
                    hint="Name the model field, without a lookup.", id="dlux.E401", obj=model))
                continue
            if not tokens or not all(map(_is_token, tokens)):
                messages.append(Error(
                    f"{where}: {tokens!r} is not a permission.",
                    hint="Give 'app_label.codename', 'is_staff' or 'is_superuser', or a list of which one is enough.",
                    id="dlux.E402", obj=model))
            if field.concrete and not field.many_to_many and not (field.blank or field.null or field.has_default()):
                messages.append(Warning(
                    f"{where}: the field is required and has no default. A generated form leaves it out for "
                    "somebody without the permission, who then cannot add a record.",
                    hint="Give the field a default, or give the add permission to the same people.",
                    id="dlux.W403", obj=model))
    return messages
