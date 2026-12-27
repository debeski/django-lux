"""Cache sessions with a copy in the database, so losing the cache signs nobody out.

Reads come from the cache. Every save also writes Django's ``django_session`` row,
and a session the cache no longer has (Redis emptied, restarted without its data,
or short of memory) is read from that row and put back in the cache.

Class path, cache key and cached value stay those of Django's cache engine, so a
release without the row reads the same sessions, and sessions it wrote get their
row on their next save. Django's ``cached_db`` uses another cache key and refuses
to save a session that has no row, which would sign everyone out once.

Django's cache ``SessionStore.load()`` reads every error from the cache as a
missing session: it drops the session key, and ``SessionMiddleware`` then
deletes the browser's cookie. While Redis does not answer, any request a
signed-in user makes, a panel's poll included, would sign them out for good.

This engine raises :class:`~dlux.resilient_cache.CacheUnavailable` instead, so
``dlux.cache_outage.CacheOutageMiddleware`` answers the request with its 503,
the cookie is left alone, and the session is still there when the cache answers
again. Any other error, such as a key the backend refuses, still starts an empty
session, as Django's does.

An ended session keeps an empty row until it would have expired. Redis can come back
from a crash with a snapshot older than the sign-out, session included; the worker then
ends those sessions in the cache again (:func:`end_again_after_restart`).

``dlux_settings()`` points ``SESSION_ENGINE = "django.contrib.sessions.backends.cache"``
here when the session cache is one of the fail-fast Redis caches.
"""

import logging
from functools import partial

from asgiref.sync import sync_to_async
from django.apps import apps
from django.conf import settings
from django.contrib.sessions.backends.base import CreateError, UpdateError
from django.contrib.sessions.backends.cache import SessionStore as DjangoCacheSessionStore
from django.core.cache import caches
from django.db import IntegrityError, router, transaction
from django.utils import timezone

from .resilient_cache import CacheUnavailable, is_cache_outage


logger = logging.getLogger("dlux.sessions")

ENGINE = "dlux.cache_sessions"
#: The first DjangoLux that writes the rows.
FIRST_RELEASE_WITH_ROWS = "1.19.0b1"
#: ``session_data`` of a session that was ended.
ENDED = ""
_cache_run_id = None


def engine_in_use():
    return getattr(settings, "SESSION_ENGINE", "") == ENGINE


def _rows():
    from django.contrib.sessions.models import Session

    return Session.objects


def _live_rows():
    return _rows().exclude(session_data=ENDED)


def end_rows(session_keys):
    """Mark the stored copies of ended sessions, so nothing brings them back. Returns the count."""
    return _live_rows().filter(session_key__in=list(session_keys)).update(session_data=ENDED)


def clear_session_rows():
    """Delete every stored copy; sessions still in the cache go on and are stored again."""
    return _rows().all().delete()[0] if engine_in_use() else 0


def forget_rows_from_before(source_version):
    """Drop the copies left over when an update started from a release without them.

    That release ends a session in the cache only. After a rollback to it and a
    second update, a row of a session it ended would sign that browser in again.
    """
    from packaging.version import InvalidVersion, Version

    try:
        if Version(str(source_version or "")) >= Version(FIRST_RELEASE_WITH_ROWS):
            return 0
    except InvalidVersion:
        pass
    return clear_session_rows()


def forget_rows_after_rollback(using=None):
    """Drop the copies when the last release that ran here was one without them.

    Whatever brought this release back (the Updates card, Composer on the host, a new
    image), the state row still names the release before it until the first reconcile.
    """
    from packaging.version import InvalidVersion, Version

    if not engine_in_use():
        return 0
    states = apps.get_model("dlux", "DluxUpdateState").objects
    states = states.using(using) if using else states
    recorded = states.filter(pk=1).values_list("active_version", flat=True).first()
    try:
        rolled_back = bool(recorded) and Version(recorded) < Version(FIRST_RELEASE_WITH_ROWS)
    except InvalidVersion:
        return 0
    return clear_session_rows() if rolled_back else 0


def _session_cache_run_id():
    """Which start of the session cache's Redis this is, or ``""`` for another cache."""
    client = getattr(caches[settings.SESSION_CACHE_ALIAS], "client", None)
    if not hasattr(client, "get_client"):
        return ""
    return str(client.get_client(write=True).info("server").get("run_id") or "")


def end_again_after_restart():
    """Once per start of Redis, end the sessions its snapshot may have brought back. Returns the count."""
    global _cache_run_id

    if not engine_in_use():
        return 0
    run_id = _session_cache_run_id()
    if not run_id or run_id == _cache_run_id:
        return 0
    cache = caches[settings.SESSION_CACHE_ALIAS]
    ended = _rows().filter(session_data=ENDED, expire_date__gt=timezone.now())
    keys = [SessionStore.cache_key_prefix + key for key in ended.values_list("session_key", flat=True)]
    for start in range(0, len(keys), 500):
        cache.delete_many(keys[start:start + 500])
    _cache_run_id = run_id
    return len(keys)


def _outage(exc):
    """The error to raise for ``exc``, or ``None`` when it is not a cache outage."""
    if isinstance(exc, CacheUnavailable):
        return exc
    if is_cache_outage(exc):
        return CacheUnavailable(f"The session cache did not answer: {exc}")
    return None


class SessionStore(DjangoCacheSessionStore):
    def load(self):
        try:
            session_data = self._cache.get(self.cache_key)
        except Exception as exc:
            outage = _outage(exc)
            if outage is exc:
                raise
            if outage is not None:
                raise outage from exc
            self._session_key = None
            return {}
        if session_data is None:
            session_data = self._load_row()
        if session_data is not None:
            return session_data
        self._session_key = None
        return {}

    def _load_row(self):
        """The stored copy, put back in the cache, or ``None``."""
        key = self.session_key
        row = _live_rows().filter(session_key=key, expire_date__gt=timezone.now()).first() if key else None
        session_data = self.decode(row.session_data) if row else None
        if not session_data:
            return None
        # ``add``: a save that got there first has the newer data.
        self._cache.add(self.cache_key, session_data, self.get_expiry_age(expiry=row.expire_date))
        if not _live_rows().filter(session_key=key).exists():
            # Ended while it was being read.
            self._cache.delete(self.cache_key)
            return None
        return session_data

    def _encoded(self, session_data):
        """The row's text, or ``None`` for data JSON cannot hold: that session is cached only."""
        try:
            return self.encode(session_data)
        except (TypeError, ValueError) as exc:
            logger.warning("A session is kept in the cache only, because it cannot be stored as JSON: %s", exc)
            return None

    def save(self, must_create=False):
        if self.session_key is None:
            return self.create()
        session_data = self._get_session(no_load=must_create)
        age = self.get_expiry_age()
        encoded = self._encoded(session_data)
        values = {"session_data": encoded, "expire_date": self.get_expiry_date()}
        rows = _live_rows().filter(session_key=self.session_key)
        if must_create:
            if not self._cache.add(self.cache_key, session_data, age):
                raise CreateError
            if encoded is not None:
                try:
                    with transaction.atomic(using=router.db_for_write(rows.model)):
                        rows.create(session_key=self.session_key, **values)
                except IntegrityError:
                    self._cache.delete(self.cache_key)
                    raise CreateError from None
            return
        stored = rows.update(**values) if encoded is not None else rows.delete()[0]
        if not stored:
            if self._cache.get(self.cache_key) is None or _rows().filter(
                session_key=self.session_key, session_data=ENDED,
            ).exists():
                raise UpdateError
            if encoded is not None:
                rows.update_or_create(session_key=self.session_key, defaults=values)
        self._cache.set(self.cache_key, session_data, age)
        if _rows().filter(session_key=self.session_key, session_data=ENDED).exists():
            # Ended while it was being saved.
            self._cache.delete(self.cache_key)
            raise UpdateError

    def exists(self, session_key):
        return super().exists(session_key) or (
            bool(session_key) and _rows().filter(session_key=session_key).exists()
        )

    def delete(self, session_key=None):
        session_key = session_key or self.session_key
        if not session_key:
            return
        # The cache first: if it does not answer, nothing is half ended. And again
        # after the row, for a request that read the row in between.
        super().delete(session_key)
        end_rows([session_key])
        super().delete(session_key)
        using = router.db_for_write(_rows().model)
        if transaction.get_connection(using).in_atomic_block:
            # Until the commit other requests still read the row as it was.
            transaction.on_commit(partial(super().delete, session_key), using=using)

    @classmethod
    def clear_expired(cls):
        _rows().filter(expire_date__lt=timezone.now()).delete()

    async def aload(self):
        return await sync_to_async(self.load)()

    async def asave(self, must_create=False):
        return await sync_to_async(self.save)(must_create=must_create)

    async def aexists(self, session_key):
        return await sync_to_async(self.exists)(session_key)

    async def adelete(self, session_key=None):
        return await sync_to_async(self.delete)(session_key)

    @classmethod
    async def aclear_expired(cls):
        return await sync_to_async(cls.clear_expired)()
