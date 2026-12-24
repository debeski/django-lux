"""Is there a page behind a view that can be opened? Told from its code and its templates, never by calling it.

A view that only builds JSON, only sends a file, or only fills a template that is a
piece of a page has an address that opens and still is no place to go to. The code a
GET runs is followed through the view's own methods and the functions it calls, and
what can make a response is noted. One sign of a page is enough to call it a page. So
is not knowing (a template that cannot be found, a helper that cannot be read), but
then the answer says it is not sure, and the builders keep the entry behind a switch.
"""

import types

from django.http import FileResponse, HttpResponse, JsonResponse, StreamingHttpResponse
from django.http.response import HttpResponseRedirectBase
from django.shortcuts import redirect, render
from django.template.loader import get_template, render_to_string
from django.template.response import SimpleTemplateResponse
from django.views.generic.base import TemplateResponseMixin, View

from .callbacks import view_option, without_partial

PAGE, FILE, PART = 'page', 'file', 'part'

# More than any view needs. Past it the code was not read to its end, so: a page.
_MAX_FUNCTIONS = 400
_TEMPLATE_SUFFIXES = ('.html', '.htm')


class _Signs:
    def __init__(self):
        self.renders = self.redirects = self.json = self.file = self.plain = self.unread = False
        self.templates = set()


def _codes(code):
    """``code`` and the functions, lambdas and comprehensions written inside it."""
    yield code
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            yield from _codes(constant)


def _is_library(function):
    """Django and the standard library are known here by name; their code is not followed."""
    module = getattr(function, '__module__', '') or ''
    root = module.split('.')[0]
    import sys

    return root == 'django' or root in sys.stdlib_module_names


def _innermost(function):
    """The view itself, under partials and the decorators that keep it as ``__wrapped__``."""
    function = without_partial(function)
    while getattr(function, '__wrapped__', None) is not None:
        function = without_partial(function.__wrapped__)
    return function


def _note(value, signs):
    """What a name the code uses can answer with. Returns a function to follow, or None."""
    if isinstance(value, type):
        if issubclass(value, HttpResponseRedirectBase):
            signs.redirects = True
        elif issubclass(value, JsonResponse):
            signs.json = True
        elif issubclass(value, (FileResponse, StreamingHttpResponse)):
            signs.file = True
        elif issubclass(value, SimpleTemplateResponse):
            signs.renders = True
        elif value is HttpResponse:
            signs.plain = True
        elif not issubclass(value, HttpResponse) and isinstance(value.__dict__.get('__call__'), types.FunctionType):
            return value.__dict__['__call__']
        return None
    if value is render:
        signs.renders = True
        return None
    if value is redirect:
        signs.redirects = True
        return None
    if value is render_to_string or not callable(value):
        return None
    function = _innermost(getattr(value, '__func__', value))
    if isinstance(function, types.FunctionType):
        return None if _is_library(function) else function
    return None


def _note_text(value, signs):
    """Template names and the download header, in a constant of the code or of its module."""
    for text in value if isinstance(value, (tuple, list)) else (value,):
        if not isinstance(text, str):
            continue
        if text.lower() == 'content-disposition':
            signs.file = True
        elif text.endswith(_TEMPLATE_SUFFIXES):
            signs.templates.add(text)


def _methods(view_class, name):
    """Every definition of a method on the class, so that ``super()`` is followed too."""
    for base in view_class.__mro__:
        if base in (View, object):
            continue
        method = base.__dict__.get(name)
        method = getattr(method, '__func__', method)
        if isinstance(method, types.FunctionType):
            yield base, method


def _follow(starts, view_class, signs):
    waiting, seen = list(starts), set()
    while waiting:
        function = _innermost(waiting.pop())
        code = getattr(function, '__code__', None)
        if code is None or code in seen:
            continue
        if len(seen) >= _MAX_FUNCTIONS:
            signs.unread = True
            return
        seen.add(code)
        closure = {}
        for name, cell in zip(code.co_freevars, function.__closure__ or ()):
            try:
                closure[name] = cell.cell_contents
            except ValueError:
                signs.unread = True
        for part in _codes(code):
            for constant in part.co_consts:
                _note_text(constant, signs)
            for name in (*part.co_names, *part.co_freevars):
                value = closure.get(name, function.__globals__.get(name))
                if value is None:
                    _note_local_import(name, signs)
                _note_text(value, signs)
                found = _note(value, signs) if value is not None else None
                if found is not None:
                    waiting.append(found)
                if view_class is None:
                    continue
                _note_text(getattr(view_class, name, None), signs)
                for base, method in _methods(view_class, name):
                    if base is TemplateResponseMixin:
                        signs.renders = signs.renders or name == 'render_to_response'
                    else:
                        waiting.append(method)


def _note_local_import(name, signs):
    """A name that is not the module's: imported inside the function, or an attribute."""
    if name in ('render', 'TemplateResponse', 'SimpleTemplateResponse'):
        signs.renders = True
    elif name in ('redirect', 'HttpResponseRedirect'):
        signs.redirects = True
    elif name == 'HttpResponse':
        signs.plain = True
    elif name == 'JsonResponse':
        signs.json = True
    elif name in ('FileResponse', 'StreamingHttpResponse'):
        signs.file = True
    elif 'render' in name and name not in ('render_to_string', 'render_to_response'):
        # Somebody's own way to draw something: it may well be a page.
        signs.unread = True


def _is_whole_page(name):
    """Does the template make a document: extends another one, or holds ``<html``? ``None`` when unknown."""
    try:
        template = get_template(name).template
        nodes, source = template.nodelist, template.source
    except Exception:
        return None
    return any(type(node).__name__ == 'ExtendsNode' for node in nodes) or '<html' in source.lower()


def _default_template(callback, view_class):
    """The name Django's list and detail views make from their model when none is given."""
    suffix = getattr(view_class, 'template_name_suffix', None)
    model = view_option(callback, 'model') or getattr(view_option(callback, 'queryset'), 'model', None)
    if not suffix or model is None:
        return None
    return f'{model._meta.app_label}/{model._meta.model_name}{suffix}.html'


def what_opens(callback):
    """``(kind, sure)``: a ``page``, a ``file`` (a download or a script) or a ``part`` (JSON, a piece of a page)."""
    if callback is None:
        return PAGE, True
    view_class, signs = getattr(callback, 'view_class', None), _Signs()
    if view_class is None:
        starts = [_innermost(callback)]
        _note_text([*getattr(callback, 'args', ()), *(getattr(callback, 'keywords', None) or {}).values()], signs)
    else:
        starts = [method for name in ('dispatch', 'get') for _base, method in _methods(view_class, name)]
        if isinstance(view_class, type) and issubclass(view_class, TemplateResponseMixin):
            content_type = str(view_option(callback, 'content_type') or 'text/html')
            if not content_type.startswith(('text/html', 'application/xhtml')):
                return FILE, True
            template = view_option(callback, 'template_name') or _default_template(callback, view_class)
            _note_text(template, signs)
    if not starts or not all(isinstance(start, types.FunctionType) for start in starts):
        return PAGE, False
    _follow(starts, view_class, signs)
    if signs.renders:
        whole = [_is_whole_page(name) for name in sorted(signs.templates)]
        if True in whole:
            return PAGE, True
        if not signs.unread and whole and None not in whole:
            return PART, True
        return PAGE, False
    if signs.unread:
        return PAGE, False
    # A whole page may be filled by hand (`HttpResponse(render_to_string(…))`) beside the data.
    if signs.plain and any(_is_whole_page(name) is not False for name in signs.templates):
        return PAGE, False
    # Sends the visitor on to a page of its own.
    if signs.redirects and not (signs.json or signs.file):
        return PAGE, True
    if signs.file:
        return FILE, True
    if signs.json:
        return PART, True
    # A class that answers without any handler method speaks a protocol of its own.
    if view_class is not None and not hasattr(view_class, 'get'):
        return PART, True
    return PAGE, False
