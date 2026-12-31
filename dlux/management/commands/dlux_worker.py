"""Run DjangoLux's task worker: queued tasks and ``DLUX_TASK_SCHEDULE``."""

import signal

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Run queued and scheduled tasks from the DjangoLux task queue."

    def add_arguments(self, parser):
        parser.add_argument("--threads", type=int, default=None, help="Tasks run at once (default DLUX_TASK_RUNNER['threads']).")
        parser.add_argument("--queue", action="append", dest="queues", help="Queue to take work from; repeat for several.")
        parser.add_argument("--no-schedule", action="store_true", help="Run queued work only; leave DLUX_TASK_SCHEDULE to other workers.")
        parser.add_argument("--burst", action="store_true", help="Run what is due now in this thread, then exit.")
        parser.add_argument("--check", action="store_true",
                            help="Exit 0 when a worker on this host has a fresh heartbeat (a container healthcheck).")

    def execute(self, *args, **options):
        # The healthcheck runs every 30 seconds with a time limit; Django's system
        # checks take most of it on a small server and say nothing about the worker.
        if options.get("check"):
            options["skip_checks"] = True
        return super().execute(*args, **options)

    def handle(self, *args, **options):
        from dlux.taskrunner.worker import Worker

        if options["check"]:
            import socket

            from django.db import Error as DatabaseError, connection, transaction

            from dlux.taskrunner.queue import live_dlux_workers

            # The worker's own heartbeat stays fresh for its stale window after
            # the database goes away; this process asks the database itself.
            try:
                connection.ensure_connection()
                with transaction.atomic():
                    alive = live_dlux_workers().filter(hostname=socket.gethostname()[:255]).exists()
            except DatabaseError as exc:
                raise CommandError(f"The database does not answer: {exc}") from exc
            if not alive:
                raise CommandError("No dlux_worker on this host has a fresh heartbeat.")
            self.stdout.write("ok")
            return
        from dlux.updater.own_migrations import wait_for_own_migrations

        wait_for_own_migrations()
        worker = Worker(threads=options["threads"], queues=options["queues"], schedule=not options["no_schedule"])
        if options["burst"]:
            done = worker.run_burst()
            self.stdout.write(f"Ran {done} task(s).")
            return
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, worker.stop)
        worker.run()
