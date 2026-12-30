"""DjangoLux's background tasks, run by ``dlux_worker``.

Their names stay ``dlux.tasks.*``. Callers send by name through
``dlux.taskrunner.enqueue`` and never import this module, which is what keeps it
out of the backup/reports/updater import knot.
"""

import logging
import random

from .ocr import RETRY_DELAYS as OCR_RETRY_DELAYS
from .taskrunner import Retry, task, worker_started
from .taskrunner.config import MAIL_PRIORITY, MAIL_QUEUE

logger = logging.getLogger("dlux")


@task(name="dlux.tasks.build_report_backup")
def build_report_backup(backup_pk):
    from .reports import run_report_backup

    run_report_backup(backup_pk)


def system_backup_lost(backup_pk, passphrase=""):
    """``on_lost`` for a backup run: fail its row now instead of after the stall timeout."""
    from .backup import fail_lost_system_backup

    fail_lost_system_backup(backup_pk)


def system_restore_lost(restore_pk, passphrase=""):
    """``on_lost`` for a restore run: a restore has no stall reaper, so this is its only guard."""
    from .backup import fail_lost_system_restore

    fail_lost_system_restore(restore_pk)


def background_job_lost(job_pk):
    """``on_lost`` for ``run_job``: fail the job row so the polling page stops waiting."""
    from .background_jobs import job_lost

    job_lost(job_pk)


@task(name="dlux.tasks.run_job", on_lost=background_job_lost)
def run_background_job(job_pk):
    """A long request (export, data reset) handed off by web; see ``dlux.background_jobs``."""
    from .background_jobs import run_job

    run_job(job_pk)


@task(name="dlux.tasks.build_system_backup", sensitive=True, on_lost=system_backup_lost)
def build_system_backup(backup_pk, passphrase=""):
    from .backup import retry_countdown_for, run_system_backup

    run_system_backup(backup_pk, passphrase=passphrase, allow_passphrase_retry=True)
    # Re-queue ourselves rather than blocking the worker for the retry delay.
    # Carrying the original arguments is also the only way a passphrase-
    # protected backup can be retried at all — the passphrase is never stored
    # (the dlux queue keeps it encrypted until the run ends).
    countdown = retry_countdown_for(backup_pk)
    if countdown is not None:
        build_system_backup.using(countdown=countdown).enqueue(backup_pk, passphrase)


@task(name="dlux.tasks.restore_system_backup", sensitive=True, on_lost=system_restore_lost)
def restore_system_backup(restore_pk, passphrase="", old_key="", clear_secrets=False):
    from .backup import run_system_restore

    run_system_restore(restore_pk, passphrase=passphrase, old_key=old_key, clear_secrets=clear_secrets)


# Mail: queued by dlux.utils.mail.queue_dlux_mail so no request waits on SMTP.
# Sensitive because OTP codes and reset links are secrets; on the mail queue,
# which every worker serves with a thread of its own.
@task(name="dlux.tasks.send_mail", sensitive=True, priority=MAIL_PRIORITY, queue_name=MAIL_QUEUE)
def send_mail(subject, message, recipient_list, from_email=None, alert_on_failure=True):
    from .utils.mail import send_dlux_mail

    send_dlux_mail(subject, message, recipient_list, from_email=from_email, alert_on_failure=alert_on_failure)


@task(name="dlux.tasks.send_notification_emails", priority=MAIL_PRIORITY, queue_name=MAIL_QUEUE)
def send_notification_emails(state_ids):
    from .notifications import deliver_notification_emails

    deliver_notification_emails(state_ids)


@task(name="dlux.tasks.tell_app_abilities", priority=MAIL_PRIORITY, queue_name=MAIL_QUEUE)
def tell_app_abilities(app_pk, names):
    from .auth.app_abilities import tell_of_new

    tell_of_new(app_pk, names)


@task(name="dlux.tasks.run_scheduled_system_backup")
def run_scheduled_system_backup():
    from .backup import run_scheduled_system_backup as run

    run()


# Weather: web has no route to the internet in a generated stack, the worker
# does. Both write their answer to the shared cache for web to read.
@task(name="dlux.tasks.weather_refresh")
def weather_refresh(location, units, language, encrypted_api_key):
    from .weather import WeatherUnavailable, refresh_reading

    try:
        refresh_reading(location, units, language, encrypted_api_key)
    except WeatherUnavailable:
        pass  # recorded in the cache for web to report


@task(name="dlux.tasks.weather_search")
def weather_search(token, query, encrypted_api_key):
    from .weather import run_search

    run_search(token, query, encrypted_api_key)


# Google and Apple sign-in: the code exchange and the key fetch go through the
# Composer relay, which only the worker may write. The answer goes to the cache.
@task(name="dlux.tasks.social_exchange")
def social_exchange(flow_id):
    from .auth.social import run_exchange

    run_exchange(flow_id)


@task(name="dlux.tasks.api_status_probe")
def api_status_probe():
    from .utils.api_status import refresh_api_status

    refresh_api_status()


@task(name="dlux.tasks.dlux_update_check")
def dlux_update_check():
    # Reliable, persistent trigger for the daily DjangoLux update check. The
    # isolated updater worker still *processes* the queued check; this only
    # enqueues one when due, so the schedule survives updater-worker restarts
    # instead of living solely in that worker's in-memory countdown.
    from .updater.service import queue_daily_check_if_due

    queue_daily_check_if_due()


def _end_sessions_a_restart_brought_back():
    from .cache_sessions import end_again_after_restart

    try:
        end_again_after_restart()
    except Exception:
        logger.warning("Could not check the session cache after a restart; retrying next tick.", exc_info=True)


@task(name="dlux.tasks.dlux_state_tick")
def dlux_state_tick():
    """One iteration of the DjangoLux write-side loop.

    This is what the `dlux-updater` service's worker loop used to do. It
    moved into the task worker once Composer took over executing updates: the
    only writes left are small JSON files in the runtime volume's `state/`
    directory — update intents, the agent bridge, control-link pairing and the
    snapshot — so a dedicated always-on container is no longer warranted. The
    worker is already resident, already runs under the release supervisor, and
    is not network-facing.

    Guarded by a short cache lock so two concurrent ticks never race over the
    same files. (``dlux_worker`` never overlaps a schedule entry with itself;
    the lock also covers an operator running the task by hand.) `process_next()` is
    separately safe (it claims rows with `select_for_update`), but the bridge
    writes are not.
    """
    from django.core.cache import cache

    # add() is atomic; the timeout bounds a tick that dies mid-flight.
    if not cache.add("dlux.state_tick.lock", "1", 120):
        return
    try:
        _end_sessions_a_restart_brought_back()
        from .updater import UpdaterError
        from .updater.agent_bridge import (
            consume_agent_requests, publish_agent_results, publish_agent_snapshot,
        )
        from .updater.service import (
            UpdateService, queue_channel_switch_check, reconcile_channel_policy,
            reconcile_check_policy, reconcile_secrets_key, reconcile_state_if_due,
            record_worker_volume_report,
            tick_ops_run,
        )

        try:
            service = UpdateService()
        except UpdaterError as exc:
            # The worker owns the runtime volume, so it is the only process
            # whose writability verdict means anything. Record it and stop:
            # web reads it from the state row instead of probing a mount it
            # is deliberately given read-only.
            record_worker_volume_report(str(exc))
            return
        record_worker_volume_report()
        # Before any intent is processed: the versions the Options card shows
        # (and the rollback target it offers) come from the state row, and
        # nothing else refreshes it against the installed package.
        reconcile_state_if_due(service)
        # The worker is the only writer of the channel policy. Applying a
        # pending request before any intent is processed means a check
        # queued in the same tick already resolves against the new channel.
        try:
            reconcile_channel_policy(service)
        except UpdaterError:
            pass
        try:
            reconcile_check_policy(service)
        except (UpdaterError, OSError):
            pass
        try:
            reconcile_secrets_key(service)
        except (UpdaterError, OSError):
            pass
        service.recover_lost_operation()
        consume_agent_requests(service)
        # After the agent's requests, so an update it asks for is not refused
        # because this check got in first.
        queue_channel_switch_check(service)
        service.process_next()
        # A manual check waits for Composer's fresh report; this finishes it.
        service.tick_check_request()
        # And a report Composer wrote since: its own schedule, or a late answer.
        service.follow_composer_report()
        # Operations card: hand a queued operation to Composer, or finish one.
        tick_ops_run(service)
        # Composer executes an inline package update; this reads back its ack
        # and finishes the run. Without it a handed-off run never ends.
        service.tick_package_update()
        service.tick_image_update()
        service.tick_control_link()
        publish_agent_results(service.store)
        publish_agent_snapshot(service.store)
    finally:
        cache.delete("dlux.state_tick.lock")


@task(name="dlux.tasks.ocr_background")
def ocr_background():
    from .ocr.background import tick

    return tick()


@task(name="dlux.tasks.file_text_index")
def file_text_index():
    """Keep the search indexes over the texts of files and over the second labels; see ``dlux.text_index``."""
    from .text_index import files, labels

    now = files.keep()
    labels.keep()
    return now


@task(name="dlux.tasks.ocr_saved_document")
def ocr_saved_document(model_label, pk, fields):
    """Hash a saved document's OCR files and queue OCR, off web's request thread."""
    from django.apps import apps

    from .ocr.service import saved_file_changed

    try:
        model = apps.get_model(model_label)
    except LookupError:
        return
    saved_file_changed(model, pk, list(fields))


@task(name="dlux.tasks.ocr_file", takes_context=True, requeue_lost=True, max_retries=len(OCR_RETRY_DELAYS))
def ocr_file(context, result_id):
    """Read one ``FileText`` row's file.

    A busy engine (it is reading another file) is waited out with short, spread
    retries that do not count: a backlog larger than the engine's capacity would
    otherwise give files up for no fault. An unavailable service is waited out
    with growing delays, and the file is given up once they are used.
    """
    from .ocr.client import OCRBusy, OCRUnavailable
    from .ocr.service import give_up, run, run_was_recovered

    try:
        # A run put back after its worker died finds the row still "running"
        # under the claim the dead worker held; it takes that claim over. So
        # does a retry, when the database was away too long to end the claim.
        if context.retries or run_was_recovered(context.run_id):
            run(result_id, takeover=True)
        else:
            run(result_id)
    except OCRBusy as exc:
        wait = max(1, int(exc.retry_after or 30))
        raise Retry(wait + random.randint(0, wait), counts=False) from exc
    except OCRUnavailable as exc:
        if context.retries >= len(OCR_RETRY_DELAYS):
            give_up(result_id, f"{exc} (gave up after {context.retries} retries)")
            return
        raise Retry(OCR_RETRY_DELAYS[context.retries]) from exc


@task(name="dlux.tasks.clear_expired_sessions")
def clear_expired_sessions():
    from importlib import import_module

    from django.conf import settings

    import_module(settings.SESSION_ENGINE).SessionStore.clear_expired()


@task(name="dlux.tasks.prune_activity_log")
def prune_activity_log():
    from .utils.activity_log import prune_activity_log as prune

    prune()


@task(name="dlux.tasks.clean_second_labels")
def clean_second_labels():
    from .second_labels import clean

    clean()


@task(name="dlux.tasks.reap_stalled_system_backups")
def reap_stalled_system_backups():
    from .backup import reap_stalled_system_backups as reap

    reap()


def reap_backups_on_worker_start(**_kwargs):
    """Clear backups abandoned by the worker instance we are replacing.

    A worker that is OOM-killed or restarted mid-build never runs the
    failure path, so its row stays 'running' with no error and no file —
    the ghost that blocks later scheduled backups. Its heartbeat stopped
    when the process died, so the reaper can retire it safely; a backup
    genuinely running in a sibling worker heartbeats every few seconds and
    is never inside the stall window.
    """
    try:
        from .backup import reap_stalled_system_backups as reap

        reaped, requeued = reap()
        if reaped or requeued:
            logger.warning(
                "Worker startup retired %s stalled system backup(s) and restarted %s.",
                reaped, requeued,
            )
    except Exception:
        logger.warning("Could not reap stalled system backups on worker startup", exc_info=True)


worker_started.connect(reap_backups_on_worker_start, dispatch_uid="dlux.jobs.reap_backups_on_worker_start")
