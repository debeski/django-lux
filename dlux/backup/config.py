"""Which models a system backup covers, in dependency order."""

from django.apps import apps
from django.conf import settings
from ..system.defaults import default_backup_config
from ..system.normalizers import normalize_backup_config


_SYSTEM_BACKUP_EXCLUDED = {
    "sessions.session",
    "contenttypes.contenttype",
    "auth.permission",
    "admin.logentry",
    "dlux.reportbackup",
    "dlux.systembackup",
    "dlux.systemrestore",
    "dlux.dluxupdatestate",
    "dlux.dluxupdaterun",
    # Codes of apps live for minutes; what was signed out stays signed out after a restore.
    "dlux.clientgrant",
    "dlux.signedouttoken",
    # The task queue: a restore runs as one of its rows, so it must never
    # replace the table it is recorded in, and queued work is not data.
    "dlux.dluxtaskrun",
    "dlux.dluxtaskworker",
    # Background jobs: per-request progress and short-lived export files.
    "dlux.dluxjob",
}


# Dlux's own bookkeeping: what a portable (project-data-only) backup leaves out.
# Users, groups, scopes, group access and managed assets stay in, because
# project rows reference them. A listed model that a kept model still points at
# is kept too (see ``_system_data_exclusions``).
SYSTEM_DATA_MODELS = frozenset({
    "dlux.systemsettings",
    "dlux.systemsettingssnapshot",
    "dlux.scopesettings",
    "dlux.managedfontfamily",
    "dlux.managedfontvariant",
    "dlux.scanlinkrelease",
    "dlux.dluxnotification",
    "dlux.dluxnotificationstate",
    "dlux.dluxnotificationrule",
    "dlux.dluxnotificationwatch",
    "dlux.profile",
    "dlux.trusteddevice",
    "dlux.userknowndevice",
    "dlux.userpresencesession",
    "dlux.publicregistration",
    "dlux.clientapp",
    "dlux.dluximageupdate",
    "dlux.dluxcontrollinkrequest",
    "dlux.dluxopsrun",
    "dlux.activitylog",
})


def _backup_config():
    try:
        from ..utils import get_system_config

        config = get_system_config().get("backup_config", {})
    except Exception:
        config = getattr(settings, "DLUX_CONFIG", {}).get("backup", {})
    return normalize_backup_config(config)


def get_system_backup_storage_prefix():
    """Return the safe folder used for full-system backups in default_storage."""
    return _backup_config().get("auto_export_target") or default_backup_config()["auto_export_target"]


def _config_excluded_keys():
    values = _backup_config().get("exclude_models", [])
    if isinstance(values, str):
        values = [values]
    return {str(v or "").strip().lower() for v in values or [] if str(v or "").strip()}


def _dependency_sorted(models_list):
    """Order models so FK/M2M targets come before their referrers.

    Natural-key references (e.g. Profile.user → User by username) are resolved
    against the database at deserialize time; if the target rows aren't loaded
    yet the deserializer defers the field as NULL, which NOT NULL columns
    reject immediately. INSTALLED_APPS order gives no such guarantee (host
    projects often list dlux before django.contrib.auth), so restores must
    load in dependency order. Cycles are broken at the back-edge — deferrable
    FK constraints cover those at commit.
    """
    included = set(models_list)
    deps = {}
    for model in models_list:
        targets = set()
        for field in model._meta.concrete_fields:
            related = getattr(field, "related_model", None)
            if field.is_relation and related in included and related is not model:
                targets.add(related)
        for field in model._meta.many_to_many:
            related = field.related_model
            if related in included and related is not model:
                targets.add(related)
        deps[model] = targets
    ordered, visiting, visited = [], set(), set()

    def visit(model):
        if model in visited or model in visiting:
            return
        visiting.add(model)
        for target in sorted(deps[model], key=lambda m: m._meta.label_lower):
            visit(target)
        visiting.discard(model)
        visited.add(model)
        ordered.append(model)

    for model in models_list:
        visit(model)
    return ordered


def models_about_devices():
    """``LinkedDevice`` and every model whose rows need one, however far away: they belong to this
    site's sign-ins, so a portable backup never carries them."""
    from ..models.client_apps import relations_to

    found = [apps.get_model("dlux", "LinkedDevice")]
    for target in found:
        for relation in relations_to(target):
            field = relation.field
            if not (field.many_to_many or field.null) and relation.related_model not in found:
                found.append(relation.related_model)
    return found


def _system_data_exclusions(candidates):
    """System-data models that no kept model references, so dropping them is safe."""
    dropped = {model for model in candidates if model._meta.label_lower in SYSTEM_DATA_MODELS}
    about_devices = set(models_about_devices())
    dropped |= about_devices & set(candidates)
    changed = True
    while changed:
        changed = False
        for model in candidates:
            if model in dropped:
                continue
            fields = list(model._meta.concrete_fields) + list(model._meta.many_to_many)
            for field in fields:
                related = getattr(field, "related_model", None)
                if field.is_relation and related in dropped and related not in about_devices:
                    dropped.discard(related)
                    changed = True
    return dropped


def get_system_backup_models(*, include_system_data=True):
    """Every concrete managed model that belongs in a snapshot, dependency-ordered.

    ``include_system_data=False`` leaves out ``SYSTEM_DATA_MODELS`` for a
    portable project-data backup.
    """
    excluded = _SYSTEM_BACKUP_EXCLUDED | _config_excluded_keys()
    result = []
    for model in apps.get_models():
        meta = model._meta
        if meta.abstract or meta.proxy or not meta.managed or meta.auto_created:
            continue
        if meta.label_lower in excluded:
            continue
        result.append(model)
    if not include_system_data:
        dropped = _system_data_exclusions(result)
        result = [model for model in result if model not in dropped]
    return _dependency_sorted(result)


def _system_model_queryset(model, exported=None):
    """The rows of ``model`` that a backup of the ``exported`` models holds."""
    manager = getattr(model, "all_objects", model._base_manager)
    queryset = manager.all()
    if model._meta.label_lower == "dlux.dluxnotification":
        queryset = queryset.exclude(
            category="backup",
            source="backup",
            metadata__backup_progress=True,
        )
    elif model._meta.label_lower == "dlux.dluxnotificationstate":
        queryset = queryset.exclude(
            notification__category="backup",
            notification__source="backup",
            notification__metadata__backup_progress=True,
        )
    elif model._meta.label_lower == "dlux.secondlabel" and exported is not None:
        from ..second_labels import rows_about

        queryset = rows_about(queryset, exported)
    return queryset


def _is_user_model(model):
    return model is apps.get_model(settings.AUTH_USER_MODEL)
