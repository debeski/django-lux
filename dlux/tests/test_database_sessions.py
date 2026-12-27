"""dlux.cache_sessions keeps a copy of every session, so losing the cache signs nobody out."""

import datetime
from contextlib import contextmanager
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest import mock

from asgiref.sync import async_to_sync
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.base import CreateError, UpdateError
from django.contrib.sessions.backends.cache import SessionStore as DjangoCacheStore
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from dlux import cache_sessions
from dlux.cache_sessions import SessionStore
from dlux.models import SystemSettings
from dlux.resilient_cache import CacheUnavailable

ENGINE = "dlux.cache_sessions"


@override_settings(SESSION_ENGINE=ENGINE)
class StoreTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def saved(self, **data):
        store = SessionStore()
        store.update(data or {"who": "ali"})
        store.save()
        return store.session_key

    def test_a_session_survives_an_emptied_cache_and_goes_back_into_it(self):
        key = self.saved()
        cache.clear()
        store = SessionStore(key)
        self.assertEqual(store["who"], "ali")
        self.assertEqual(store.session_key, key)
        with self.assertNumQueries(0):
            self.assertEqual(SessionStore(key)["who"], "ali")

    def test_a_cached_session_needs_no_query_and_a_save_two(self):
        key = self.saved()
        store = SessionStore(key)
        with self.assertNumQueries(0):
            store["n"] = 1
        with self.assertNumQueries(2):
            store.save()

    def test_the_cache_keeps_djangos_key_and_value(self):
        """A rollback reads the sessions this engine wrote, and the other way round."""
        key = self.saved()
        self.assertEqual(DjangoCacheStore(key)["who"], "ali")

        older = DjangoCacheStore()
        older["who"] = "sara"
        older.save()
        self.assertFalse(Session.objects.filter(session_key=older.session_key).exists())
        store = SessionStore(older.session_key)
        store["n"] = 1
        store.save()
        cache.clear()
        self.assertEqual(dict(SessionStore(older.session_key).items()), {"who": "sara", "n": 1})

    def test_an_ended_session_stays_ended(self):
        key = self.saved()
        open_elsewhere = SessionStore(key)
        open_elsewhere["n"] = 1
        SessionStore(key).delete()
        self.assertEqual(SessionStore(key).load(), {})
        with self.assertRaises(UpdateError):
            open_elsewhere.save()
        cache.clear()
        self.assertEqual(SessionStore(key).load(), {})
        self.assertEqual(Session.objects.get(session_key=key).session_data, cache_sessions.ENDED)

    def test_a_session_ended_while_its_row_is_read_is_not_put_back(self):
        key = self.saved()
        cache.clear()
        store = SessionStore(key)
        real_add = store._cache.add

        def ended_first(*args, **kwargs):
            SessionStore(key).delete()
            return real_add(*args, **kwargs)

        with mock.patch.object(store._cache, "add", side_effect=ended_first):
            self.assertEqual(store.load(), {})
        self.assertEqual(SessionStore(key).load(), {})

    def test_a_session_ended_while_it_is_saved_is_not_put_back(self):
        key = self.saved()
        store = SessionStore(key)
        store["n"] = 1
        real_set = store._cache.set

        def ended_first(*args, **kwargs):
            SessionStore(key).delete()
            return real_set(*args, **kwargs)

        with mock.patch.object(store._cache, "set", side_effect=ended_first), self.assertRaises(UpdateError):
            store.save()
        self.assertEqual(SessionStore(key).load(), {})

    def test_a_session_ended_in_a_transaction_goes_from_the_cache_after_it(self):
        """Another request read the row before the commit, and put the session back."""
        key = self.saved()
        store = SessionStore(key)
        with self.captureOnCommitCallbacks(execute=True):
            store.delete(key)
            store._cache.set(SessionStore(key).cache_key, {"who": "ali"})
        self.assertEqual(SessionStore(key).load(), {})

    def test_an_unreachable_cache_ends_nothing_by_halves(self):
        key = self.saved()
        store = SessionStore(key)
        with mock.patch.object(store._cache, "delete", side_effect=CacheUnavailable("down")):
            with self.assertRaises(CacheUnavailable):
                store.delete()
        self.assertTrue(Session.objects.filter(session_key=key).exists())
        self.assertEqual(SessionStore(key)["who"], "ali")

    def test_an_expired_row_signs_nobody_in_and_is_cleared(self):
        key, kept = self.saved(), self.saved()
        Session.objects.filter(session_key=key).update(expire_date=timezone.now() - timedelta(seconds=1))
        cache.clear()
        self.assertEqual(SessionStore(key).load(), {})

        from dlux.jobs import clear_expired_sessions

        clear_expired_sessions.func()
        self.assertEqual(list(Session.objects.values_list("session_key", flat=True)), [kept])

    def test_the_row_expires_with_the_session(self):
        store = SessionStore()
        store["who"] = "ali"
        store.set_expiry(600)
        store.save()
        left = Session.objects.get(session_key=store.session_key).expire_date - timezone.now()
        self.assertTrue(timedelta(seconds=590) < left <= timedelta(seconds=600), left)

    def test_a_row_signed_with_another_secret_key_is_refused(self):
        key = self.saved()
        cache.clear()
        with override_settings(SECRET_KEY="another-key-entirely-0123456789-0123456789"):
            self.assertEqual(SessionStore(key).load(), {})

    def test_data_json_cannot_hold_stays_in_the_cache_only(self):
        key = self.saved()
        store = SessionStore(key)
        store["day"] = datetime.date(2026, 12, 19)
        with self.assertLogs("dlux.sessions", level="WARNING"):
            store.save()
        self.assertEqual(SessionStore(key)["day"], datetime.date(2026, 12, 19))
        self.assertFalse(Session.objects.filter(session_key=key).exists(), "an old copy must not come back")
        with self.assertLogs("dlux.sessions", level="WARNING"):
            store.save()

    def test_a_key_already_in_the_table_is_not_reused(self):
        key = self.saved()
        cache.clear()
        self.assertTrue(SessionStore().exists(key))
        with self.assertRaises(CreateError):
            SessionStore(key).save(must_create=True)
        self.assertEqual(SessionStore(key)["who"], "ali")

    def test_a_new_key_keeps_the_data_and_drops_the_old_row(self):
        key = self.saved()
        store = SessionStore(key)
        store.cycle_key()
        self.assertNotEqual(store.session_key, key)
        live = Session.objects.exclude(session_data=cache_sessions.ENDED)
        self.assertEqual(list(live.values_list("session_key", flat=True)), [store.session_key])
        store.flush()
        self.assertFalse(live.exists())

    def restart_redis_with(self, *snapshot, run_id="run-2"):
        """Redis is back from a crash, holding the sessions of its last snapshot."""
        for key, data in snapshot:
            cache.set(SessionStore.cache_key_prefix + key, data)
        with mock.patch.object(cache_sessions, "_session_cache_run_id", return_value=run_id):
            return cache_sessions.end_again_after_restart()

    def test_a_snapshot_does_not_bring_an_ended_session_back(self):
        ended, kept = self.saved(), self.saved(who="sara")
        SessionStore(ended).delete()
        with mock.patch.object(cache_sessions, "_cache_run_id", "run-1"):
            self.assertEqual(self.restart_redis_with((ended, {"who": "ali"}), (kept, {"who": "sara"})), 1)
            self.assertEqual(SessionStore(ended).load(), {})
            self.assertEqual(SessionStore(kept)["who"], "sara")
            with self.assertNumQueries(0):
                self.assertEqual(self.restart_redis_with(), 0)

    def test_a_session_from_a_snapshot_cannot_be_saved_again(self):
        key = self.saved()
        SessionStore(key).delete()
        cache.set(SessionStore.cache_key_prefix + key, {"who": "ali"})
        store = SessionStore(key)
        store["n"] = 1
        with self.assertRaises(UpdateError):
            store.save()

    def test_another_cache_has_no_restart_to_look_for(self):
        self.assertEqual(cache_sessions._session_cache_run_id(), "")
        self.assertEqual(cache_sessions.end_again_after_restart(), 0)

    def test_the_async_side_does_the_same(self):
        async def run():
            store = SessionStore()
            await store.aset("who", "ali")
            await store.asave()
            await cache.aclear()
            again = SessionStore(store.session_key)
            value = await again.aget("who")
            await again.aflush()
            return value, await SessionStore(store.session_key).aload()

        self.assertEqual(async_to_sync(run)(), ("ali", {}))


class EarlierReleaseTests(TestCase):
    """1.18 ends sessions in the cache only; a second update must not revive them."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def signed_out_on_the_earlier_release(self):
        store = SessionStore()
        store["who"] = "ali"
        store.save()
        DjangoCacheStore(store.session_key).delete()
        return store.session_key

    @override_settings(SESSION_ENGINE=ENGINE)
    def test_an_update_from_a_release_without_rows_clears_them(self):
        for source in ("1.18.10", "1.8.0", ""):
            with self.subTest(source=source):
                key = self.signed_out_on_the_earlier_release()
                signed_in = SessionStore()
                signed_in["who"] = "sara"
                signed_in.save()
                cache_sessions.forget_rows_from_before(source)
                self.assertEqual(SessionStore(key).load(), {})
                self.assertEqual(SessionStore(signed_in.session_key)["who"], "sara")

    @override_settings(SESSION_ENGINE=ENGINE)
    def test_an_update_from_a_release_with_rows_keeps_them(self):
        key = self.signed_out_on_the_earlier_release()
        for source in ("1.19.0b1", "1.19.0", "1.20.1"):
            self.assertEqual(cache_sessions.forget_rows_from_before(source), 0)
        self.assertTrue(Session.objects.filter(session_key=key).exists())

    @override_settings(SESSION_ENGINE=ENGINE)
    def test_coming_back_by_any_route_clears_them(self):
        """An update run on the host leaves no run row: the recorded version tells."""
        from django.core.management import call_command

        from dlux.models.updater import DluxUpdateState
        from dlux.updater.service import UpdateService

        DluxUpdateState.load()
        with self.temporary_store() as store:
            for back in (lambda: call_command("migrate", verbosity=0), UpdateService(store=store).reconcile):
                key = self.signed_out_on_the_earlier_release()
                DluxUpdateState.objects.update(active_version="1.18.10", baked_version="1.18.10")
                back()
                self.assertEqual(SessionStore(key).load(), {})
            for recorded in ("1.19.0b4", "", "not a version"):
                key = self.signed_out_on_the_earlier_release()
                DluxUpdateState.objects.update(active_version=recorded)
                self.assertEqual(cache_sessions.forget_rows_after_rollback(), 0)
                self.assertEqual(SessionStore(key)["who"], "ali")

    @contextmanager
    def temporary_store(self):
        from dlux.updater.runtime import RuntimeStore

        with TemporaryDirectory() as folder:
            yield RuntimeStore(folder).ensure()

    @override_settings(SESSION_ENGINE="django.contrib.sessions.backends.db")
    def test_database_sessions_are_never_cleared(self):
        self.signed_out_on_the_earlier_release()
        self.assertEqual(cache_sessions.forget_rows_from_before("1.18.10"), 0)
        self.assertEqual(cache_sessions.clear_session_rows(), 0)
        self.assertEqual(Session.objects.count(), 1)

    def test_a_finished_update_clears_them(self):
        from dlux.models.updater import DluxImageUpdate, DluxUpdateRun, DluxUpdateState
        from dlux.updater.service import UpdateService

        DluxUpdateState.load()
        service = UpdateService(store=mock.Mock())
        with mock.patch("dlux.cache_sessions.forget_rows_from_before") as forget, \
                mock.patch.object(service, "_mirror_inline_progress"):
            run = DluxUpdateRun.objects.create(action=DluxUpdateRun.ACTION_APPLY, source_version="1.18.10")
            service._complete(run)
            forget.assert_called_once_with("1.18.10")
            forget.reset_mock()
            service._complete_image_update(DluxImageUpdate.objects.create(source_version="1.18.9"), "1.19.0")
            forget.assert_called_once_with("1.18.9")
            forget.reset_mock()
            rollback = DluxUpdateRun.objects.create(action=DluxUpdateRun.ACTION_ROLLBACK, source_version="1.19.0")
            service._complete(rollback)
            forget.assert_not_called()


@override_settings(SESSION_ENGINE=ENGINE)
class SignedInTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        row = SystemSettings.load()
        row.is_configured = True
        row.save()
        self.user = get_user_model().objects.create_user("ali", password="pw-123456-x")
        self.url = reverse("user_profile")

    def sign_in(self):
        client = Client()
        response = client.post(reverse("login"), {"username": "ali", "password": "pw-123456-x"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.get(self.url).status_code, 200)
        return client, client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_an_emptied_cache_signs_nobody_out(self):
        client, key = self.sign_in()
        cache.clear()
        self.assertEqual(client.get(self.url).status_code, 200)
        self.assertEqual(client.cookies[settings.SESSION_COOKIE_NAME].value, key)

    def test_a_signed_out_cookie_is_dead_with_and_without_the_cache(self):
        client, key = self.sign_in()
        client.post(reverse("logout"))
        for _ in range(2):
            thief = Client()
            thief.cookies[settings.SESSION_COOKIE_NAME] = key
            self.assertEqual(thief.get(self.url).status_code, 302)
            cache.clear()

    def test_a_device_ended_from_the_profile_stays_out(self):
        here, _ = self.sign_in()
        there, key = self.sign_in()
        here.post(reverse("revoke_profile_session", args=[key]), {"current_password": "pw-123456-x"})
        self.assertEqual(Session.objects.get(session_key=key).session_data, cache_sessions.ENDED)
        cache.clear()
        self.assertEqual(there.get(self.url).status_code, 302)
        self.assertEqual(here.get(self.url).status_code, 200)

    def test_ending_the_other_sessions_ends_their_rows(self):
        from dlux.auth.trust import terminate_other_user_sessions

        here, kept = self.sign_in()
        there, _ = self.sign_in()
        self.assertEqual(terminate_other_user_sessions(self.user, keep_session_key=kept), 1)
        cache.clear()
        self.assertEqual(there.get(self.url).status_code, 302)
        self.assertEqual(here.get(self.url).status_code, 200)

    def test_other_peoples_sessions_are_not_read_one_by_one(self):
        client, key = self.sign_in()
        for number in range(25):
            store = SessionStore()
            store["n"] = number
            store.save()
        with mock.patch("dlux.views.profile._load_session_from_configured_backend", return_value=(None, {}, None)) as load:
            self.assertEqual(client.get(self.url).status_code, 200)
        self.assertLessEqual(load.call_count, 1)
        with mock.patch("django.contrib.sessions.models.Session.get_decoded", side_effect=AssertionError("scanned")):
            from dlux.auth.trust import terminate_other_user_sessions

            terminate_other_user_sessions(self.user, keep_session_key=key)

    def test_a_changed_password_ends_a_session_kept_only_in_the_table(self):
        there, _ = self.sign_in()
        cache.clear()
        self.user.set_password("another-pw-99")
        self.user.save()
        self.assertEqual(there.get(self.url).status_code, 302)
