"""Prune old activity-log rows per the System Settings ``log_config`` retention policy.

The worker does the same once a day (``dlux.tasks.prune_activity_log``); this is for a
look beforehand and for a site without a worker. The rules are those of
``dlux.utils.activity_log.prune_activity_log``.

Usage:
    manage.py dlux_prune_activity_log [--dry-run]
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Delete activity-log rows older than the configured per-category retention."

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help="Report what would be deleted without deleting anything.",
        )

    def handle(self, *args, **options):
        from dlux.utils.activity_log import prune_activity_log

        dry_run = options.get('dry_run')
        total = 0
        for category, days, cutoff, count in prune_activity_log(dry_run=dry_run):
            if not days:
                self.stdout.write(f"  • {category}: keep forever (retention_days=0) — skipped")
                continue
            total += count
            verb = "would delete" if dry_run else "deleted"
            self.stdout.write(
                f"  • {category}: {verb} {count} row(s) older than {days} day(s) (before {cutoff.isoformat()})"
            )
        prefix = "[dry-run] " if dry_run else ""
        self.stdout.write(self.style.SUCCESS(f"{prefix}Activity-log prune complete: {total} row(s)."))
