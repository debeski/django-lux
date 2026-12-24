"""Views that an app signed in to the site may call (``docs/client-apps.md``).

    from dlux.client_api import client_api

    @client_api
    @login_required
    def invoices(request): ...

Everything else refuses an app's token: a view takes part only by saying so. This
module imports nothing of DjangoLux, so any view can use it.
"""

from functools import wraps
from inspect import iscoroutinefunction

METHOD, READ, WRITE = 'method', 'read', 'write'


class Mark:
    """One ``client_api``: an object of its own, so that ``client_access`` can tell whose it is."""

    def __init__(self, access):
        self.access = access


def client_api(view=None, *, access=METHOD):
    """Let an app's token call this view.

    By default a ``GET`` needs read access and any other method write access.
    ``access='read'`` lets a read-only app send the view a ``POST`` as well (a
    search, for example); ``access='write'`` asks for write access always.

    Only what this returns is open to apps. A marked function stays closed under its
    own name, and the subclasses of a marked class are closed until marked themselves.

    The view keeps its own checks. ``request.user`` is the person, limited to what
    the app was given; ``request.dlux_client`` is the sign-in (``.app``, ``.token``).
    """
    if access not in (METHOD, READ, WRITE):
        raise ValueError(f"client_api access must be 'method', 'read' or 'write', not {access!r}.")

    def mark(target):
        if isinstance(target, type):
            target._dlux_client_api = Mark(access)
            return target
        if iscoroutinefunction(target):
            @wraps(target)
            async def opened(*args, **kwargs):
                return await target(*args, **kwargs)
        else:
            @wraps(target)
            def opened(*args, **kwargs):
                return target(*args, **kwargs)
        opened.dlux_client_api = Mark(access)
        return opened

    return mark if view is None else mark(view)


def client_access(view):
    """What an app needs to call this view: ``'method'``, ``'read'``, ``'write'``, or ``None`` for a closed one."""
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
    return mark.access if isinstance(mark, Mark) else None


__all__ = ['client_api']
