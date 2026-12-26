"""Views for anonymous pages built on ``dlux/public_base.html``."""

from django.contrib.auth.decorators import login_not_required
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.http import require_http_methods

from .. import home_screen
from ..fonts import font_stylesheet_css, get_font_by_slug
from ..joined_styles import digest, is_signed, joined_css, split_tokens
from ..page_styles import page_stylesheet_css, page_stylesheet_version
from ..system.normalizers import normalize_allowed_fonts
from ..utils import get_system_config
from ..utils.localization import normalize_language_catalog


@login_not_required
@require_http_methods(["GET", "HEAD"])
def font_stylesheet(request, slug):
    """One font System Settings allows, as a same-origin stylesheet.

    ``public_base.html`` links it for the one font a public page uses. Anyone may fetch it: it names a font and its
    files, nothing else.
    """
    if slug not in normalize_allowed_fonts(get_system_config().get('allowed_fonts')):
        raise Http404
    font = get_font_by_slug(slug)
    css = font_stylesheet_css(font) if font else None
    if css is None:
        raise Http404
    response = HttpResponse(css, content_type='text/css; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=3600'
    return response


def _stylesheet(css, is_current):
    """``css``, kept by the browser for good at its current address and by nobody at an older one."""
    response = HttpResponse(css, content_type='text/css; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=31536000, immutable' if is_current else 'no-cache'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_not_required
@require_http_methods(["GET", "HEAD"])
def joined_stylesheet(request, tokens, signed, version):
    """Some of DjangoLux's stylesheets as one file (``dlux/joined_styles.py``), for anyone, as in ``/static/``."""
    files = split_tokens(tokens)
    if not is_signed(files, signed):
        raise Http404
    css = joined_css(files)
    return _stylesheet(css, version == digest(css))


@login_not_required
@require_http_methods(["GET", "HEAD"])
def page_stylesheet(request, version):
    """The registry stylesheet ``base.html`` links (``dlux/page_styles.py``).

    Anyone may fetch it: the sign-in page links it too, and it names fonts,
    their files and theme colours, nothing else. The version is a digest of the
    content, so the current URL is cached for good and a stale one is not.
    """
    css = page_stylesheet_css()
    return _stylesheet(css, version == page_stylesheet_version(css))


def _kept_for_good(response):
    response['Cache-Control'] = 'public, max-age=31536000, immutable'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_not_required
@require_http_methods(["GET", "HEAD"])
def home_manifest(request, version, language):
    """The web manifest (``dlux/home_screen.py``), for anyone, as the sign-in page links it too."""
    config = get_system_config()
    if version != home_screen.version(config) or language not in normalize_language_catalog(config.get('languages', {})):
        raise Http404
    return _kept_for_good(JsonResponse(
        home_screen.manifest(config, language), content_type='application/manifest+json',
        json_dumps_params={'ensure_ascii': False},
    ))


@login_not_required
@require_http_methods(["GET", "HEAD"])
def home_icon(request, version, name):
    """One of the icons for a home screen. An older address is not drawn again."""
    config = get_system_config()
    if version != home_screen.version(config) or name not in home_screen.ICONS or not home_screen.is_drawn(config):
        raise Http404
    return _kept_for_good(HttpResponse(home_screen.icon(name, config), content_type='image/png'))
