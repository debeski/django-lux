"""System checks for the order that a model keeps by hand (``dlux_order_field``, ``docs/ui-integration.md``)."""

from django.apps import apps
from django.core.checks import Error, register
from django.core.exceptions import FieldDoesNotExist

from .utils.save_order import order_field, parent_column


@register()
def check_order_fields(app_configs=None, **kwargs):
    errors = []
    for model in apps.get_models():
        if not getattr(model, 'dlux_order_field', None):
            continue
        if order_field(model)[0] is None:
            errors.append(Error(
                f"{model._meta.label}.dlux_order_field = {model.dlux_order_field!r} names no whole-number field, "
                "so no order can be saved.",
                hint="Name an IntegerField of the model, with '-' before it when the highest number comes first.",
                id="dlux.E601", obj=model))
        try:
            parent_column(model)
        except FieldDoesNotExist:
            errors.append(Error(
                f"{model._meta.label}.dlux_order_within = {model.dlux_order_within!r} names no field that a record "
                "has one value of, so no order can be saved.",
                hint="Name the field that says which list a record belongs to, such as the link to its parent.",
                id="dlux.E602", obj=model))
    return errors
