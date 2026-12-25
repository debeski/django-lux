"""What an app linked to the site may do, and the views it may call (``docs/client-apps.md``).

    # shop/app_abilities.py
    from dlux.client_api import Ability

    ABILITIES = [
        Ability('stock_read', permissions=['shop.view_product']),
        Ability('stock_count', permissions=['shop.add_count'], writes=True),
    ]

    # shop/views.py
    from dlux.client_api import client_api

    @client_api(needs='shop.stock_read')
    def products(request): ...

A superuser ticks abilities in Links; the project writes them once. Every view without a mark
refuses an app. This module imports nothing of DjangoLux, so any view can use it.
"""

import logging
import re
from dataclasses import dataclass, field, replace
from functools import lru_cache, wraps
from importlib import import_module
from inspect import iscoroutinefunction

from django.apps import apps
from django.core.exceptions import PermissionDenied
from django.utils.module_loading import module_has_submodule

logger = logging.getLogger('dlux')

SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})
# ``needs=client_api.SIGNED_IN``: every linked app and every account.
SIGNED_IN = 'signed in'
ANONYMOUS, NOT_GIVEN, FORBIDDEN = 'anonymous', 'not_given', 'forbidden'

_NAME = re.compile(r'^[a-z][a-z0-9_]*$')
_PERMISSION = re.compile(r'^\w+\.\w+$')


# ── Abilities ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Ability:
    """One thing an app may do for a person who may do it: a name, and the permissions it takes.

    ``permissions`` is always written, ``[]`` for something every account may do. ``writes``
    says that it changes data. Its text is ``ability_<app>_<name>`` in ``translations.py``.
    A name that was released never changes: linked apps have it stored.
    """

    name: str
    permissions: tuple = field(kw_only=True)
    writes: bool = field(default=False, kw_only=True)
    # Set when the file is read: the Django app in front, "shop.stock_read".
    full_name: str = field(default='', init=False)

    def __post_init__(self):
        if not _NAME.match(str(self.name)):
            raise ValueError(f"{self.name!r}: an ability's name has small letters, digits and underscores.")
        # Read once: a generator is empty the second time, and nothing to have would be for everybody.
        wanted = None if isinstance(self.permissions, str) else tuple(self.permissions)
        if wanted is None or not all(isinstance(perm, str) and _PERMISSION.match(perm) for perm in wanted):
            raise ValueError(f"Ability {self.name!r}: permissions is a list such as ['shop.view_product'], or [].")
        object.__setattr__(self, 'permissions', wanted)

    @property
    def text_key(self):
        return f"ability_{self.full_name.replace('.', '_')}"

    def allowed_to(self, user):
        return all(user.has_perm(perm) for perm in self.permissions)


@lru_cache(maxsize=1)
def _declared():
    """``({'shop.stock_read': Ability}, [problem, …])`` from every ``app_abilities.py``."""
    found, problems = {}, []
    for config in apps.get_app_configs():
        if not module_has_submodule(config.module, 'app_abilities'):
            continue
        where = f'{config.name}.app_abilities'
        try:
            for ability in import_module(where).ABILITIES:
                if not isinstance(ability, Ability):
                    raise TypeError(f'{ability!r} is not an Ability.')
                full_name = f'{config.label}.{ability.name}'
                if full_name in found:
                    raise ValueError(f'{ability.name!r} is there twice.')
                named = replace(ability)
                object.__setattr__(named, 'full_name', full_name)
                found[full_name] = named
        except Exception as exc:
            # What cannot be read is given to nobody. ``manage.py check`` stops on it.
            logger.exception('%s could not be read.', where)
            problems.append(f'{where}: {exc}')
    return found, problems


def abilities():
    return _declared()[0]


def known(names):
    """The abilities of these names, in the project's order; a name nobody declares any more is left out."""
    names = set(names or ())
    return [ability for name, ability in abilities().items() if name in names]


# ── The mark on a view ───────────────────────────────────────────────────────

class Mark:
    """One ``client_api``: an object of its own, so that ``mark_of`` can tell whose it is."""

    def __init__(self, needs, reads):
        self.needs, self.reads = needs, reads

    def wanted(self, method):
        """The abilities a request of this method takes, or ``None`` when no answer is possible."""
        if self.needs == SIGNED_IN:
            return []
        found = [abilities().get(name) for name in self.needs]
        if None in found:
            return None
        reading = self.reads or method in SAFE_METHODS
        chosen = [ability for ability in found if ability.writes != reading]
        # Looking at something that only a changing ability opens takes that ability.
        return chosen or (found if reading else None)


def _given(request):
    """The names the app was given, or ``None`` for a browser."""
    client = getattr(request, 'dlux_client', None)
    return None if client is None else set(client.app.abilities or ())


def refused_because(request, mark):
    """``('', '')`` if this request may call the view, otherwise the reason and the ability it is about."""
    if not request.user.is_authenticated:
        return ANONYMOUS, ''
    wanted, given = mark.wanted(request.method), _given(request)
    if wanted is None:
        return FORBIDDEN, ''
    for ability in wanted:
        if given is not None and ability.full_name not in given:
            return NOT_GIVEN, ability.full_name
    for ability in wanted:
        if not ability.allowed_to(request.user):
            return FORBIDDEN, ability.full_name
    return '', ''


def _answer_to(request, mark):
    """The way to the sign-in page, or ``None`` to go on. The same question for a browser and an app."""
    reason = refused_because(request, mark)[0]
    if reason == ANONYMOUS:
        # Not at the top: it needs the account model, and a models.py may import this module.
        from django.contrib.auth.views import redirect_to_login

        answer = redirect_to_login(request.get_full_path())
        # The middleware sends it only to something that shows pages (``app_requests.without_sign_in()``).
        answer.dlux_not_signed_in = True
        return answer
    if reason:
        raise PermissionDenied
    return None


async def _answer_later(request, mark):
    from asgiref.sync import sync_to_async

    def answer():
        refused = _answer_to(request, mark)
        if refused is None:
            # may() has no way to ask the database inside an async view.
            request.user.get_all_permissions()
        return refused

    return await sync_to_async(answer)()


def _request_in(args, kwargs):
    """The first argument, or the second of a method."""
    return next((arg for arg in args[:2] if hasattr(arg, 'META')), None) or kwargs['request']


def _mark_class(cls, mark):
    own = vars(cls).get('dispatch')

    def inner(self):
        # Without a dispatch() of its own the next one is looked up anew for each class: a subclass may
        # have put a permission check between.
        return own.__get__(self, type(self)) if own is not None else super(cls, self).dispatch

    async def dispatch_later(self, request, args, kwargs):
        answer = await _answer_later(request, mark)
        if answer is not None:
            return answer
        self._dlux_let_through = request
        return await inner(self)(request, *args, **kwargs)

    @wraps(cls.dispatch)
    def dispatch(self, request, *args, **kwargs):
        if getattr(self, '_dlux_let_through', None) is request:
            # Called by a marked subclass: its own mark was asked, and that is the one that counts.
            return inner(self)(request, *args, **kwargs)
        if getattr(type(self), 'view_is_async', False):
            return dispatch_later(self, request, args, kwargs)
        answer = _answer_to(request, mark)
        if answer is not None:
            return answer
        self._dlux_let_through = request
        return inner(self)(request, *args, **kwargs)

    cls.dispatch = dispatch
    cls._dlux_client_api = mark
    return cls


def client_api(view=None, *, needs=None, reads=False):
    """Open this view to linked apps, and say what it takes.

    ``needs`` names one ability or several: ``'shop.stock_read'``, or
    ``('shop.stock_read', 'shop.stock_count')`` for an address that reads and changes. A ``GET``
    takes those that only read, any other method those that ``writes``. ``reads=True`` lets a
    search use ``POST``. ``needs=client_api.SIGNED_IN`` is for every linked app and every account.

    The mark is the check, for apps and for browsers: somebody is signed in who has every
    permission of the ability; an app must have been given it as well. ``request.user`` is the
    person, limited to the abilities of the app; ``request.dlux_client`` is the sign-in
    (``.app``, ``.device``).

    Only what this returns is open to apps. A marked function stays closed under its own name,
    and the subclasses of a marked class are closed until marked themselves.
    """
    if needs is None or callable(needs):
        raise TypeError("client_api needs an ability: @client_api(needs='shop.stock_read'), or client_api.SIGNED_IN.")
    if needs != SIGNED_IN:
        needs = (needs,) if isinstance(needs, str) else tuple(needs)
        if not needs:
            raise ValueError('client_api: needs is empty.')

    def marked(target):
        mark = Mark(needs, bool(reads))
        if isinstance(target, type):
            return _mark_class(target, mark)
        if iscoroutinefunction(target):
            @wraps(target)
            async def opened(*args, **kwargs):
                answer = await _answer_later(_request_in(args, kwargs), mark)
                return answer if answer is not None else await target(*args, **kwargs)
        else:
            @wraps(target)
            def opened(*args, **kwargs):
                answer = _answer_to(_request_in(args, kwargs), mark)
                return answer if answer is not None else target(*args, **kwargs)
        opened.dlux_client_api = mark
        return opened

    return marked if view is None else marked(view)


def may(request, name):
    """Inside a view: may this request use the ability ``name``, too? For a browser and an app."""
    ability, given = abilities().get(name), _given(request)
    if ability is None or not request.user.is_authenticated or (given is not None and name not in given):
        return False
    return ability.allowed_to(request.user)


client_api.SIGNED_IN = SIGNED_IN
client_api.may = may


def mark_of(view):
    """The ``Mark`` an app's request to this view is judged by, or ``None`` for a closed one."""
    mark = getattr(view, 'dlux_client_api', None)
    # Django's as_view() names the class ``view_class``, other libraries ``cls``.
    cls = getattr(view, 'view_class', None) or getattr(view, 'cls', None)
    if isinstance(cls, type):
        # A mark on dispatch() reaches the view, and every subclass, also through a decorator
        # the subclass puts on it. The class that has it is the last one, going up.
        holders = [c for c in cls.__mro__
                   if mark is not None and getattr(vars(c).get('dispatch'), 'dlux_client_api', None) is mark]
        if mark is None or holders:
            mark = vars(cls).get('_dlux_client_api') or (mark if holders and holders[-1] is cls else None)
    return mark if isinstance(mark, Mark) else None


__all__ = ['Ability', 'client_api']
