import tempfile
from datetime import timedelta
from urllib.parse import urlencode

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from ..files.serving import serve_stored
from ..reports import (
    build_model_entries_xlsx,
    build_report_chart_data,
    build_reports_overview,
    dispatch_report_backup,
    normalize_backup_window,
    normalize_report_window,
    write_backup_zip,
)
from ..translations import get_strings
from ..utils import log_user_action, user_can_download_backup, user_can_view_reports
from ..utils.download_names import download_name


def _report_request_filters(data):
    getlist = getattr(data, "getlist", None)
    models = getlist("models") if getlist else data.get("models")
    operations = getlist("operations") if getlist else data.get("operations")
    filters = {
        "q": data.get("q"),
        "custom_start": data.get("custom_start"),
        "custom_end": data.get("custom_end"),
        "builder": data.get("builder"),
    }
    if models is not None and (models or data.get("builder") == "1"):
        filters["models"] = models
    elif data.get("model") is not None:
        filters["model"] = data.get("model")
    if operations is not None and (operations or data.get("builder") == "1"):
        filters["operations"] = operations
    elif data.get("action") is not None:
        filters["action"] = data.get("action")
    return filters


def _criteria_query(criteria):
    return urlencode({
        "window": criteria["window"],
        "q": criteria.get("q", ""),
        "custom_start": criteria.get("custom_start", ""),
        "custom_end": criteria.get("custom_end", ""),
        "builder": "1",
        "models": criteria.get("models", []),
        "operations": criteria.get("operations", []),
    }, doseq=True)


@login_required
def reports_overview_view(request):
    if not user_can_view_reports(request.user):
        raise PermissionDenied
    window = normalize_report_window(request.GET.get("window"))
    overview = build_reports_overview(
        request.user,
        window=window,
        filters=_report_request_filters(request.GET),
    )
    can_download_backup = user_can_download_backup(request.user)
    active_backup = latest_completed_backup = None
    if can_download_backup:
        active_backup, latest_completed_backup = _report_backup_page_state(request.user)
    strings = get_strings()
    context = {
        "DLUX_STRINGS": strings,
        "overview": overview,
        "window": window,
        "can_download_backup": can_download_backup,
        "active_report_backup": active_backup,
        "latest_completed_report_backup": latest_completed_backup,
    }
    context["ribbon"] = _reports_ribbon(request, strings, context)
    return render(request, "dlux/reports/overview.html", context)


def _reports_action_specs(request=None):
    """The page's own buttons, shared with the Settings ribbon builder.

    A function host has no instance for the builder to ask, so the specs live
    here and the function points at them — one list, so what an administrator
    renames or removes is the button the page actually draws.
    """
    strings = get_strings()
    specs = [
        {
            "label": strings.get("reports_print_report", "Print report"),
            "icon": "bi bi-printer",
            "css_class": "btn btn-outline-primary rounded-pill",
            "type": "submit",
            "attrs": {
                "form": "general-report-form",
                "formmethod": "get",
                "formaction": reverse("reports_print"),
                "formtarget": "_blank",
                "title": strings.get("reports_print_hint", ""),
            },
        },
        {
            "label": strings.get("reports_export_entries_xlsx", "Export entries"),
            "icon": "bi bi-filetype-xlsx",
            "css_class": "btn btn-outline-primary rounded-pill",
            "type": "submit",
            "attrs": {
                "form": "general-report-form",
                "formmethod": "get",
                "formaction": reverse("reports_overview_xlsx"),
                "title": strings.get("reports_export_entries_hint", ""),
                # overview.js starts it on the task worker and downloads the file when ready.
                "data-dlux-job-start-url": reverse("reports_overview_xlsx_start"),
                "data-dlux-job-busy-label": strings.get("reports_export_building", "Preparing the export..."),
                "data-dlux-job-failed-label": strings.get("reports_export_failed", "The export failed."),
            },
        },
    ]
    return specs


def _reports_catalog_actions(request=None):
    """What the Settings ribbon builder lists for this page.

    The page's two real specs, plus a stand-in for the backup control. That one is
    rendered markup — a start button with its own progress bar and download link —
    so it cannot be described as a label and an icon, and the builder offers it for
    removal only. It is deliberately not in `_reports_action_specs`: that list is
    what the page renders, and a stand-in in it would be drawn instead of the
    markup it stands for.
    """
    specs = list(_reports_action_specs(request))
    user = getattr(request, "user", None) if request is not None else None
    if user is None or user_can_download_backup(user):
        strings = get_strings()
        specs.append({
            "label": strings.get("reports_backup_create", "Create backup"),
            "icon": "bi bi-file-earmark-zip",
            "kind": "html",
            "attrs": {"data-start-url": reverse("reports_backup_start")},
        })
    return specs


def _reports_ribbon(request, strings, context):
    """The page header, as a Ribbon.

    No filterset: this page's controls belong to the report builder's own form,
    which the export buttons submit through `form=`/`formaction=`. The Ribbon
    carries the title, the description and those actions.
    """
    from django.template.loader import render_to_string

    from ..ribbon import build_action, build_ribbon

    actions = list(_reports_action_specs(request))
    if context["can_download_backup"]:
        # A composite control (button, progress, status, download link), so it
        # comes through as rendered markup rather than a label and an icon. The
        # attrs are identity only — `_actions.html` renders `html` and nothing
        # else — so the builder can list it and an administrator can remove it,
        # which renaming and re-iconing cannot meaningfully do to markup.
        actions.append({
            "html": render_to_string(
                "dlux/reports/_backup_action.html", context, request=request,
            ),
            "attrs": {"data-start-url": reverse("reports_backup_start")},
        })
    return build_ribbon(
        None,
        request=request,
        title=strings.get("reports_title", "Reports"),
        subtitle=strings.get("reports_subtitle", ""),
        title_icon="bi bi-bar-chart-fill",
        actions=[a for a in (build_action(spec, request=request) for spec in actions) if a],
        custom_actions_key="route.reports_overview",
        custom_actions_host="reports_overview",
    )


reports_overview_view.dlux_ribbon_host = True
reports_overview_view.dlux_ribbon_actions = _reports_catalog_actions


@login_required
def reports_overview_xlsx_view(request):
    """Download the selected models' actual entries as a workbook.

    One sheet per selected model holding its own rows for the chosen period; the
    analytical figures are served by the printable report instead.
    """
    if not user_can_view_reports(request.user):
        raise PermissionDenied
    window = normalize_report_window(request.GET.get("window"))
    overview = build_reports_overview(
        request.user,
        window=window,
        filters=_report_request_filters(request.GET),
    )
    content = build_model_entries_xlsx(request.user, overview)
    log_user_action(
        request,
        "EXPORT",
        model_name="Dlux Reports Backup",
        details={
            "kind": "model_entries",
            "window": window,
            "models": overview["selected_model_count"],
        },
    )
    filename = download_name("entries", window, extension="xlsx")
    response = HttpResponse(
        content,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
@require_POST
def reports_overview_xlsx_start_view(request):
    """Start the entries workbook on the task worker.

    The workbook covers every row in the window, so with a live worker the
    browser polls the job and downloads its file; without one it is sent to the
    synchronous export URL instead.
    """
    if not user_can_view_reports(request.user):
        raise PermissionDenied
    from ..background_jobs import KIND_REPORTS_XLSX, request_context, start_job, start_payload

    window = normalize_report_window(request.POST.get("window"))
    filters = _report_request_filters(request.POST)
    job = start_job(KIND_REPORTS_XLSX, request.user, {
        "window": window, "filters": filters, **request_context(request),
    })
    if job is not None:
        return JsonResponse(start_payload(job))
    overview = build_reports_overview(request.user, window=window, filters=filters)
    return JsonResponse({
        "ok": True,
        "async": False,
        "download_url": f"{reverse('reports_overview_xlsx')}?{_criteria_query(overview['criteria'])}",
    })


@login_required
def reports_print_view(request):
    """Print-ready analytical report for the current builder selection."""
    if not user_can_view_reports(request.user):
        raise PermissionDenied
    window = normalize_report_window(request.GET.get("window"))
    overview = build_reports_overview(
        request.user,
        window=window,
        filters=_report_request_filters(request.GET),
    )
    strings = get_strings()
    return render(request, "dlux/reports/print.html", {
        "DLUX_STRINGS": strings,
        "overview": overview,
        "window": window,
        "chart_data": build_report_chart_data(overview, strings=strings),
        "builder_url": f"{reverse('reports_overview')}?{_criteria_query(overview['criteria'])}",
        "generated_at": timezone.localtime(),
    })


def _backup_filename(window, when=None):
    return download_name("report-backup", window, extension="zip", when=when)


def _report_backup_page_state(user):
    """Return the durable active/latest backup state shown on the reports page."""
    ReportBackup = apps.get_model("dlux", "ReportBackup")
    active_statuses = (ReportBackup.STATUS_PENDING, ReportBackup.STATUS_RUNNING)
    stale_cutoff = timezone.now() - timedelta(hours=24)
    stale_backups = list(ReportBackup.objects.filter(
        user=user,
        status__in=active_statuses,
        created_at__lt=stale_cutoff,
    ))
    if stale_backups:
        error = "Backup did not finish within 24 hours."
        now = timezone.now()
        ReportBackup.objects.filter(pk__in=[backup.pk for backup in stale_backups]).update(
            status=ReportBackup.STATUS_FAILED,
            completed_at=now,
            error=error,
        )
        from ..utils.backup_progress import finish_backup_progress
        for backup in stale_backups:
            backup.status = ReportBackup.STATUS_FAILED
            backup.completed_at = now
            backup.error = error
            finish_backup_progress(backup, success=False, error=error)
    active = ReportBackup.objects.filter(
        user=user,
        status__in=active_statuses,
    ).order_by("created_at").first()
    latest_completed = ReportBackup.objects.filter(
        user=user,
        status=ReportBackup.STATUS_COMPLETED,
    ).exclude(file_path="").order_by("-completed_at", "-created_at").first()
    return active, latest_completed


@login_required
def reports_backup_zip_view(request):
    """Synchronous, window-aware backup download (fallback when no task worker is alive).

    Streams the zip from a temp file instead of building it in RAM; large 'all'
    backups may still exceed reverse-proxy timeouts, which is why the UI prefers
    the background flow below.
    """
    if not user_can_download_backup(request.user):
        raise PermissionDenied
    window = normalize_backup_window(request.GET.get("window"))
    overview = build_reports_overview(
        request.user,
        window=window,
        filters=_report_request_filters(request.GET),
    )
    tmp = tempfile.TemporaryFile()
    try:
        manifest = write_backup_zip(
            request.user,
            tmp,
            window=window,
            criteria=overview["criteria"],
        )
    except Exception:
        tmp.close()
        raise
    log_user_action(
        request,
        "EXPORT",
        model_name="Dlux Reports Backup",
        details={
            "window": window,
            "criteria": overview["criteria"],
            "models": len(manifest["models"]),
            "files": len(manifest["files"]),
        },
    )
    tmp.seek(0)
    return FileResponse(
        tmp,
        as_attachment=True,
        filename=_backup_filename(window),
        content_type="application/zip",
    )


@login_required
@require_POST
def reports_backup_start_view(request):
    """Start a backup build. Queues it on the task worker when one is alive;
    otherwise tells the client to use the synchronous download URL."""
    if not user_can_download_backup(request.user):
        raise PermissionDenied
    window = normalize_backup_window(request.POST.get("window"))
    overview = build_reports_overview(
        request.user,
        window=window,
        filters=_report_request_filters(request.POST),
    )
    criteria = overview["criteria"]
    ReportBackup = apps.get_model("dlux", "ReportBackup")
    with transaction.atomic():
        get_user_model()._default_manager.select_for_update().get(pk=request.user.pk)
        active, _latest = _report_backup_page_state(request.user)
        if active is not None:
            return JsonResponse({
                "ok": True,
                "async": True,
                "reused": True,
                "token": active.token,
                "status_url": reverse("reports_backup_status", args=[active.token]),
            })
        backup = ReportBackup.objects.create(
            user=request.user,
            window=window,
            criteria=criteria,
        )
    if dispatch_report_backup(backup):
        return JsonResponse({
            "ok": True,
            "async": True,
            "token": backup.token,
            "status_url": reverse("reports_backup_status", args=[backup.token]),
        })
    backup.delete()
    return JsonResponse({
        "ok": True,
        "async": False,
        "download_url": f"{reverse('reports_backup_zip')}?{_criteria_query(criteria)}",
    })


def _get_own_backup_or_404(request, token):
    if not user_can_download_backup(request.user):
        raise PermissionDenied
    ReportBackup = apps.get_model("dlux", "ReportBackup")
    backup = ReportBackup.objects.filter(token=token, user=request.user).first()
    if backup is None:
        raise Http404
    return backup


@login_required
@never_cache
def reports_backup_status_view(request, token):
    backup = _get_own_backup_or_404(request, token)
    ReportBackup = type(backup)
    payload = {
        "status": backup.status,
        "window": backup.window,
        "criteria": backup.criteria,
        "file_size": backup.file_size,
        "model_count": backup.model_count,
        "file_count": backup.file_count,
        "missing_file_count": backup.missing_file_count,
        "progress_percent": backup.progress_percent,
        "progress_message": backup.progress_message,
        "error": backup.error[:200] if backup.status == ReportBackup.STATUS_FAILED else "",
    }
    if backup.status == ReportBackup.STATUS_COMPLETED:
        payload["download_url"] = reverse("reports_backup_download", args=[backup.token])
    return JsonResponse(payload)


@login_required
def reports_backup_download_view(request, token):
    backup = _get_own_backup_or_404(request, token)
    ReportBackup = type(backup)
    if backup.status != ReportBackup.STATUS_COMPLETED or not backup.file_path:
        raise Http404
    if not default_storage.exists(backup.file_path):
        raise Http404
    return serve_stored(
        request,
        backup.file_path,
        as_attachment=True,
        filename=_backup_filename(backup.window, backup.completed_at),
        content_type="application/zip",
    )
