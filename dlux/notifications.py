"""Dlux notification pipeline.

Public usage:
    from dlux.notifications import notify
    notify.success("Saved.")
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.apps import apps
from django.contrib.messages import get_messages
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.db.models import Count, Q
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from .middleware import get_current_request, get_current_user
from .resilient_cache import safe_get, safe_set
from .system.normalizers import normalize_notification_config


FLASH_SESSION_KEY = '_dlux_notification_flash_queue'
# How much of one old or new value a "Full" notice lists.
CHANGE_TEXT_LIMIT = 200
#: A name for programs, such as `backup_progress` or `EXPORT`, not a word to print.
CODE = re.compile(r'[a-z0-9_.:-]*|[A-Z0-9_.:-]*')

VALID_LEVELS = {'info', 'success', 'warning', 'error'}
BOOTSTRAP_LEVELS = {
    'info': 'info',
    'success': 'success',
    'warning': 'warning',
    'error': 'danger',
}


class NotificationLockedError(ValueError):
    """Raised when an active lifecycle notification cannot be dismissed."""


@dataclass
class NotificationEvent:
    message: str
    level: str = 'info'
    title: str = ''
    category: str = 'general'
    source: str = 'manual'
    action: str = ''
    obj: object | None = None
    request: object | None = None
    user: object | None = None
    scope: object | None = None
    target_url: str = ''
    request_path: str = ''
    metadata: dict = field(default_factory=dict)
    to: object | None = None
    recipients: object | None = None
    flash: bool | None = None
    persist: bool | None = None
    email: bool | None = None
    audience_type: str = ''
    expires_at: object | None = None
    event_key: str = ''
    include_actor: bool | None = None
    # The people named in ``recipients`` get it whatever their scope: it is about themselves.
    any_scope: bool = False


def _normalize_level(level):
    normalized = str(level or 'info').strip().lower()
    if normalized == 'danger':
        normalized = 'error'
    return normalized if normalized in VALID_LEVELS else 'info'


def _safe_user(user=None, request=None):
    candidate = user or get_current_user() or getattr(request, 'user', None)
    if candidate and getattr(candidate, 'is_authenticated', False):
        return candidate
    return None


def _safe_request(request=None):
    return request or get_current_request()


def _get_config():
    try:
        from .utils import get_system_config

        config = get_system_config()
    except Exception:
        config = {}
    return normalize_notification_config(
        config.get('notifications', config.get('notification_config', {}))
        if isinstance(config, dict)
        else {}
    )


def _get_user_scope(user):
    if not user:
        return None
    try:
        from .utils import get_user_scope

        return get_user_scope(user)
    except Exception:
        profile = getattr(user, 'profile', None)
        return getattr(profile, 'scope', None)


def _infer_scope(scope=None, obj=None, user=None):
    if scope is not None:
        return scope
    from .utils.common import get_instance_scope

    obj_scope = get_instance_scope(obj)
    if obj_scope is not None:
        return obj_scope
    return _get_user_scope(user)


def _obj_metadata(obj):
    if obj is None:
        return {}
    meta = getattr(obj, '_meta', None)
    if not meta:
        return {'source_label': str(obj)}
    try:
        pk = getattr(obj, 'pk', '')
    except Exception:
        pk = ''
    return {
        'source_model': str(meta.verbose_name),
        'source_model_key': meta.label_lower,
        'source_object_id': str(pk or ''),
        'source_label': str(obj),
    }


def _default_target_url(request):
    if request is None:
        return ''
    try:
        return request.get_full_path()
    except Exception:
        return getattr(request, 'path', '') or ''


def _expiry_from_config(config):
    days = int(config.get('retention', {}).get('default_expiry_days') or 0)
    if days <= 0:
        return None
    return timezone.now() + timezone.timedelta(days=days)


def _json_cache_key(payload):
    try:
        raw = json.dumps(payload, sort_keys=True, default=str)
    except TypeError:
        raw = str(payload)
    return hashlib.sha1(raw.encode('utf-8')).hexdigest()


def _translated_string(key, fallback='', request=None):
    key = str(key or '').strip()
    if not key:
        return fallback
    try:
        from .translations import get_current_language_code, get_strings

        strings = get_strings(get_current_language_code(request))
        return strings.get(key, fallback or key)
    except Exception:
        return fallback or key


def _translation_key_for_text(text):
    try:
        from .translations import resolve_translation_key_for_text

        return resolve_translation_key_for_text(text)
    except Exception:
        return ''


def _localized_metadata_value(metadata, field, fallback='', request=None):
    if not isinstance(metadata, dict):
        metadata = {}
    key = metadata.get(f'{field}_key')
    if field == 'message' and not key:
        key = metadata.get('translation_key')
    if not key:
        key = _translation_key_for_text(fallback)
    return _translated_string(key, fallback, request=request) if key else fallback


def _should_dedupe(event):
    actor_id = getattr(event.user, 'pk', None)
    obj_meta = _obj_metadata(event.obj)
    key = _json_cache_key({
        'actor': actor_id,
        'level': event.level,
        'source': event.source,
        'action': event.action,
        'model': obj_meta.get('source_model_key', ''),
        'object': obj_meta.get('source_object_id', ''),
        'message': event.message,
        'metadata': event.metadata,
        'event_key': event.event_key,
    })
    cache_key = f'dlux:notification:dedupe:{key}'
    if safe_get(cache_key, cache=cache):
        return True
    safe_set(cache_key, True, 2, cache=cache)
    return False


def _coerce_user_list(value):
    User = get_user_model()
    if value is None:
        return []
    if isinstance(value, str):
        return []
    if not isinstance(value, Iterable):
        value = [value]
    users = []
    user_ids = []
    for item in value:
        if not item:
            continue
        if getattr(item, 'is_authenticated', False):
            users.append(item)
        else:
            try:
                user_ids.append(int(item))
            except (TypeError, ValueError):
                continue
    if user_ids:
        users.extend(User.objects.filter(pk__in=user_ids, is_active=True))
    seen = set()
    unique = []
    for user in users:
        pk = getattr(user, 'pk', None)
        if pk and pk not in seen:
            seen.add(pk)
            unique.append(user)
    return unique


def _watcher_users(model_key, scope=None, *, email_only=False):
    if not model_key:
        return []
    DluxNotificationWatch = apps.get_model('dlux', 'DluxNotificationWatch')
    qs = DluxNotificationWatch.objects.filter(enabled=True, model_key=model_key)
    if scope is not None:
        qs = qs.filter(Q(scope__isnull=True) | Q(scope=scope))
    else:
        qs = qs.filter(scope__isnull=True)
    if email_only:
        qs = qs.filter(email_enabled=True)
    return [watch.user for watch in qs.select_related('user') if getattr(watch.user, 'is_active', False)]


def _staff_users(scope=None):
    User = get_user_model()
    qs = User.objects.filter(is_active=True, is_staff=True)
    if scope is not None:
        try:
            qs = qs.filter(Q(profile__scope=scope) | Q(is_superuser=True)).distinct()
        except Exception:
            pass
    return list(qs)


def _broadcast_users(scope=None):
    User = get_user_model()
    qs = User.objects.filter(is_active=True)
    if scope is not None:
        try:
            qs = qs.filter(Q(profile__scope=scope) | Q(is_superuser=True)).distinct()
        except Exception:
            pass
    return list(qs)


def _related_users(event):
    resolver = getattr(event.obj, 'dlux_notification_recipients', None)
    if not callable(resolver):
        return []
    try:
        return _coerce_user_list(resolver(action=event.action, actor=event.user))
    except Exception:
        return []


def _scope_allows_recipient(user, scope, obj=None):
    if getattr(user, 'is_superuser', False):
        return True
    try:
        from .utils import get_user_scope, is_global_staff, is_scope_enabled
        from .utils.common import has_dlux_scope

        if not is_scope_enabled() or is_global_staff(user):
            return True
        if scope is None and not has_dlux_scope(obj):
            return True
        user_scope = get_user_scope(user)
        return getattr(user_scope, 'pk', None) == getattr(scope, 'pk', None)
    except Exception:
        return False


def _view_permission_for_object(obj):
    """The permission that lets somebody hear about ``obj``, a record or its model."""
    meta = getattr(obj, '_meta', None)
    if meta is None:
        return ''
    policy = getattr(obj if isinstance(obj, type) else obj.__class__, 'dlux_notify', None)
    if isinstance(policy, dict) and policy.get('view_permission'):
        return str(policy['view_permission']).strip()
    return f'{meta.app_label}.view_{meta.model_name}'


def _recipient_can_view_event(user, event, scope, any_scope=False):
    if not any_scope and not _scope_allows_recipient(user, scope, event.obj):
        return False
    obj = event.obj
    if obj is None or getattr(user, 'is_superuser', False):
        return True
    permission = _view_permission_for_object(obj)
    if permission:
        try:
            if not (user.has_perm(permission, obj) or user.has_perm(permission)):
                return False
        except Exception:
            return False
    visibility = getattr(obj, 'dlux_notification_visible_to', None)
    if callable(visibility):
        try:
            return bool(visibility(user=user, action=event.action, actor=event.user))
        except Exception:
            return False
    return True


def _rule_value_matches(expected, actual):
    if expected in (None, '', [], ()):
        return True
    if isinstance(expected, (list, tuple, set)):
        return str(actual or '') in {str(item) for item in expected}
    return str(expected) == str(actual or '')


def _rule_matches(rule, event, obj_meta):
    match = rule.match_config if isinstance(rule.match_config, dict) else {}
    checks = {
        'level': event.level,
        'category': event.category,
        'source': event.source,
        'action': event.action,
        'model': obj_meta.get('source_model_key', ''),
        'source_model_key': obj_meta.get('source_model_key', ''),
    }
    for key, actual in checks.items():
        if key in match and not _rule_value_matches(match.get(key), actual):
            return False
    return True


def _base_delivery(event, config):
    automatic = config.get('automatic', {})
    action = str(event.action or '').lower()
    is_auto = event.source in {'scoped_model', 'generic_crud', 'context_menu'}
    actor_flash_actions = set(automatic.get('actor_flash_actions') or [])
    explicit_audience = bool(event.recipients)
    if isinstance(event.to, str):
        explicit_audience = explicit_audience or bool({
            token.strip().lower()
            for token in event.to.replace(',', '+').split('+')
        }.intersection({'watchers', 'related', 'staff', 'broadcast', 'users'}))
    elif isinstance(event.to, (list, tuple, set)):
        explicit_audience = explicit_audience or bool(event.to)
    if event.persist is None:
        persist = bool(event.user or explicit_audience)
    else:
        persist = bool(event.persist)
    if event.flash is None:
        flash = bool(
            event.level in {'error', 'warning'}
            or not is_auto
            or action in actor_flash_actions
        )
    else:
        flash = bool(event.flash)
    if event.email is None:
        channel = config.get('email', {})
        email = bool(channel.get('enabled', False) and channel.get('default', False))
    else:
        email = bool(event.email)
    return {
        'persist': persist,
        'flash': flash,
        'badge': True,
        'email': email,
        'include_actor': (
            bool(automatic.get('include_actor', False)) if is_auto else True
        ) if event.include_actor is None else bool(event.include_actor),
        'to': event.to,
        'recipients': event.recipients,
        'audience_type': event.audience_type or '',
        'expires_at': event.expires_at,
    }


def _apply_rules(event, config, scope, obj_meta):
    delivery = _base_delivery(event, config)
    DluxNotificationRule = apps.get_model('dlux', 'DluxNotificationRule')
    rules = DluxNotificationRule.objects.filter(enabled=True)
    if scope is not None:
        rules = rules.filter(Q(scope__isnull=True) | Q(scope=scope))
    else:
        rules = rules.filter(scope__isnull=True)
    for rule in rules.order_by('priority', 'name'):
        if not _rule_matches(rule, event, obj_meta):
            continue
        rule_delivery = rule.delivery_config if isinstance(rule.delivery_config, dict) else {}
        for key in ('persist', 'flash', 'badge', 'email', 'include_actor'):
            if key in rule_delivery:
                delivery[key] = bool(rule_delivery.get(key))
        for key in ('to', 'recipients', 'audience_type', 'expires_at'):
            if key in rule_delivery:
                delivery[key] = rule_delivery.get(key)
        expiry_days = rule_delivery.get('expiry_days')
        if expiry_days is not None:
            try:
                days = int(expiry_days)
            except (TypeError, ValueError):
                days = 0
            delivery['expires_at'] = timezone.now() + timezone.timedelta(days=days) if days > 0 else None
        if rule.stop_processing:
            break
    return delivery


def _resolve_recipients(event, delivery, scope, obj_meta):
    candidates = []
    explicit = _coerce_user_list(delivery.get('recipients'))
    if explicit:
        candidates.extend((user, 'explicit') for user in explicit)

    to_value = delivery.get('to')
    if to_value is None:
        to_value = 'watchers+related' if event.source in {'scoped_model', 'generic_crud', 'context_menu'} else 'actor'
    if isinstance(to_value, str):
        tokens = {token.strip().lower() for token in to_value.replace(',', '+').split('+') if token.strip()}
    elif isinstance(to_value, (list, tuple, set)):
        tokens = {str(token).strip().lower() for token in to_value if str(token).strip()}
    else:
        tokens = set()

    actor = event.user
    if 'actor' in tokens and actor:
        candidates.append((actor, 'actor'))
    if 'watchers' in tokens:
        candidates.extend((user, 'watcher') for user in _watcher_users(obj_meta.get('source_model_key'), scope))
    if 'related' in tokens:
        candidates.extend((user, 'related') for user in _related_users(event))
    if 'staff' in tokens:
        candidates.extend((user, 'staff') for user in _staff_users(scope))
    if 'broadcast' in tokens or delivery.get('audience_type') == 'broadcast':
        candidates.extend((user, 'broadcast') for user in _broadcast_users(scope))

    origins = {}
    users = {}
    for user, origin in candidates:
        pk = getattr(user, 'pk', None)
        if not pk or not getattr(user, 'is_active', True):
            continue
        users[pk] = user
        origins.setdefault(pk, set()).add(origin)

    actor_id = getattr(actor, 'pk', None)
    include_actor = bool(delivery.get('include_actor'))
    named = {user.pk for user in _coerce_user_list(event.recipients)} if event.any_scope else set()
    unique = []
    for pk, user in users.items():
        if actor_id == pk and not include_actor:
            continue
        direct_actor = actor_id == pk and 'actor' in origins.get(pk, set())
        if not direct_actor and not _recipient_can_view_event(user, event, scope, any_scope=pk in named):
            continue
        unique.append(user)
    return unique


def _flash_payload(event, obj_meta, notification=None):
    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    return {
        'id': getattr(notification, 'pk', None),
        'title': event.title,
        'message': event.message,
        'title_key': metadata.get('title_key', ''),
        'message_key': metadata.get('message_key', metadata.get('translation_key', '')),
        'level': event.level,
        'tags': BOOTSTRAP_LEVELS.get(event.level, 'info'),
        'category': event.category,
        'source': event.source,
        'action': event.action,
        'source_model': obj_meta.get('source_model', ''),
        'source_model_key': obj_meta.get('source_model_key', ''),
        'source_object_id': obj_meta.get('source_object_id', ''),
        'source_label': obj_meta.get('source_label', ''),
        'target_url': event.target_url,
    }


def queue_flash_notification(request, payload):
    if request is None or not hasattr(request, 'session'):
        return
    queue = request.session.get(FLASH_SESSION_KEY, [])
    if not isinstance(queue, list):
        queue = []
    queue.append(dict(payload or {}))
    request.session[FLASH_SESSION_KEY] = queue[-20:]
    request.session.modified = True


def get_flash_notifications(request):
    """Drain Dlux flash notices and, if enabled, legacy Django messages."""
    config = _get_config()
    if not config.get('enabled', True):
        return []
    items = []
    if request is not None and hasattr(request, 'session'):
        queued = request.session.pop(FLASH_SESSION_KEY, [])
        if isinstance(queued, list):
            items.extend(queued)
        request.session.modified = True

    if config.get('bridge', {}).get('django_messages_enabled', False) and request is not None:
        try:
            for message in get_messages(request):
                tag = str(getattr(message, 'tags', '') or 'info').split()[0] or 'info'
                level = 'error' if tag in {'error', 'danger'} else tag
                if level not in VALID_LEVELS:
                    level = 'info'
                items.append({
                    'message': str(message),
                    'level': level,
                    'tags': BOOTSTRAP_LEVELS.get(level, tag),
                    'source': 'django_messages',
                    'category': 'legacy',
                })
        except Exception:
            pass

    max_visible = config.get('flash', {}).get('max_visible', 3)
    localized = []
    for item in items[:max_visible]:
        if not isinstance(item, dict):
            continue
        payload = dict(item)
        payload['title'] = _localized_metadata_value(payload, 'title', payload.get('title', ''), request=request)
        payload['message'] = _localized_metadata_value(payload, 'message', payload.get('message', ''), request=request)
        localized.append(payload)
    return localized


REQUEST_FLASH_ATTR = '_dlux_flash_notifications'


def get_request_flash_notifications(request):
    """Drain flash notices once per request and give every render of it the same list.

    A page that renders parts of itself with the request (Options cards) runs the
    context processors more than once; the first render must not swallow the
    notices the page itself shows.
    """
    drained = get_flash_notifications(request)
    if request is None:
        return drained
    kept = getattr(request, REQUEST_FLASH_ATTR, None)
    if kept is None:
        kept = []
    kept = kept + drained
    max_visible = _get_config().get('flash', {}).get('max_visible', 3)
    kept = kept[:max_visible]
    try:
        setattr(request, REQUEST_FLASH_ATTR, kept)
    except AttributeError:
        pass
    return kept


def _create_notification(event, scope, obj_meta, delivery, config):
    DluxNotification = apps.get_model('dlux', 'DluxNotification')
    expires_at = delivery.get('expires_at') or _expiry_from_config(config)
    to_value = delivery.get('to')
    if isinstance(to_value, str):
        audience_tokens = {token.strip().lower() for token in to_value.replace(',', '+').split('+') if token.strip()}
    elif isinstance(to_value, (list, tuple, set)):
        audience_tokens = {str(token).strip().lower() for token in to_value if str(token).strip()}
    else:
        audience_tokens = set()
    audience_type = delivery.get('audience_type') or event.audience_type
    if not audience_type:
        if 'broadcast' in audience_tokens:
            audience_type = 'broadcast'
        elif delivery.get('recipients') or audience_tokens.intersection({'staff', 'users'}):
            audience_type = 'users'
        elif 'watchers' in audience_tokens:
            audience_type = 'watchers'
        elif 'related' in audience_tokens:
            audience_type = 'users'
        else:
            audience_type = 'actor'
    values = dict(
        title=event.title[:180],
        message=event.message,
        level=event.level,
        category=event.category or 'general',
        source=event.source or 'manual',
        action=(event.action or '')[:64],
        source_model=obj_meta.get('source_model', '')[:120],
        source_model_key=obj_meta.get('source_model_key', '')[:120],
        source_object_id=obj_meta.get('source_object_id', '')[:64],
        source_label=obj_meta.get('source_label', '')[:255],
        target_url=(event.target_url or '')[:512],
        request_path=(event.request_path or '')[:512],
        audience_type=str(audience_type)[:24],
        badge_enabled=bool(delivery.get('badge', True)),
        metadata=event.metadata if isinstance(event.metadata, dict) else {},
        scope=scope,
        expires_at=expires_at,
        created_by=event.user,
        updated_by=event.user,
    )
    event_key = str(event.event_key or '').strip() or None
    if event_key:
        if len(event_key) > 255:
            event_key = f"sha256:{hashlib.sha256(event_key.encode('utf-8')).hexdigest()}"
        notification, _created = DluxNotification.all_objects.get_or_create(
            event_key=event_key,
            defaults=values,
        )
        return notification
    return DluxNotification.objects.create(**values)


def _create_states(notification, recipients):
    DluxNotificationState = apps.get_model('dlux', 'DluxNotificationState')
    states = []
    for user in recipients:
        state, _created = DluxNotificationState.objects.get_or_create(
            notification=notification,
            user=user,
        )
        states.append(state)
    return states


def _send_notification_email(notification, states):
    """Queue one message per recipient: a shared To would show every address to everyone."""
    if not states:
        return
    pending = [state for state in states if getattr(state.user, 'email', '')]
    try:
        from .utils import dispatch_mail_task, email_switched_off, get_email_service_status, note_held_mail

        if not pending:
            return
        if email_switched_off():
            note_held_mail('notifications')
            return
        if not get_email_service_status().get('available'):
            return
        for state in pending:
            state.email_status = 'queued'
            state.save(update_fields=['email_status', 'updated_at'])
        state_ids = [state.pk for state in pending]
        dispatch_mail_task(
            'dlux.tasks.send_notification_emails',
            [state_ids],
            lambda: deliver_notification_emails(state_ids),
        )
    except Exception as exc:
        for state in pending:
            state.email_status = 'failed'
            state.email_error = str(exc)[:2000]
            state.save(update_fields=['email_status', 'email_error', 'updated_at'])


def deliver_notification_emails(state_ids):
    """Send each notification state's email to its own user and record the outcome on the state.

    Runs on ``dlux_worker`` (``dlux.tasks.send_notification_emails``) or inline
    after commit. Failures are recorded per state; the configured failure
    recipients get one alert for the batch, not one per address.
    """
    from .utils import email_switched_off, send_dlux_mail
    from .utils.mail import _alert_email_delivery_failure

    DluxNotificationState = apps.get_model('dlux', 'DluxNotificationState')
    states = DluxNotificationState.objects.filter(pk__in=list(state_ids or [])).select_related('notification', 'user')
    failed = []
    first_error = None
    subject = ''
    for state in states:
        email = str(getattr(state.user, 'email', '') or '').strip()
        if not email:
            continue
        notification = state.notification
        subject = notification.title or notification.message[:80]
        try:
            sent = send_dlux_mail(
                subject, notification.message, [email], alert_on_failure=False, feature='notifications')
        except Exception as exc:
            failed.append(email)
            first_error = first_error or exc
            state.email_status = 'failed'
            state.email_error = str(exc)[:2000]
            state.save(update_fields=['email_status', 'email_error', 'updated_at'])
            continue
        if not sent and email_switched_off():
            state.email_status = 'held'
            state.save(update_fields=['email_status', 'updated_at'])
            continue
        state.emailed_at = timezone.now()
        state.email_status = 'sent'
        state.email_error = ''
        state.save(update_fields=['emailed_at', 'email_status', 'email_error', 'updated_at'])
    if failed:
        _alert_email_delivery_failure(subject, failed, first_error)


def emit_notification_event(event):
    """Internal pipeline entrypoint. Accepts a dict or NotificationEvent."""
    if isinstance(event, dict):
        event = NotificationEvent(**event)
    if not isinstance(event, NotificationEvent):
        raise TypeError("emit_notification_event() expects a NotificationEvent or dict.")

    event.message = str(event.message or '').strip()
    if not event.message:
        return None
    if not _get_config().get('enabled', True):
        return None
    event.level = _normalize_level(event.level)
    event.request = _safe_request(event.request)
    event.user = _safe_user(event.user, event.request)
    event.scope = _infer_scope(event.scope, event.obj, event.user)
    if not event.target_url:
        event.target_url = _default_target_url(event.request)
    if not event.request_path and event.request is not None:
        event.request_path = getattr(event.request, 'path', '') or ''
    event.metadata = event.metadata if isinstance(event.metadata, dict) else {}

    if _should_dedupe(event):
        return None

    config = _get_config()
    obj_meta = _obj_metadata(event.obj)
    try:
        delivery = _apply_rules(event, config, event.scope, obj_meta)
        recipients = _resolve_recipients(event, delivery, event.scope, obj_meta)
    except Exception:
        if event.flash is not False and config.get('flash', {}).get('enabled', True):
            queue_flash_notification(event.request, _flash_payload(event, obj_meta, None))
        return None

    notification = None
    states = []
    should_persist = bool(recipients and (delivery.get('persist') or delivery.get('email')))
    if should_persist:
        try:
            notification = _create_notification(event, event.scope, obj_meta, delivery, config)
            if recipients:
                states = _create_states(notification, recipients)
        except Exception:
            notification = None
            states = []

    if delivery.get('flash') and config.get('flash', {}).get('enabled', True):
        actor_id = getattr(event.user, 'pk', None)
        actor_has_state = any(getattr(user, 'pk', None) == actor_id for user in recipients)
        queue_flash_notification(
            event.request,
            _flash_payload(event, obj_meta, notification if actor_has_state else None),
        )

    if delivery.get('email') and config.get('email', {}).get('enabled', False):
        _send_notification_email(notification, states)

    return notification


def _notify(
    message='',
    *,
    level='info',
    obj=None,
    action=None,
    category='general',
    request=None,
    user=None,
    scope=None,
    target_url=None,
    metadata=None,
    title='',
    message_key='',
    title_key='',
    to=None,
    recipients=None,
    flash=None,
    persist=None,
    email=None,
    audience_type='',
    expires_at=None,
    event_key='',
    include_actor=None,
    any_scope=False,
    source='manual',
    **options,
):
    metadata = dict(metadata or {})
    if message_key:
        metadata.setdefault('message_key', message_key)
        if not message:
            message = _translated_string(message_key, message_key, request=request)
    if title_key:
        metadata.setdefault('title_key', title_key)
        if not title:
            title = _translated_string(title_key, title_key, request=request)
    if options:
        metadata = {**metadata, **options}
    event = NotificationEvent(
        message=message,
        level=level,
        title=title or '',
        category=category or 'general',
        source=source or 'manual',
        action=action or '',
        obj=obj,
        request=request,
        user=user,
        scope=scope,
        target_url=target_url or '',
        metadata=metadata,
        to=to,
        recipients=recipients,
        flash=flash,
        persist=persist,
        email=email,
        audience_type=audience_type,
        expires_at=expires_at,
        event_key=event_key,
        include_actor=include_actor,
        any_scope=any_scope,
    )
    return emit_notification_event(event)


def _level_helper(level):
    def helper(message='', **kwargs):
        return _notify(message, level=level, **kwargs)

    return helper


class _NotifyProxy:
    def __call__(self, message='', **kwargs):
        return _notify(message, **kwargs)

    info = staticmethod(_level_helper('info'))
    success = staticmethod(_level_helper('success'))
    warning = staticmethod(_level_helper('warning'))
    error = staticmethod(_level_helper('error'))


notify = _NotifyProxy()


def _model_notification_policy(model):
    policy = getattr(model, 'dlux_notify', None)
    if policy is False:
        return None
    config = _get_config()
    automatic = dict(config.get('automatic', {}))
    if isinstance(policy, dict):
        automatic.update(policy)
    return automatic


def _model_flash_override(policy, action):
    flash_actions = policy.get('flash')
    if isinstance(flash_actions, (list, tuple, set)):
        return action in {str(item).lower() for item in flash_actions}
    if isinstance(flash_actions, bool):
        return flash_actions
    return None


def _update_summary(details):
    if not isinstance(details, dict) or not details:
        return ''
    names = [str(name) for name in details.keys() if str(name)]
    if not names:
        return ''
    if len(names) <= 3:
        return ', '.join(names)
    return ', '.join(names[:3]) + f" +{len(names) - 3}"


_CRUD_MESSAGES = {
    'create': ('notify_crud_created', 'Created {model}: {object}'),
    'delete': ('notify_crud_deleted', 'Deleted {model}: {object}'),
    'update': ('notify_crud_updated', 'Updated {model}: {object}'),
    'update_fields': ('notify_crud_updated_fields', 'Updated {model}: {object} ({fields})'),
}


def crud_message(instance, action, details=None):
    from .translations import get_strings

    model_label = str(getattr(instance._meta, 'verbose_name', instance.__class__.__name__))
    object_label = str(instance)
    summary = _update_summary(details) if action not in ('create', 'delete') else ''
    kind = action if action in ('create', 'delete') else ('update_fields' if summary else 'update')
    key, fallback = _CRUD_MESSAGES[kind]
    try:
        template = str(get_strings().get(key) or fallback)
    except Exception:
        template = fallback
    # One pass, so a model or object name containing "{fields}" stays literal.
    values = {'model': model_label, 'object': object_label, 'fields': summary}
    return re.sub(r'\{(model|object|fields)\}', lambda match: values[match.group(1)], template)


def notify_model_event(instance, action, *, details=None, activity_log=None, request=None, user=None):
    """Emit an automatic notification for a model CRUD event."""
    if instance is None:
        return None
    action = str(action or '').strip().lower()
    if action not in {'create', 'update', 'delete'}:
        return None

    policy = _model_notification_policy(instance.__class__)
    if not policy or not policy.get('scoped_model_crud', True):
        return None
    if action == 'create' and not policy.get('create', True):
        return None
    if action == 'delete' and not policy.get('delete', True):
        return None
    if action == 'update':
        update_mode = policy.get('update', 'summary')
        if update_mode == 'off':
            return None
        if update_mode == 'summary' and not details:
            return None

    obj_meta = _obj_metadata(instance)
    metadata = {
        'model_key': obj_meta.get('source_model_key', ''),
        'object_id': obj_meta.get('source_object_id', ''),
        'activity_log_id': getattr(activity_log, 'pk', None),
        'details': details or {},
        'route': getattr(instance, '_dlux_notify_route', ''),
        'surface': getattr(instance, '_dlux_notify_surface', ''),
    }
    if action == 'update' and update_mode == 'full':
        metadata['full'] = True
    explicit_flash = getattr(instance, '_dlux_notify_flash', None)
    flash_override = bool(explicit_flash) if explicit_flash is not None else _model_flash_override(policy, action)
    return _notify(
        crud_message(instance, action, details=details),
        level='success' if action in {'create', 'delete'} else 'info',
        obj=instance,
        action=action,
        category='crud',
        source=getattr(instance, '_dlux_notify_source', '') or 'scoped_model',
        request=request,
        user=user,
        metadata=metadata,
        to='watchers+related' if policy.get('watchable', True) else 'related',
        flash=flash_override,
        event_key=f"crud:activity:{activity_log.pk}" if getattr(activity_log, 'pk', None) else '',
        include_actor=bool(policy.get('include_actor', False)),
    )


def _readable_sources(user, model_key, object_ids):
    """Which of ``object_ids``, records of the model ``model_key``, may ``user`` read now?

    The same rows as the details route gives: permission, scope and the project's row filters.
    """
    from .utils.users import visible_rows

    try:
        model = apps.get_model(model_key)
    except (LookupError, ValueError):
        return []
    permission = _view_permission_for_object(model)
    if not permission or not user.has_perm(permission):
        return []
    # No number means a record that was deleted before its notice: nobody can say who could read it.
    stored = {}
    for text in filter(None, object_ids):
        try:
            # A notice keeps the number as the record was given it: a UUID in capitals, for one.
            stored.setdefault(model._meta.pk.to_python(text), []).append(text)
        except (ValidationError, ValueError, TypeError):
            pass
    rows = visible_rows(user, model).filter(pk__in=list(stored)).values_list('pk', flat=True)
    return [text for pk in rows for text in stored.get(pk, ())]


def states_for_request(request):
    """The notifications of the request's person, without those they dismissed.

    An app signed in for the person (``request.dlux_client``) gets only what is about
    records it can read itself at this moment, and what is about no record: security and
    system notices.
    """
    states = apps.get_model('dlux', 'DluxNotificationState').objects.select_related('notification').filter(
        user=request.user, dismissed_at__isnull=True)
    if not hasattr(request, 'dlux_client'):
        return states
    sources = {}
    for key, pk in states.exclude(notification__source_model_key='').order_by().values_list(
            'notification__source_model_key', 'notification__source_object_id').distinct():
        sources.setdefault(key, set()).add(pk)
    allowed = Q(notification__source_model_key='')
    for key, pks in sources.items():
        allowed |= Q(notification__source_model_key=key,
                     notification__source_object_id__in=_readable_sources(request.user, key, pks))
    return states.filter(allowed)


def _listed_changes(notification, metadata, request):
    """Every change a "Full" notice tells of, ``[{label, old, new}]``, from the details its reader may see."""
    details = metadata.get('details')
    if not metadata.get('full') or not isinstance(details, dict) or not details:
        return []
    from .translations import get_current_language_code, get_strings
    from .utils.crud import resolve_detail_field_label

    try:
        model = apps.get_model(notification.source_model_key)
    except (LookupError, ValueError):
        return []
    strings = get_strings(get_current_language_code(request))
    changes = []
    for name, change in details.items():
        if not isinstance(change, dict):
            continue
        try:
            field = model._meta.get_field(name)
        except FieldDoesNotExist:
            continue
        old, new = (_change_text(field, change.get(side), strings) for side in ('old', 'new'))
        changes.append({
            'label': str(resolve_detail_field_label(model, field, request=request, strings=strings)),
            'old': old, 'new': new,
        })
    return changes


def _change_text(field, value, strings):
    if value in (None, '', 'None'):
        return '—'
    text = str(value)
    if text in ('True', 'False') and field.get_internal_type() in ('BooleanField', 'NullBooleanField'):
        return str(strings.get('value_yes' if text == 'True' else 'value_no') or text)
    for choice, label in field.flatchoices or ():
        if str(choice) == text:
            return str(label)
    return text if len(text) <= CHANGE_TEXT_LIMIT else text[:CHANGE_TEXT_LIMIT - 1] + '…'


def _origin_text(notification, request=None):
    """The line under a notification: what it is about, in the reader's language.

    ``category`` and ``action`` are codes that rules match. The strings
    ``notification_category_<category>`` and ``action_<action>`` name them;
    a code without a name is left out, plain words are shown as they are.
    """
    from .translations import get_current_language_code, get_strings
    from .utils.activity_log import translate_activity_log_model_name

    strings = get_strings(get_current_language_code(request))
    try:
        subject = str(apps.get_model(notification.source_model_key)._meta.verbose_name)
    except (LookupError, ValueError):
        subject = notification.source_model
    subject = translate_activity_log_model_name(subject, strings=strings)

    def named(prefix, value):
        value = str(value or '')
        return strings.get(f'{prefix}_{value.lower()}') or ('' if CODE.fullmatch(value) else value)

    parts = (subject or named('notification_category', notification.category), named('action', notification.action))
    return ' · '.join(str(part) for part in parts if part)


def serialize_notification_state(state, request=None):
    notification = state.notification
    metadata = notification.metadata or {}
    if hasattr(request, 'dlux_client'):
        # The old and new values of a change: an app reads the record instead.
        metadata = {name: value for name, value in metadata.items() if name != 'details'}
    elif metadata.get('details'):
        from .utils.authorization import visible_value

        # The request's person is loaded already, with their permissions.
        reader = getattr(request, 'user', None)
        reader = reader if getattr(reader, 'pk', None) == state.user_id else state.user
        metadata = visible_value(reader, notification, 'metadata', metadata)
    return {
        'id': notification.pk,
        'state_id': state.pk,
        'title': _localized_metadata_value(metadata, 'title', notification.title, request=request),
        'message': _localized_metadata_value(metadata, 'message', notification.message, request=request),
        'level': notification.level,
        'tags': BOOTSTRAP_LEVELS.get(notification.level, 'info'),
        'category': notification.category,
        'source': notification.source,
        'action': notification.action,
        'source_model': notification.source_model,
        'source_model_key': notification.source_model_key,
        'source_object_id': notification.source_object_id,
        'source_label': notification.source_label,
        'origin': _origin_text(notification, request),
        'target_url': notification.target_url,
        'badge_enabled': notification.badge_enabled,
        'metadata': metadata,
        'changes': _listed_changes(notification, metadata, request),
        'created_at': notification.created_at.isoformat() if notification.created_at else '',
        'read': bool(state.read_at),
        'dismissed': bool(state.dismissed_at),
        'read_at': state.read_at.isoformat() if state.read_at else '',
    }


def get_notification_context(request, limit=None):
    user = getattr(request, 'user', None)
    config = _get_config()
    if not (user and getattr(user, 'is_authenticated', False)):
        return {
            'enabled': False,
            'items': [],
            'unread_count': 0,
            'unread_level': '',
            'section_counts': {},
            'config': config,
        }
    if not config.get('enabled', True):
        return {
            'enabled': False,
            'items': [],
            'unread_count': 0,
            'unread_level': '',
            'section_counts': {},
            'config': config,
        }
    now = timezone.now()
    qs = states_for_request(request).filter(
        Q(notification__expires_at__isnull=True) | Q(notification__expires_at__gt=now)
    ).order_by('-notification__created_at')
    unread_qs = qs.filter(read_at__isnull=True)
    badge_qs = unread_qs.filter(notification__badge_enabled=True)
    unread_count = badge_qs.count()
    unread_level = ''
    latest_unread = badge_qs.first()
    if latest_unread:
        unread_level = latest_unread.notification.level
    section_counts = {
        row['notification__source_model_key']: row['count']
        for row in badge_qs.exclude(notification__source_model_key='').order_by().values(
            'notification__source_model_key'
        ).annotate(count=Count('pk'))
    }
    if not config.get('drawer', {}).get('enabled', True):
        return {
            'enabled': False,
            'items': [],
            'unread_count': 0,
            'unread_level': '',
            'section_counts': section_counts,
            'config': config,
        }
    if limit is None:
        limit = config.get('drawer', {}).get('preview_limit', 8)
    return {
        'enabled': True,
        'items': [serialize_notification_state(state, request=request) for state in qs[:limit]],
        'unread_count': unread_count,
        'unread_level': unread_level,
        'section_counts': section_counts,
        'config': config,
    }


def mark_notification_read(user, notification_id, states=None):
    """Mark one of the user's notifications as read; ``states`` narrows the choice (``states_for_request()``)."""
    if states is None:
        states = apps.get_model('dlux', 'DluxNotificationState').objects.select_related('notification')
    state = states.get(
        notification_id=notification_id,
        user=user,
    )
    if not state.read_at:
        state.read_at = timezone.now()
        state.save(update_fields=['read_at', 'updated_at'])
    return state


def dismiss_notification(user, notification_id):
    DluxNotificationState = apps.get_model('dlux', 'DluxNotificationState')
    state = DluxNotificationState.objects.select_related('notification').get(
        notification_id=notification_id,
        user=user,
    )
    if bool((state.notification.metadata or {}).get('locked')):
        raise NotificationLockedError('Active notification cannot be dismissed.')
    now = timezone.now()
    update_fields = ['dismissed_at', 'updated_at']
    state.dismissed_at = now
    if not state.read_at:
        state.read_at = now
        update_fields.append('read_at')
    state.save(update_fields=update_fields)
    return state


def mark_all_notifications_read(user, states=None):
    """Mark the user's notifications as read; ``states`` narrows them (``states_for_request()``)."""
    if states is None:
        states = apps.get_model('dlux', 'DluxNotificationState').objects
    now = timezone.now()
    return states.filter(
        user=user,
        read_at__isnull=True,
        dismissed_at__isnull=True,
    ).update(read_at=now, updated_at=now)


def clear_all_notifications(user):
    """Dismiss read notification states for a user, leaving unread items visible."""
    DluxNotificationState = apps.get_model('dlux', 'DluxNotificationState')
    now = timezone.now()
    candidates = DluxNotificationState.objects.select_related('notification').filter(
        user=user,
        dismissed_at__isnull=True,
        read_at__isnull=False,
    )
    dismissible_ids = [
        state.pk
        for state in candidates
        if not bool((state.notification.metadata or {}).get('locked'))
    ]
    return DluxNotificationState.objects.filter(pk__in=dismissible_ids).update(
        read_at=now,
        dismissed_at=now,
        updated_at=now,
    )


def notification_detail_url(notification):
    try:
        return reverse('notifications_list') + f'?id={notification.pk}'
    except NoReverseMatch:
        return ''
