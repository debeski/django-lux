"""A release that an update put on the runtime volume waits for its own migrations before it serves."""
import asyncio
import os
import tempfile
import threading
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.db import OperationalError, connection
from django.db.migrations.recorder import MigrationRecorder
from django.http import HttpResponse
from django.test import SimpleTestCase, TestCase, override_settings

from dlux.middleware import DluxMiddleware
from dlux.updater import own_migrations


def last_migration():
    return max(name for app, name in MigrationRecorder(connection).applied_migrations() if app == 'dlux')


class MissingTests(TestCase):
    def test_a_migrated_database_misses_none(self):
        self.assertEqual(own_migrations.missing_migrations(), set())

    def test_the_one_that_is_not_applied(self):
        name = last_migration()
        MigrationRecorder(connection).record_unapplied('dlux', name)
        self.assertEqual(own_migrations.missing_migrations(), {name})

    def test_a_database_of_a_later_release_and_other_apps_do_not_count(self):
        MigrationRecorder(connection).record_applied('dlux', '9999_later')
        MigrationRecorder(connection).migration_qs.exclude(app='dlux').delete()
        self.assertEqual(own_migrations.missing_migrations(), set())

    @override_settings(MIGRATION_MODULES={'dlux': None})
    def test_a_site_that_keeps_no_migrations(self):
        self.assertEqual(own_migrations.missing_migrations(), set())


class WaitTests(SimpleTestCase):
    def wait(self, *answers):
        """The pauses that were made, and what was logged."""
        pauses = []
        with mock.patch.object(own_migrations, 'missing_migrations', side_effect=list(answers)), \
                mock.patch.object(own_migrations, 'connection') as used, \
                mock.patch.object(own_migrations.time, 'sleep', side_effect=pauses.append), \
                self.assertLogs('dlux', 'WARNING') as logs:
            own_migrations.logger.warning('begin')
            own_migrations._wait()
        used.close.assert_called_once_with()
        used.close_pool.assert_called_once_with()
        return pauses, logs.output[1:]

    def test_nothing_missing_costs_no_pause(self):
        self.assertEqual(self.wait(set()), ([], []))

    def test_until_the_last_one_is_there(self):
        pauses, logs = self.wait({'0002_b', '0001_a'}, {'0002_b'}, set())
        self.assertEqual(len(pauses), 2)
        self.assertEqual(len(logs), 1, 'said once')
        self.assertIn('0001_a, 0002_b', logs[0])

    def test_where_nobody_migrates_the_site_opens_in_the_end(self):
        with mock.patch.object(own_migrations, 'LONGEST_WAIT', 0):
            pauses, logs = self.wait({'0001_a'})
        self.assertEqual(pauses, [])
        self.assertIn('0001_a', logs[0])
        self.assertTrue(logs[0].startswith('ERROR'))

    def test_a_database_that_is_away_is_not_waited_for(self):
        pauses, logs = self.wait(OperationalError('gone'))
        self.assertEqual(pauses, [])
        self.assertEqual(len(logs), 1)


class WhoWaitsTests(SimpleTestCase):
    def volume(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        module = root / 'releases' / '9.9.9' / 'site' / 'dlux' / 'updater' / 'own_migrations.py'
        module.parent.mkdir(parents=True)
        module.touch()
        self.enterContext(mock.patch.dict(os.environ, {'DLUX_UPDATE_RUNTIME_ROOT': str(root)}))
        return module

    def test_only_a_release_from_the_runtime_volume(self):
        module = self.volume()
        self.assertFalse(own_migrations._from_runtime_volume(), 'the copy that runs here is not on it')
        with mock.patch.object(own_migrations, '_wait') as waited:
            own_migrations.wait_for_own_migrations()
            waited.assert_not_called()
            with mock.patch.object(own_migrations, '__file__', str(module)):
                self.assertTrue(own_migrations._from_runtime_volume())
                own_migrations.wait_for_own_migrations()
            waited.assert_called_once_with()

    def test_not_in_the_thread_that_forks_or_that_runs_an_event_loop(self):
        seen = []
        with mock.patch.object(own_migrations, '_from_runtime_volume', return_value=True), \
                mock.patch.object(own_migrations, '_wait', side_effect=lambda: seen.append(threading.current_thread())):
            async def serve():
                own_migrations.wait_for_own_migrations()

            asyncio.run(serve())
        self.assertEqual(len(seen), 1)
        self.assertIsNot(seen[0], threading.current_thread())

    def test_the_site_before_it_answers_and_the_worker_before_it_works(self):
        with mock.patch.object(own_migrations, 'wait_for_own_migrations') as waited:
            DluxMiddleware(lambda request: HttpResponse())
            waited.assert_called_once_with()
            waited.reset_mock()
            order = []
            waited.side_effect = lambda: order.append('waited')
            with mock.patch('dlux.taskrunner.worker.Worker') as worker:
                worker.side_effect = lambda **_options: order.append('worker') or mock.Mock(run_burst=lambda: 0)
                call_command('dlux_worker', burst=True, stdout=mock.Mock())
            self.assertEqual(order, ['waited', 'worker'])
