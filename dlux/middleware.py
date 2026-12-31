
import time
from contextlib import contextmanager
from contextvars import ContextVar
from types import SimpleNamespace
from django.conf import settings
from django.contrib.auth import logout
from django.core.exceptions import SuspiciousOperation
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import NoReverseMatch, Resolver404, get_script_prefix, resolve, reverse
from django.utils.module_loading import import_string

from .system.constants import APP_METADATA_URI, DEFAULT_HOME_URL, MEDIA_ACCESS_URI
from .system.request_kind import wants_json
from .fonts import clear_font_cache

_NOTHING = {}


class _Current:
    """The person and the request being answered, for code that is handed neither.

    Kept in a context, not in a thread: an async view runs in another thread and still finds them.
    """

    __slots__ = ('kept',)

    def __init__(self):
        object.__setattr__(self, 'kept', ContextVar('dlux_current', default=_NOTHING))

    def __getattr__(self, name):
        try:
            return self.kept.get()[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name, value):
        self.kept.set({**self.kept.get(), name: value})

    def __delattr__(self, name):
        if name not in self.kept.get():
            raise AttributeError(name)
        self.kept.set({key: value for key, value in self.kept.get().items() if key != name})


# Projects reach for it by this name.
_thread_locals = _Current()


def get_current_user():
    return _thread_locals.kept.get().get('user')


def get_current_request():
    return _thread_locals.kept.get().get('request')


_memos = ContextVar('dlux_memos', default=None)


def memo_holder():
    """The object that keeps what is worked out once: the request, or without one the
    holder of ``worked_out_once()``, or None."""
    return get_current_request() or _memos.get()


@contextmanager
def worked_out_once():
    """Keep the merged configuration and the string tables for a piece of work outside a request.

    Inside a request they are kept already. A settings row that is saved meanwhile clears
    the configuration, as in a request.
    """
    if memo_holder() is not None:
        yield
        return
    before = _memos.set(SimpleNamespace())
    try:
        yield
    finally:
        _memos.reset(before)


@contextmanager
def _answering(request):
    """While a piece of the answer is made, the person and the request are known as in the view."""
    before = _thread_locals.kept.set({'user': getattr(request, 'user', None), 'request': request})
    try:
        yield
    finally:
        _thread_locals.kept.reset(before)


def _stream_as(request, response):
    """A streamed answer is made piece by piece after the middleware is done, and its rows are read then.

    Closing it belongs to it: a visitor who leaves early ends the view's generator there.
    """
    if not getattr(response, 'streaming', False) or getattr(response, 'file_to_stream', None) is not None:
        return response
    content, close = response.streaming_content, response.close

    def close_as():
        with _answering(request):
            close()

    def pieces():
        rest = iter(content)
        while True:
            with _answering(request):
                try:
                    piece = next(rest)
                except StopIteration:
                    return
            yield piece

    async def pieces_later():
        rest = aiter(content)
        while True:
            with _answering(request):
                try:
                    piece = await anext(rest)
                except StopAsyncIteration:
                    return
            yield piece

    response.streaming_content = pieces_later() if response.is_async else pieces()
    response.close = close_as
    return response


def _read_scope(request):
    """Which rows the person may see, before the view runs: async code cannot ask the database for it."""
    from dlux.utils import is_scope_enabled

    user = getattr(request, 'user', None)
    if getattr(user, 'is_authenticated', False) and not user.is_superuser and is_scope_enabled():
        getattr(getattr(user, 'profile', None), 'scope', None)


class DluxMiddleware:
    """Knows who asks and for what, for the code that is handed neither, and holds the site's gates."""
    def __init__(self, get_response):
        from dlux.updater.own_migrations import wait_for_own_migrations

        self.get_response = get_response
        # Here, so web processes only, and before the server listens.
        wait_for_own_migrations()

    @staticmethod
    def _path_directory(path):
        if not path:
            return ''
        trimmed = path[:-1] if path.endswith('/') else path
        if '/' not in trimmed:
            return path
        return trimmed.rsplit('/', 1)[0] + '/'

    @classmethod
    def _is_strings_script(cls, request):
        """The strings script, the page stylesheet, the manifest and its icons: the same file for everyone."""
        for name, kwargs in (
            ('dlux_strings', {'lang': 'en', 'version': '0' * 16}),
            ('dlux_page_styles', {'version': '0' * 16}),
            ('dlux_home_icon', {'version': '0' * 16, 'name': '180'}),
        ):
            try:
                sample = reverse(name, kwargs=kwargs)
            except Exception:
                continue
            # Up to the folder the version is in, or is part of a file name of.
            folder = sample[:sample.index('0' * 16)]
            if request.path.startswith(folder[:folder.rindex('/') + 1]):
                return True
        return False

    def _setup_guard_allowed(self, request):
        allowed_exact_paths = set()
        allowed_prefixes = [
            getattr(settings, 'STATIC_URL', '/static/') or '/static/',
            getattr(settings, 'MEDIA_URL', '/media/') or '/media/',
        ]
        configured_prefixes = getattr(settings, 'DLUX_SETUP_GUARD_ALLOWED_PREFIXES', ()) or ()
        if isinstance(configured_prefixes, str):
            configured_prefixes = (configured_prefixes,)
        allowed_prefixes.extend(
            str(prefix).strip()
            for prefix in configured_prefixes
            if str(prefix).strip().startswith('/')
        )

        try:
            allowed_exact_paths.update({
                reverse('login'),
                reverse('logout'),
                reverse('session_ended'),
                reverse('dlux_update_runtime_health'),
                # The wizard previews its unsaved values before anything is configured.
                reverse('system_settings_preview_draft'),
                reverse('weather_locations'),
                reverse('file_name_example'),
                # Pickers upload instantly to the general endpoint (1.8.4+); the
                # wizard's own logo and font pickers use it before setup is done.
                # The view authorizes each upload against the field's declaration.
                reverse('managed_asset_picker_upload'),
            })
            allowed_prefixes.extend([
                reverse('system_setup'),
                self._path_directory(reverse('update_preferences')),
                self._path_directory(reverse('verify_otp_generic')),
            ])
        except Exception:
            allowed_exact_paths.update({
                '/accounts/login/',
                '/accounts/logout/',
                '/sys/api/dlux-update/runtime-health/',
                '/sys/assets/upload/',
            })
            allowed_prefixes.extend([
                '/sys/setup/',
                '/sys/api/preferences/',
                '/sys/2fa/',
            ])

        if request.path in allowed_exact_paths:
            return True
        return any(prefix and request.path.startswith(prefix) for prefix in allowed_prefixes)

    @staticmethod
    def _load_system_config():
        try:
            from dlux.utils import get_system_config
            config = get_system_config()
            if isinstance(config, dict):
                return config
        except Exception:
            pass

        fallback = getattr(settings, 'DLUX_CONFIG', {})
        return fallback if isinstance(fallback, dict) else {}

    def _should_redirect_to_setup(self, request):
        return self._setup_redirect_response(request) is not None

    def _setup_redirect_response(self, request):
        if self._setup_guard_allowed(request):
            return None

        config = self._load_system_config()
        if config.get('is_configured', False):
            return None

        user = getattr(request, 'user', None)
        if user and getattr(user, 'is_authenticated', False):
            if bool(getattr(user, 'is_superuser', False)):
                if wants_json(request):
                    # A page's background request: following it into the wizard would draw all of
                    # it, and save the session as it was over what the operator does meanwhile.
                    from .translations import get_strings

                    return JsonResponse({
                        'ok': False, 'error': 'setup_required',
                        'message': get_strings().get('setup_required', 'This works after setup is finished.'),
                    }, status=409)
                return redirect('system_setup')
            if hasattr(request, 'session'):
                logout(request)
            return redirect('login')

        return redirect('login')

    def _root_redirect(self, request, response):
        """
        Handle root URL hijacking.

        If the dev has no view at '/' (response is 404), redirect to
        the configured root destination during system setup. If the system
        is not yet configured, redirect to the setup wizard instead.

        When the public page is disabled, anonymous users are sent to the
        login page instead of the public destination.

        If the dev DOES have a view at '/' (response is not 404),
        this method returns None and the middleware stays out of the way.
        """
        if response.status_code != 404 or request.path != '/':
            return None

        config = self._load_system_config()

        if not config.get('is_configured', False):
            return redirect('system_setup')

        targets = self._resolve_root_targets(config)
        home_url = targets['home_url']

        # When public page access is off, anonymous users must log in first.
        user = getattr(request, 'user', None)
        is_authenticated = bool(user and getattr(user, 'is_authenticated', False))
        if not targets['public_enabled']:
            if not is_authenticated:
                return redirect('login')
            if home_url and home_url != '/':
                return redirect(home_url)
            return None

        target_url = home_url if is_authenticated else targets['anonymous_public_target']
        if target_url and target_url != '/':
            return redirect(target_url)

        return None

    @staticmethod
    def _resolve_root_targets(config):
        from .links import home_address, page_address
        from .utils import homepage_settings

        homepage = homepage_settings(config)
        public = homepage['public']
        home_url = home_address(homepage['default_url'])
        public_root_url = (page_address(public['url']) or reverse('login')) if public['url'] else home_url
        anonymous_public_target = public_root_url if public['separate_url'] else home_url
        return {
            'home_url': home_url,
            'public_enabled': public['enabled'],
            'anonymous_public_target': anonymous_public_target,
        }

    def _remember_session_device(self, request):
        from .auth.session_history import remember_request_presence

        remember_request_presence(request)

    def _signed_out_redirect(self, request):
        """If this anonymous request is carrying a session cookie whose session was
        force-revoked (single-session eviction or a remote sign-out), send the browser to
        the 'signed out' interstitial instead of silently bouncing it to the login form."""
        if request.method != 'GET':
            return None
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return None
        user = getattr(request, 'user', None)
        if user is not None and getattr(user, 'is_authenticated', False):
            return None
        cookie_name = getattr(settings, 'SESSION_COOKIE_NAME', 'sessionid')
        raw_session_key = request.COOKIES.get(cookie_name)
        if not raw_session_key:
            return None
        try:
            ended_path = reverse('session_ended')
        except Exception:
            ended_path = '/accounts/session-ended/'
        if request.path == ended_path:
            return None
        for prefix in (getattr(settings, 'STATIC_URL', None), getattr(settings, 'MEDIA_URL', None)):
            prefix = str(prefix or '').strip()
            # Ignore a bare "/" prefix (a common MEDIA_URL default) — it would match every path.
            if prefix and prefix != '/' and request.path.startswith(prefix):
                return None
        from .auth.session_history import clear_session_revoked_flag, get_session_revoked_reason
        reason = get_session_revoked_reason(raw_session_key)
        if not reason:
            return None
        # One-shot: clear it now (we still have the cookie here; by the time the browser
        # reaches the interstitial the stale session cookie has been dropped) so the
        # interstitial doesn't recur.
        clear_session_revoked_flag(raw_session_key)
        if self._lets_an_app_in(request):
            return None
        return redirect(f'{ended_path}?reason={reason}')

    @staticmethod
    def _lets_an_app_in(request):
        """The approval page signs a person in by itself, and only its address says which app asks."""
        try:
            return request.path == reverse('client_authorize')
        except NoReverseMatch:
            return False

    def _session_timeout_response(self, request):
        """Enforce idle + absolute session timeouts beyond Django's SESSION_COOKIE_AGE.

        Both windows are opt-in via settings (0 = disabled):
        - DLUX_SESSION_IDLE_TIMEOUT_SECONDS      (sliding inactivity window)
        - DLUX_SESSION_ABSOLUTE_TIMEOUT_SECONDS  (hard cap from first authed request)

        Timestamps are middleware-managed on the session, so no login-view changes
        are needed. On expiry we log out and route to the session-ended interstitial.
        """
        user = getattr(request, 'user', None)
        if not (user and getattr(user, 'is_authenticated', False)):
            return None
        session = getattr(request, 'session', None)
        if session is None:
            return None

        # Don't trip the timeout on asset requests that happen to carry the cookie.
        for prefix in (getattr(settings, 'STATIC_URL', None), getattr(settings, 'MEDIA_URL', None)):
            prefix = str(prefix or '').strip()
            if prefix and prefix != '/' and request.path.startswith(prefix):
                return None

        try:
            idle = int(getattr(settings, 'DLUX_SESSION_IDLE_TIMEOUT_SECONDS', 0) or 0)
            absolute = int(getattr(settings, 'DLUX_SESSION_ABSOLUTE_TIMEOUT_SECONDS', 0) or 0)
        except (TypeError, ValueError):
            return None

        # The admin-configurable inactivity timeout (auth_config) overrides the
        # static idle setting when enabled: the client shows a countdown warning,
        # and this server-side check is the authoritative backstop.
        try:
            from dlux.utils import get_system_config
            config = get_system_config()
            if config.get('inactivity_timeout_enabled'):
                idle = max(0, int(config.get('inactivity_timeout_minutes', 10) or 10)) * 60
        except Exception:
            pass

        if idle <= 0 and absolute <= 0:
            return None

        now = time.time()
        started = session.get('dlux_session_started_at')
        if not started:
            # First authenticated request under an active policy — anchor the clocks.
            session['dlux_session_started_at'] = now
            session['dlux_last_activity'] = now
            return None
        last = session.get('dlux_last_activity', now)

        reason = None
        try:
            if absolute > 0 and (now - float(started)) > absolute:
                reason = 'session_timeout'
            elif idle > 0 and (now - float(last)) > idle:
                reason = 'idle_timeout'
        except (TypeError, ValueError):
            reason = None

        if reason:
            logout(request)
            if self._lets_an_app_in(request):
                return None
            try:
                ended_path = reverse('session_ended')
            except Exception:
                ended_path = '/accounts/session-ended/'
            return redirect(f'{ended_path}?reason={reason}')

        # Refresh the idle clock, throttled to ~once per 30s to avoid a write per request.
        try:
            if now - float(last or 0) > 30:
                session['dlux_last_activity'] = now
        except (TypeError, ValueError):
            session['dlux_last_activity'] = now
        return None

    def _apply_session_cookie_policy(self, request):
        """Apply ``purge_session_on_exit``: when on, make the session cookie a
        browser-session cookie (no persistent Max-Age) so the next browser session
        requires authentication. Individual tabs share that cookie and cannot expire
        it independently. A session marker keeps this to a single write and lets us
        restore the persistent lifetime if the admin turns the policy back off.
        """
        user = getattr(request, 'user', None)
        if not (user and getattr(user, 'is_authenticated', False)):
            return
        session = getattr(request, 'session', None)
        if session is None:
            return
        try:
            from dlux.utils import get_system_config
            purge = bool(get_system_config().get('purge_session_on_exit', False))
        except Exception:
            return
        applied = session.get('dlux_expire_on_close')
        if purge and not applied:
            session.set_expiry(0)  # 0 → expire at browser close
            session['dlux_expire_on_close'] = True
        elif not purge and applied:
            session.set_expiry(None)  # restore global SESSION_COOKIE_AGE
            session.pop('dlux_expire_on_close', None)

    def _force_password_change_response(self, request):
        from .auth.forced_change import must_change_password

        user = getattr(request, 'user', None)
        if not (user and getattr(user, 'is_authenticated', False)):
            return None

        for prefix in (getattr(settings, 'STATIC_URL', None), getattr(settings, 'MEDIA_URL', None)):
            prefix = str(prefix or '').strip()
            if prefix and prefix != '/' and request.path.startswith(prefix):
                return None

        if not must_change_password(user):
            return None

        try:
            profile_path = reverse('user_profile')
            logout_path = reverse('logout')
            session_ended_path = reverse('session_ended')
        except Exception:
            profile_path = '/accounts/profile/'
            logout_path = '/accounts/logout/'
            session_ended_path = '/accounts/session-ended/'

        if request.path in {profile_path, logout_path, session_ended_path}:
            return None

        redirect_url = f'{profile_path}?force_password_change=1'
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            try:
                from dlux.translations import get_strings
                message = get_strings().get('force_password_change_required', 'You must change your password before continuing.')
            except Exception:
                message = 'You must change your password before continuing.'
            return JsonResponse({
                'success': False,
                'error': message,
                'redirect': redirect_url,
                'redirect_url': redirect_url,
            }, status=403)
        return redirect(redirect_url)

    def _activate_display_language(self, request):
        """Make Django's language machinery agree with the Dlux UI language.

        Django's ``LocaleMiddleware`` runs *before* ``AuthenticationMiddleware``,
        so it resolves ``request.LANGUAGE_CODE`` from the ``Accept-Language``
        header / default before the user's profile is known — an English browser
        on an Arabic account ends up with ``LANGUAGE_CODE='en'`` even though the
        Dlux UI is Arabic. ``DluxMiddleware`` runs *after* auth, so here we
        re-resolve with Dlux's own rules (session preview → profile preference →
        session → config default) and re-activate, overriding that early guess for
        the rest of the request. This keeps ``request.LANGUAGE_CODE``,
        ``translation.get_language()`` (activity-log labels, etc.), and
        ``FORMAT_MODULE_PATH`` (``dlux.formats`` date/number formats) all in sync
        with the language the user actually chose. No per-request deactivate — like
        Django's own LocaleMiddleware, every request re-activates.
        """
        try:
            from django.utils import translation
            from dlux.translations import get_current_language_code
            lang = get_current_language_code(request)
            if lang:
                translation.activate(lang)
                request.LANGUAGE_CODE = lang
        except Exception:
            pass

    @staticmethod
    def _login_url():
        """The login page's real path, wherever `dlux.urls` is mounted.

        A hardcoded '/accounts/login/' is only correct for a project that mounts
        dlux at the root. Under a prefix such as `/staff/`,
        logging out led to a URL that 404s. `reverse()` reads the
        URLconf, so the prefix comes along.
        """
        from django.urls import NoReverseMatch, reverse

        try:
            return reverse('login')
        except NoReverseMatch:
            return '/accounts/login/'

    def _sync_auth_redirects(self):
        """
        Dynamically update LOGIN_REDIRECT_URL and LOGOUT_REDIRECT_URL
        based on the live system config.

        - LOGIN_REDIRECT_URL  → always points to home_url
        - LOGOUT_REDIRECT_URL → anonymous public destination when
                                 public page access is on, login page when
                                 public page access is off
        """
        try:
            from dlux.utils import get_system_config
            config = get_system_config()
            if not config.get('is_configured', False):
                return

            targets = self._resolve_root_targets(config)
            settings.LOGIN_REDIRECT_URL = targets['home_url']

            # `LOGOUT_REDIRECT_URL` is rewritten here on every request, so a
            # project cannot express a preference through it — its value would be
            # ours by the second request. `DLUX_LOGOUT_REDIRECT_URL` is the
            # project's to set and dlux only ever reads it.
            override = getattr(settings, 'DLUX_LOGOUT_REDIRECT_URL', None)
            if override is not None:
                settings.LOGOUT_REDIRECT_URL = override
            elif targets['public_enabled']:
                settings.LOGOUT_REDIRECT_URL = targets['anonymous_public_target']
            else:
                settings.LOGOUT_REDIRECT_URL = self._login_url()
        except Exception:
            pass

    @staticmethod
    def _is_routed(uri):
        """Does the project's own URLconf answer this address?"""
        try:
            resolve(uri)
        except Resolver404:
            return False
        return True

    @classmethod
    def _route_media_access(cls, request):
        """The generated proxy asks ``MEDIA_ACCESS_URI`` (stack schema 4), but a
        project may mount ``dlux.urls`` under a prefix (``/staff/``). Route that
        request to the mounted view, through the same checks as a direct one.
        A URLconf that answers the URI itself (a root mount, a project's own
        route) is left alone."""
        if request.path_info != MEDIA_ACCESS_URI:
            return
        if cls._is_routed(MEDIA_ACCESS_URI):
            return
        try:
            mounted = reverse('dlux_media_access')
        except NoReverseMatch:
            return
        prefix = get_script_prefix()
        request.path = mounted
        request.path_info = '/' + mounted[len(prefix):] if mounted.startswith(prefix) else mounted

    @staticmethod
    def _leave_the_approval(request):
        """A session that began only to let an app in opens another page: "one session for each
        person", put off until now, applies."""
        from .auth import approval_session

        if approval_session.becomes_ordinary(request):
            from .auth.trust import enforce_single_active_session

            enforce_single_active_session(request, request.user)

    def _client_app_response(self, request, app_requests):
        """A request from an app (``dlux.auth.app_requests``): JSON answers, no session,
        and none of the redirects and cookies meant for a browser."""
        try:
            # First: a refusal is written in the person's language too.
            _thread_locals.request = request
            clear_font_cache()
            refused = app_requests.open_request(request)
            _thread_locals.user = request.user
            if refused is not None:
                return refused
            self._activate_display_language(request)
            _read_scope(request)
            return app_requests.finish_response(request, self.get_response(request))
        finally:
            for name in ('user', 'request'):
                if hasattr(_thread_locals, name):
                    delattr(_thread_locals, name)

    def __call__(self, request):
        return _stream_as(request, self._answer(request))

    def process_view(self, request, view_func, view_args, view_kwargs):
        if hasattr(request, 'dlux_client'):
            from .auth import app_requests

            return app_requests.refusal_of_view(request, view_func)

    def _answer(self, request):
        self._route_media_access(request)

        from .auth import app_requests

        # Public, so an app may also ask with a token that no longer works.
        if request.path_info == APP_METADATA_URI and not self._is_routed(APP_METADATA_URI):
            return app_requests.metadata(request)
        if app_requests.concerns(request):
            return self._client_app_response(request, app_requests)

        _thread_locals.user = getattr(request, 'user', None)
        _thread_locals.request = request
        clear_font_cache()

        from .utils.page_tables import take_from_address
        from .utils.ribbon_tools import expect_tools, fill_ribbons

        take_from_address(request)
        expect_tools(request)

        from .system import preview as settings_preview

        end_preview = settings_preview.begin(request)
        if end_preview is not None:
            _thread_locals.user = request.user
            try:
                return self._preview_response(request, settings_preview)
            finally:
                end_preview()
                clear_font_cache()
                for name in ('user', 'request'):
                    if hasattr(_thread_locals, name):
                        delattr(_thread_locals, name)

        try:
            if self._is_strings_script(request):
                # The same file for every visitor: no session, device, timeout
                # or setup handling, which would also mark it Vary: Cookie.
                return self.get_response(request)

            self._activate_display_language(request)
            self._sync_auth_redirects()
            self._remember_session_device(request)

            signed_out_redirect = self._signed_out_redirect(request)
            if signed_out_redirect is not None:
                return signed_out_redirect

            timeout_redirect = self._session_timeout_response(request)
            if timeout_redirect is not None:
                return timeout_redirect

            self._apply_session_cookie_policy(request)
            self._leave_the_approval(request)
            _thread_locals.user = getattr(request, 'user', None)

            setup_redirect = self._setup_redirect_response(request)
            if setup_redirect is not None:
                from .auth.session_history import attach_presence_cookie

                return attach_presence_cookie(setup_redirect, request)

            force_password_redirect = self._force_password_change_response(request)
            if force_password_redirect is not None:
                from .auth.session_history import attach_presence_cookie

                return attach_presence_cookie(force_password_redirect, request)

            _read_scope(request)
            try:
                response = self.get_response(request)
                if hasattr(request, 'dlux_download'):
                    response = import_string('dlux.utils.table_downloads.answer')(request, response)
                response = fill_ribbons(request, response)
            except SuspiciousOperation as exc:
                if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                    return JsonResponse({
                        'success': False,
                        'error': f'Bad request: {exc.__class__.__name__}',
                    }, status=400)
                raise

            from .auth.typed_password import attach_cookie

            response = app_requests.without_sign_in(request, response)
            attach_cookie(response, request)

            root_redirect = self._root_redirect(request, response)
            if root_redirect is not None:
                from .auth.session_history import attach_presence_cookie

                return attach_presence_cookie(root_redirect, request)

            from .auth.session_history import attach_presence_cookie

            self._remember_session_device(request)
            attach_presence_cookie(response, request)
            return response
        finally:
            if hasattr(_thread_locals, 'user'):
                del _thread_locals.user
            if hasattr(_thread_locals, 'request'):
                del _thread_locals.request

    def _preview_response(self, request, settings_preview):
        """Render a settings preview: the ordinary view, with nothing kept.

        The steps that write — auth-redirect sync (process-global settings),
        device tracking, presence cookies, the setup and password-change
        redirects — are skipped, and the view runs in a transaction that is
        always rolled back.
        """
        from django.db import transaction

        from .utils.ribbon_tools import fill_ribbons

        self._activate_display_language(request)
        with transaction.atomic():
            try:
                response = fill_ribbons(request, self.get_response(request))
            finally:
                transaction.set_rollback(True)
        root_redirect = self._root_redirect(request, response)
        if root_redirect is not None:
            response = root_redirect
        return settings_preview.finish(request, response)


# Backward-compatibility alias so we don't break existing projects
ActivityLogMiddleware = DluxMiddleware
