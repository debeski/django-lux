"""A request that an app sends with its token (``docs/client-apps.md``).

``DluxMiddleware`` hands every such request to ``open_request()``. It has no session, reaches
only views marked with ``client_api``, and runs as the person limited to the abilities the app
was given (``limited_user()``).
"""

import logging
from dataclasses import dataclass
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.sessions.backends.base import SessionBase
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import resolve_url
from django.urls import NoReverseMatch, Resolver404, resolve, reverse

from ..client_api import NOT_GIVEN, known, mark_of, refused_because
from . import linked_devices
from .linked_devices import APP_OFF, SIGN_IN_AGAIN, SIGNED_OUT, TOKEN_PREFIX

logger = logging.getLogger('dlux')


class NoSession(SessionBase):
    """What ``request.session`` is for an app: empty, never stored, never a cookie."""

    modified = property(lambda self: False, lambda self, value: None)

    def is_empty(self):
        return True

    def load(self):
        return {}

    def exists(self, session_key):
        return False

    def create(self):
        pass

    def save(self, must_create=False):
        pass

    def delete(self, session_key=None):
        pass

    @classmethod
    def clear_expired(cls):
        pass


@dataclass(frozen=True)
class ClientSignIn:
    """``request.dlux_client``."""

    app: object
    device: object


def _refuse_change(*args, **kwargs):
    raise PermissionDenied('An app cannot change the account it is signed in to.')


def limited_user(user, app):
    """``user`` with no more than ``app`` was given, whatever the person may do.

    Not a superuser, and every permission question also asks the app's abilities. The
    object describes less than the person has, so saving it is refused: it would
    write that to the account.
    """
    allowed = frozenset(perm for ability in known(app.abilities) for perm in ability.permissions)
    return _limit(user, allowed, type(user)._base_manager.get(pk=user.pk))


def _unlimited_yet(model):
    """The first half of a limited user that is copied or comes out of a cache."""
    user = model.__new__(model)

    def restore(state):
        fields, allowed, person = state
        vars(user).clear()
        vars(user).update(fields)
        _limit(user, allowed, person)

    user.__setstate__ = restore
    return user


def _limit(user, allowed, person):
    before = set(vars(user))

    def has_perm(perm, obj=None):
        return perm in allowed and person.has_perm(perm, obj)

    async def ahas_perm(perm, obj=None):
        return perm in allowed and await person.ahas_perm(perm, obj)

    def has_perms(perms, obj=None):
        return all(has_perm(perm, obj) for perm in perms)

    async def ahas_perms(perms, obj=None):
        for perm in perms:
            if not await ahas_perm(perm, obj):
                return False
        return True

    def has_module_perms(app_label):
        return any(perm.split('.', 1)[0] == app_label for perm in allowed) and person.has_module_perms(app_label)

    def refresh_from_db(*args, **kwargs):
        type(user).refresh_from_db(user, *args, **kwargs)
        user.is_superuser = False

    async def ahas_module_perms(app_label):
        return (any(perm.split('.', 1)[0] == app_label for perm in allowed)
                and await person.ahas_module_perms(app_label))

    def only_allowed(name):
        return lambda obj=None: set(getattr(person, name)(obj)) & allowed

    def only_allowed_async(name):
        async def answer(obj=None):
            return set(await getattr(person, name)(obj)) & allowed
        return answer

    user.is_superuser = False
    # arefresh_from_db() calls this one too.
    user.refresh_from_db = refresh_from_db
    user.has_perm, user.has_perms, user.has_module_perms = has_perm, has_perms, has_module_perms
    user.ahas_perm, user.ahas_perms, user.ahas_module_perms = ahas_perm, ahas_perms, ahas_module_perms
    for name in ('get_all_permissions', 'get_user_permissions', 'get_group_permissions'):
        setattr(user, name, only_allowed(name))
        if hasattr(person, f'a{name}'):
            setattr(user, f'a{name}', only_allowed_async(f'a{name}'))
    for name in ('save', 'asave', 'save_base', 'delete', 'adelete'):
        setattr(user, name, _refuse_change)
    # The right password can store a newer hash of itself, which this object may not.
    user.check_password, user.acheck_password = person.check_password, person.acheck_password

    def reduce(protocol):
        # The functions above cannot be pickled, and a view may cache a record this account saved.
        fields = {name: value for name, value in user.__getstate__().items() if name not in ours}
        return _unlimited_yet, (type(user),), (fields, allowed, person)

    user.__reduce_ex__ = reduce
    ours = set(vars(user)) - before
    return user


def _text(key):
    from ..translations import get_strings

    return get_strings().get(key, '')


def refusal(code, status, message_key, *, headers=None, **more):
    response = JsonResponse({'error': code, 'error_description': _text(message_key), **more}, status=status)
    response['Cache-Control'] = 'no-store'
    for name, value in (headers or {}).items():
        response[name] = value
    return response


def site_address(request):
    """This site as an app names it: scheme, name and port, and nothing after them."""
    return request.build_absolute_uri('/')[:-1]


def metadata(request):
    """What an app needs to know of a site when it has only the address (RFC 8414).

    ``DluxMiddleware`` answers with it at the root, wherever ``dlux.urls`` is mounted.
    """
    from ..utils import get_system_config

    if request.method not in ('GET', 'HEAD'):
        return refusal('request_failed', 405, 'client_error_failed', headers={'Allow': 'GET, HEAD'})
    if not get_system_config().get('is_configured', False):
        return refusal('temporarily_unavailable', 503, 'client_error_setup')

    def address(name):
        return request.build_absolute_uri(reverse(name))

    response = JsonResponse({
        'issuer': site_address(request),
        'authorization_endpoint': address('client_authorize'),
        'token_endpoint': address('client_token'),
        'revocation_endpoint': address('client_revoke'),
        'response_types_supported': ['code'],
        'grant_types_supported': ['authorization_code'],
        'code_challenge_methods_supported': ['S256'],
        'token_endpoint_auth_methods_supported': ['none'],
        'revocation_endpoint_auth_methods_supported': ['none'],
        'authorization_response_iss_parameter_supported': True,
        # The other addresses in the manual are relative to this one.
        'dlux_root': address('client_account')[:-len('sys/api/account/')],
    })
    response['Cache-Control'] = 'no-store'
    return response


def _bearer(request):
    kind, _, value = request.META.get('HTTP_AUTHORIZATION', '').partition(' ')
    value = value.strip()
    return value if kind.lower() == 'bearer' and value.startswith(TOKEN_PREFIX) else ''


def _is_endpoint(request):
    if request.method != 'POST':
        return False
    try:
        return request.path in (reverse('client_token'), reverse('client_revoke'), reverse('client_link'))
    except NoReverseMatch:
        return False


def concerns(request):
    """Is this an app talking, rather than a browser?"""
    return bool(_bearer(request)) or _is_endpoint(request)


def _detach_session(request, user):
    from django.contrib.auth.models import AnonymousUser

    user = user or AnonymousUser()

    async def auser():
        return user

    request.session = NoSession()
    request.user = request._cached_user = user
    request.auser = auser


def _unauthorized(code, message_key):
    return refusal(code, 401, message_key, headers={'WWW-Authenticate': 'Bearer error="invalid_token"'})


def _not_signed_in():
    return _unauthorized(SIGN_IN_AGAIN, 'client_error_token')


def without_sign_in(request, response):
    """The answer of a view for apps that was called without a token, by nobody signed in.

    A browser that opens the address goes to the sign-in page. An app that lost its token, or a
    page's script, would follow the way there and take the page for an answer.
    """
    if getattr(response, 'dlux_not_signed_in', False) and 'text/html' not in request.headers.get('Accept', ''):
        return _not_signed_in()
    return response


def _token_refused(request, problem):
    """Three answers an app must tell apart: erase the copy, lock it, or just wait."""
    if problem == APP_OFF:
        return refusal(APP_OFF, 403, 'client_error_app_off')
    if problem == SIGNED_OUT:
        return _unauthorized(SIGNED_OUT, 'client_error_signed_out')
    from ..utils.ratelimit import count_public_form_post

    result = count_public_form_post(request, 'client_token_wrong', per_address=60, total=None, window=300)
    if not result.allowed:
        return refusal('slow_down', 429, 'client_error_slow_down', headers={'Retry-After': str(result.retry_after)})
    return _not_signed_in()


def open_request(request):
    """Turn a request that ``concerns()`` an app into one, or return the refusal."""
    from ..utils import get_system_config

    if settings.SESSION_COOKIE_NAME in request.COOKIES:
        # Two answers to "who is this": a browser's session must keep its CSRF check.
        return refusal('invalid_request', 400, 'client_error_cookie')
    raw = _bearer(request)
    _detach_session(request, None)
    if not get_system_config().get('is_configured', False):
        return refusal('temporarily_unavailable', 503, 'client_error_setup')
    if _is_endpoint(request):
        return None
    try:
        mark = mark_of(resolve(request.path_info, getattr(request, 'urlconf', None)).func)
    except Resolver404:
        mark = None
    device, problem = linked_devices.look_up(raw)
    if problem:
        return _token_refused(request, problem)
    _detach_session(request, limited_user(device.user, device.app))
    if mark is None:
        return refusal('forbidden', 403, 'client_error_route')
    preferences = getattr(getattr(request.user, 'profile', None), 'preferences', None)
    if isinstance(preferences, dict) and preferences.get('force_password_change'):
        return refusal('password_change_required', 403, 'client_error_password')
    linked_devices.was_used(device)
    request.dlux_client = ClientSignIn(device.app, device)
    # A browser never sends this header by itself, so there is no request to forge.
    request._dont_enforce_csrf_checks = True
    return _refused_by(request, mark)


def _refused_by(request, mark):
    request._dlux_asked = mark
    reason, ability = refused_because(request, mark)
    if reason == NOT_GIVEN:
        return refusal(NOT_GIVEN, 403, 'client_error_not_given', ability=ability)
    return refusal('forbidden', 403, 'client_error_forbidden') if reason else None


def refusal_of_view(request, view):
    """The same question again if ``view``, which is about to run, is not the one ``open_request()`` saw.

    A project's middleware, or the person's language, can lead an address to another view.
    """
    mark = mark_of(view)
    if mark is None:
        return refusal('forbidden', 403, 'client_error_route')
    return None if mark is request._dlux_asked else _refused_by(request, mark)


def _is_a_page(response):
    """A page for a browser. A stored HTML file is an answer: it is sent as a file. So is "done", without a word."""
    if not response.streaming and not response.content:
        return False
    return (response.get('Content-Type', '').startswith('text/html')
            and not response.has_header('Content-Disposition') and not response.has_header('X-Accel-Redirect'))


def finish_response(request, response):
    """An app gets JSON or a file, never a page or the way to one."""
    if not hasattr(request, 'dlux_client'):
        return response
    status = response.status_code
    if 300 <= status < 400 and response.has_header('Location'):
        target = urlsplit(response['Location']).path
        if target in (urlsplit(resolve_url(settings.LOGIN_URL)).path, reverse('login')):
            return refusal('forbidden', 403, 'client_error_forbidden')
        return _not_an_app_answer(request)
    if status >= 400 and not response.get('Content-Type', '').startswith('application/json'):
        # 416 tells the app how long the file is.
        code, key = {
            403: ('forbidden', 'client_error_forbidden'),
            404: ('not_found', 'client_error_not_found'),
        }.get(status, ('request_failed', 'client_error_failed'))
        kept = ('Allow', 'Retry-After', 'Content-Range')
        return refusal(code, status, key, headers={name: response[name] for name in kept if response.has_header(name)})
    if status < 300 and _is_a_page(response):
        return _not_an_app_answer(request)
    return response


def _not_an_app_answer(request):
    """The view is marked for apps and answers like one for browsers. An app would take it for a success."""
    logger.error('%s is marked for apps (client_api), but answered with a page or a redirect.', request.path)
    return refusal('not_an_app_answer', 500, 'client_error_not_an_app_answer')
