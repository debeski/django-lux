"""Views that an app signed in to the site may call (``docs/client-apps.md``).

    from dlux.client_api import client_api

    @client_api
    @login_required
    def invoices(request): ...

Everything else refuses an app's token: a view takes part only by saying so. This
module imports nothing, so any view can use it.
"""

METHOD, READ, WRITE = 'method', 'read', 'write'


def client_api(view=None, *, access=METHOD):
    """Let an app's token call this view.

    By default a ``GET`` needs read access and any other method write access.
    ``access='read'`` lets a read-only app send the view a ``POST`` as well (a
    search, for example); ``access='write'`` asks for write access always.

    The view keeps its own checks. ``request.user`` is the person, limited to what
    the app was given; ``request.dlux_client`` is the sign-in (``.app``, ``.token``).
    """
    if access not in (METHOD, READ, WRITE):
        raise ValueError(f"client_api access must be 'method', 'read' or 'write', not {access!r}.")

    def mark(target):
        if isinstance(target, type):
            # View.as_view() copies the attributes of dispatch() to the view.
            inherited = target.dispatch

            def dispatch(self, request, *args, **kwargs):
                return inherited(self, request, *args, **kwargs)

            dispatch.__dict__.update(getattr(inherited, '__dict__', {}))
            dispatch.dlux_client_api = access
            target.dispatch = dispatch
        else:
            target.dlux_client_api = access
        return target

    return mark if view is None else mark(view)


__all__ = ['client_api']
