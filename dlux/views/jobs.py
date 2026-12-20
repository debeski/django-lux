"""Status and download of a background job, for the user who started it."""

from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.http import Http404, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from ..background_jobs import content_type, payload, user_may_use
from ..files.serving import serve_stored


def _own_job_or_404(request, token):
    DluxJob = apps.get_model('dlux', 'DluxJob')
    job = DluxJob.objects.filter(token=token, user=request.user).first()
    if job is None or not user_may_use(job, request.user):
        raise Http404
    return job


@login_required
@require_GET
@never_cache
def dlux_job_status_view(request, token):
    return JsonResponse(payload(_own_job_or_404(request, token)))


@login_required
@require_GET
@never_cache
def dlux_job_download_view(request, token):
    job = _own_job_or_404(request, token)
    if job.status != type(job).STATUS_COMPLETED:
        raise Http404
    if not job.file_path or not default_storage.exists(job.file_path):
        raise Http404
    return serve_stored(request, job.file_path, as_attachment=True, filename=job.file_name or job.token,
                        content_type=content_type(job))
