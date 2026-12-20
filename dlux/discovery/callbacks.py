"""What a view says about itself: its options, whether it can be opened, its permissions, whether it is a dialog.

Read from the view, never by calling it: a route is judged while the site runs.
Everything here answers "I cannot tell" in favour of the route, so an unusual view
stays a page; ``dlux_exclude`` and ``dlux_modal`` are for what only its author knows.
"""

import functools
import types
from pathlib import Path

import django

_DJANGO_ROOT = str(Path(django.__file__).parent)


def view_option(callback, name, default=None):
    """An option set on the callback, in ``as_view()`` or on the view class, in that order.

    ``as_view()`` returns a plain function, so an attribute of the class is not on it.
    """
    if callback is None:
        return default
    if hasattr(callback, name):
        return getattr(callback, name)
    initkwargs = getattr(callback, 'view_initkwargs', None) or {}
    if name in initkwargs:
        return initkwargs[name]
    value = getattr(getattr(callback, 'view_class', None), name, default)
    # A property or a method needs an instance and a request: not an answer here.
    if isinstance(value, (property, types.FunctionType, classmethod, staticmethod)):
        return default
    return value


def without_partial(function):
    """The function a ``functools.partial`` calls, as in ``path('add/', partial(edit, kind='letter'))``."""
    while isinstance(function, functools.partial):
        function = function.func
    return function


def _django_closure(function):
    """``(qualified name, closed-over values)`` of a function Django's own decorators made, else ``('', {})``.

    ``functools.wraps`` copies the name and module of the view onto the wrapper; the
    code object still says what the wrapper is.
    """
    code = getattr(function, '__code__', None)
    if code is None or not code.co_filename.startswith(_DJANGO_ROOT):
        return '', {}
    values = {}
    for name, cell in zip(code.co_freevars, getattr(function, '__closure__', None) or ()):
        try:
            values[name] = cell.cell_contents
        except ValueError:
            continue
    return code.co_qualname, values


def _decorators(function):
    """Django's decorators around ``function``, the ones ``method_decorator`` applied included."""
    seen = set()
    function = without_partial(function)
    while function is not None and id(function) not in seen:
        seen.add(id(function))
        name, values = _django_closure(function)
        if name:
            yield name, values
            for decorator in values.get('decorators') or () if name.startswith('_multi_decorate.') else ():
                yield _django_closure(decorator)
        function = without_partial(getattr(function, '__wrapped__', None))


def _view_functions(callback):
    """Every function a GET passes through: the callback, and a class's ``dispatch`` and ``get``."""
    yield callback
    view_class = getattr(callback, 'view_class', None)
    for name in ('dispatch', 'get'):
        if getattr(view_class, name, None) is not None:
            yield getattr(view_class, name)


def accepts_visit(callback):
    """Can the address be opened, that is, does the view answer a GET? ``True`` when it cannot be told."""
    view_class = getattr(callback, 'view_class', None)
    if view_class is not None:
        methods = view_option(callback, 'http_method_names')
        if methods and 'get' not in {str(method).lower() for method in methods}:
            return False
        # A class that handles other methods and not this one answers 405. One with no
        # handler at all does its work in dispatch().
        if not hasattr(view_class, 'get') and any(
                hasattr(view_class, method) for method in ('post', 'put', 'patch', 'delete')):
            return False
    for function in _view_functions(callback):
        for name, values in _decorators(function):
            if name.startswith('require_http_methods.') and 'GET' not in (values.get('request_method_list') or ('GET',)):
                return False
    return True


def declared_permissions(callback):
    """``(permissions, every one is needed)`` as the view enforces them, or ``([], False)``.

    ``sidebar_permissions`` is a menu's own list, any of which is enough. A class's
    ``permission_required`` and Django's decorator of that name need all of theirs.
    """
    menu = _as_list(view_option(callback, 'sidebar_permissions'))
    if menu:
        return menu, False
    on_callback = _as_list(getattr(callback, 'permission_required', None))
    if on_callback:
        return on_callback, False
    needed = _as_list(view_option(callback, 'permission_required'))
    for function in _view_functions(callback):
        for name, values in _decorators(function):
            if not name.startswith('user_passes_test.'):
                continue
            test_name, test_values = _django_closure(values.get('test_func'))
            if test_name.startswith('permission_required.'):
                needed += [p for p in _as_list(test_values.get('perms')) if p not in needed]
    return needed, bool(needed)


def is_dialog(callback):
    """Does the view answer with the content of a dynamic modal, not with a page?

    ``dlux_modal`` says so for a view of any kind, or with ``False`` says the opposite.
    """
    declared = view_option(callback, 'dlux_modal')
    if declared is not None:
        return bool(declared)
    return any(
        base.__name__ == 'DynamicModalManagerView' and base.__module__.startswith('dlux.')
        for base in getattr(getattr(callback, 'view_class', None), '__mro__', ())
    )


def _as_list(value):
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple, set, frozenset)):
        return [item for item in value if item]
    return []
