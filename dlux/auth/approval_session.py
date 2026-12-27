"""A browser session that began only to let an app in.

Somebody links a phone: its browser signs in, answers the question on the approval page and is
done. Such a session ends no other session of the person and is over after the answer. If it
opens any other page first, it is an ordinary session from then on, and "one session for each
person" applies at that moment.

Imports nothing of DjangoLux: the middleware reads it for every page.
"""

from django.contrib.auth import logout
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.base import UpdateError
from django.urls import Resolver404, resolve

SESSION_KEY = 'dlux_sign_in_for_app'
# The approval page, the sign-in before it, and what these pages load by themselves.
_ITS_ROUTES = frozenset({
    'client_authorize', 'login', 'logout', 'verify_otp_login', 'confirm_identity', 'send_identity_code',
    'confirm_with_provider', 'social_callback', 'social_continue', 'social_status', 'social_finish',
    'dlux_page_styles', 'dlux_joined_styles', 'dlux_home_manifest', 'dlux_home_icon', 'dlux_strings', 'font_stylesheet', 'session_keepalive', 'weather_current',
})
# What a browser says it wants for a page that is open already, such as a logo from a route of the project.
_PIECES = frozenset({'script', 'style', 'image', 'font', 'manifest'})


def begin(request):
    """Before the way to the sign-in page. Signing in keeps what is in the session."""
    request.session[SESSION_KEY] = True


def is_one(request):
    session = getattr(request, 'session', None)
    return session is not None and bool(session.get(SESSION_KEY))


def _is_piece(headers):
    """Browsers say what they want a file for, but not to a site without https. There, only a page asks for HTML by name."""
    if 'Sec-Fetch-Dest' in headers:
        return headers['Sec-Fetch-Dest'] in _PIECES
    return 'text/html' not in headers.get('Accept', 'text/html')


def becomes_ordinary(request):
    """Has this session just opened a page that has nothing to do with the approval?"""
    if not is_one(request) or not request.user.is_authenticated:
        return False
    piece = request.method in ('GET', 'HEAD') and _is_piece(request.headers)
    try:
        name = resolve(request.path_info, getattr(request, 'urlconf', None)).url_name
    except Resolver404:
        # The middleware leads a bare root on to a page of the site. The rest are stray files.
        name = '' if request.path_info == '/' else 'dlux_media_access'
    # A piece that was sent on to the sign-in page is a visitor there too, or the two send it back and forth.
    if name in _ITS_ROUTES and not (piece and name == 'login'):
        return False
    if piece or name == 'dlux_media_access':
        # Anybody can send that header by hand: they get what a visitor gets.
        _as_visitor(request)
        return False
    del request.session[SESSION_KEY]
    try:
        # Now, not after the page: the answer may be given in another tab meanwhile.
        request.session.save()
    except UpdateError:
        # It was, and the session is over. The page says so when the session is saved again.
        return False
    return True


def _as_visitor(request):
    user = AnonymousUser()

    async def auser():
        return user

    request.user = request._cached_user = user
    request.auser = auser


def end(request):
    """The answer was given. An ordinary session goes on, also one that became it during this request."""
    if not is_one(request):
        return
    stored = type(request.session)(request.session.session_key)
    if stored.get(SESSION_KEY) or not stored.session_key:
        logout(request)
    else:
        del request.session[SESSION_KEY]
