"""A browser session that began only to let an app in.

Somebody links a phone: its browser signs in, answers the question on the approval page and is
done. Such a session ends no other session of the person and is over after the answer. If it
opens any other page first, it is an ordinary session from then on, and "one session for each
person" applies at that moment.

Imports nothing of DjangoLux: the middleware reads it for every page.
"""

from django.contrib.auth import logout
from django.urls import Resolver404, resolve

SESSION_KEY = 'dlux_sign_in_for_app'
# The approval page, the sign-in before it, and what these pages load by themselves.
_ITS_ROUTES = frozenset({
    'client_authorize', 'login', 'logout', 'verify_otp_login', 'confirm_identity', 'send_identity_code',
    'dlux_page_styles', 'dlux_strings', 'font_stylesheet', 'session_keepalive', 'dlux_media_access',
})
# A browser says so itself, and no script can: the answer goes into a page that is open already.
_PIECES = frozenset({'script', 'style', 'image', 'font', 'manifest'})


def begin(request):
    """Before the way to the sign-in page. Signing in keeps what is in the session."""
    request.session[SESSION_KEY] = True


def is_one(request):
    session = getattr(request, 'session', None)
    return session is not None and bool(session.get(SESSION_KEY))


def becomes_ordinary(request):
    """Has this session just opened a page that has nothing to do with the approval?"""
    if not is_one(request) or not request.user.is_authenticated:
        return False
    if request.headers.get('Sec-Fetch-Dest') in _PIECES:
        return False
    try:
        if resolve(request.path_info).url_name in _ITS_ROUTES:
            return False
    except Resolver404:
        return False
    del request.session[SESSION_KEY]
    return True


def end(request):
    """The answer was given. An ordinary session goes on."""
    if is_one(request):
        logout(request)
