"""Dlux JSON endpoints served under ``sys/api/``.

Facade over the api package: every name that was importable from the old
`dlux.api` module is re-exported here, so `from dlux import api` and
`api.<view>` in `urls.py` keep working.

Split by what the code guards, not by size:

* :mod:`~dlux.api.introspection` — the generic model reader, where an
  authenticated caller supplies the ``app_label``/``model_name``. The
  permission check, scope narrowing and sensitive-field stripping all live
  there together.
* :mod:`~dlux.api.preferences` — per-user profile writes.
* :mod:`~dlux.api.pins` — what the caller pinned to their own Overview.
* :mod:`~dlux.api.save_order` — the order of a model's records, for a list that waits for "Save order".
* :mod:`~dlux.api.second_label` — a suggestion for a field's text in another language.
* :mod:`~dlux.api.automatic_labels` — such texts for the records that are there, superuser only.
* :mod:`~dlux.api.label_records` — which languages these records are in, superuser only.
* :mod:`~dlux.api.system_config` — project-wide config writes, superuser only.
* :mod:`~dlux.api.notifications` — the caller's own notifications.
"""

from ._shared import _SAFE_NAMESPACE, logger  # noqa: F401
from .introspection import (  # noqa: F401
    _can_view_model,
    _has_scope_field,
    _is_sensitive_api_field,
    _scope_filter_queryset,
    _serialize_instance,
    _visible_queryset,
    get_last_entry,
    get_model_details,
)
from .notifications import (  # noqa: F401
    notification_dismiss,
    notification_mark_read,
    notifications_clear_all,
    notifications_list,
    notifications_mark_all_read,
)
from .pins import update_pins  # noqa: F401
from .preferences import (  # noqa: F401
    _coerce_prefs_dict,
    _max_preferences_bytes,
    _merge_app_namespace,
    _prefs_within_cap,
    reset_dialog_prompts,
    reset_preferences,
    update_app_preference,
    update_preferences,
)
from .save_order import save_order  # noqa: F401
from .automatic_labels import add_automatic_labels  # noqa: F401
from .label_records import look_at_label_records  # noqa: F401
from .second_label import suggest_second_label  # noqa: F401
from .system_config import update_app_system_config  # noqa: F401
from .table_columns import file_name_example, user_table_columns  # noqa: F401
