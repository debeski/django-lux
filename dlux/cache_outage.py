"""The 503 a request gets when it failed because the cache did not answer.

Kept apart from ``dlux.resilient_cache``, which the sidebar and search import,
because the page reads the translations.
"""

import logging
import sys

from django.core.signals import got_request_exception
from django.http import HttpResponse, JsonResponse
from django.utils.html import escape

from .resilient_cache import RETRY_AFTER_SECONDS, is_cache_outage

logger = logging.getLogger("dlux.cache")


def _mark_outage(sender, request=None, **kwargs):
    if request is not None and is_cache_outage(sys.exc_info()[1]):
        try:
            request._dlux_cache_outage = True
        except Exception:
            pass


got_request_exception.connect(_mark_outage, dispatch_uid="dlux.cache_outage.mark_outage")


def _log_outage(request, exception):
    logger.warning("%s %s failed because the cache did not answer: %s", request.method, request.path, exception)


class CacheOutageLogFilter(logging.Filter):
    """Keep a cache outage out of ``django.request``'s "Internal Server Error".

    An outage raised inside an inner middleware (the session save) reaches
    Django's handler, which logs it at ERROR with its traceback before
    ``CacheOutageMiddleware`` turns the 500 into a 503. This drops that record
    and logs the one-line warning a view's outage gets instead. Only requests
    that pass through the middleware are affected; without it the 500 stands
    and keeps its record. Django's one-line record of the final 503 stays.
    """

    def filter(self, record):
        exc = record.exc_info[1] if record.exc_info else None
        request = getattr(record, "request", None)
        if exc is None or request is None or not is_cache_outage(exc):
            return True
        if not (getattr(request, "_dlux_cache_outage", False) and getattr(request, "_dlux_cache_outage_guarded", False)):
            return True
        _log_outage(request, exc)
        return False


_LOG_FILTER = CacheOutageLogFilter()


def outage_response(
    request,
    *,
    title_key="cache_unavailable_title",
    title="Temporarily unavailable",
    message_key="cache_unavailable_message",
    message=(
        "The service that keeps sign-ins and sessions is not responding. Try again "
        "in a minute; if it keeps happening, tell your administrator."
    ),
    retry_after=RETRY_AFTER_SECONDS,
    strings=None,
):
    """A 503 saying a service the page needs does not answer.

    Built without templates, the database or the session: those may be what is
    down. JSON for ``XMLHttpRequest`` and ``Accept: application/json``.
    ``strings`` skips the language lookup, which reads System Settings and the
    signed-in user's profile, for a page served while the database is away.
    """
    offline = strings is not None
    if not offline:
        try:
            from .translations import get_strings

            strings = get_strings()
        except Exception:
            try:
                from .translations.strings.en import STRINGS as strings
            except Exception:
                strings = {}
    title = strings.get(title_key) or title
    message = strings.get(message_key) or message
    retry_after = str(int(retry_after))
    wants_json = (
        request.headers.get("x-requested-with") == "XMLHttpRequest"
        or "application/json" in request.headers.get("accept", "")
    )
    if wants_json:
        response = JsonResponse({"success": False, "error": message}, status=503)
    else:
        lang = "en"
        try:
            if offline:
                from django.conf import settings

                lang = str(getattr(settings, "LANGUAGE_CODE", "en") or "en").split("-")[0]
            else:
                from .translations import get_current_language_code

                lang = (get_current_language_code(request) or "en").split("-")[0]
        except Exception:
            pass
        direction = "rtl" if lang.startswith(("ar", "fa", "he", "ur")) else "ltr"
        response = HttpResponse(
            f'<!doctype html><html lang="{escape(lang)}" dir="{direction}"><head>'
            f'<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{escape(title)}</title></head><body><main><h1>{escape(title)}</h1>"
            f"<p>{escape(message)}</p></main></body></html>",
            status=503,
            content_type="text/html; charset=utf-8",
        )
    response["Retry-After"] = retry_after
    response["Cache-Control"] = "no-store"
    # Middleware inside this one never sees the replacement response.
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Frame-Options"] = "DENY"
    return response


class CacheOutageMiddleware:
    """Answer 503 instead of 500 when a request failed because the cache is down.

    It sits just outside the session middleware. A view's error reaches ``process_exception``;
    an error in an inner middleware, such as the session middleware saving the
    session, is already a 500 response by the time it gets here, so the request
    is marked by a ``got_request_exception`` receiver and the 500 is replaced.
    Django's ERROR record for that 500 is dropped by ``CacheOutageLogFilter``,
    which the middleware adds to ``django.request``.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        logging.getLogger("django.request").addFilter(_LOG_FILTER)

    def __call__(self, request):
        request._dlux_cache_outage_guarded = True
        response = self.get_response(request)
        if getattr(request, "_dlux_cache_outage", False) and getattr(response, "status_code", 0) == 500:
            return outage_response(request)
        return response

    def process_exception(self, request, exception):
        if not is_cache_outage(exception):
            return None
        _log_outage(request, exception)
        return outage_response(request)
