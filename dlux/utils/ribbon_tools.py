"""dlux.utils.ribbon_tools — the buttons that a table brings, Arrange columns and Download, in the ribbon above it.

The ribbon is drawn before the table, and which buttons a table has is known only once it is drawn: its columns are
settled then, and a template may leave it out. So the ribbon marks its place, the table marks its buttons, and
``DluxMiddleware`` moves them when the page is whole. The browser gets the page as it stays.

What is not certain here stays with the table, and personal_columns/js/main.js moves it in the browser: a list in a
window or a ``<template>``, an answer that is no page, and a ribbon that a template writes by hand.
"""
import re
from uuid import uuid4

from django.utils.safestring import mark_safe

# The rest of a tag: a quoted value may have a ">" in it.
_REST = rb'(?:[^<>"\']|"[^"]*"|\'[^\']*\')*'

# What a browser reads as text, to the end of the page where it is not closed.
_TEXT = re.compile(rb'<!--(?!-?>).*?(?:-->|\Z)|<(script|style|textarea|noscript)\b' + _REST + rb'>.*?(?:</\1\s*>|\Z)', re.S | re.I)

_APART = re.compile(rb'<(?:(template)\b|([a-z][\w-]*)(?=\s)' + _REST + rb'?\sclass\s*=\s*(?:"(?:[^"]*\s)?modal(?:\s[^"]*)?"'
                    rb'|\'(?:[^\']*\s)?modal(?:\s[^\']*)?\'|modal(?=[\s>])))', re.I)

_HEADER = re.compile(rb'dlux-ribbon-header')


class RibbonTools:
    """What the ribbons and the tables of one page have marked, in a word that nobody can write into a record."""

    def __init__(self):
        self.word = f'dlux-{uuid4().hex}'
        self.has_ribbon = False
        self.tables = []

    def _mark(self, name):
        return mark_safe(f'<!--{self.word}:{name}-->')

    def places(self):
        """The marks for a ribbon: among its buttons, and where it has none."""
        self.has_ribbon = True
        return {'tools': self._mark('beside'), 'tools_alone': self._mark('alone')}

    def marked(self, tools, html):
        """``html`` of a table with its ``tools`` in it, ``{name: markup}``."""
        self.tables.append(tools)
        number = len(self.tables) - 1
        return self._mark(number) + html + self._mark(f'/{number}')


def expect_tools(request):
    request.dlux_ribbon_tools = RibbonTools()


def _blank(found):
    return b' ' * len(found[0])


def _parts_apart(page, marks):
    """Where in ``page`` a table or a ribbon is not in the page itself: comments, scripts, templates and windows."""
    page = marks.sub(_blank, page)
    parts = [text.span() for text in _TEXT.finditer(page)]
    page = _TEXT.sub(_blank, page)
    for part in _APART.finditer(page):
        depth, end = 0, len(page)
        for tag in re.compile(rb'<(/?)' + (part[1] or part[2]) + rb'(?=[\s/>])' + _REST + rb'>', re.I).finditer(page, part.start()):
            depth += -1 if tag[1] else 1
            if not depth:
                end = tag.end()
                break
        parts.append((part.start(), end))
    return parts


def fill_ribbons(request, response):
    """``response`` with the buttons of each table in the last ribbon above it, in the order of the tables."""
    noted = getattr(request, 'dlux_ribbon_tools', None)
    if (noted is None or not noted.has_ribbon or response.streaming or response.has_header('Content-Encoding')
            or not response.get('Content-Type', '').startswith('text/html')):
        return response
    page = response.content
    pattern = re.compile(rb'<!--' + noted.word.encode() + rb':([a-z]+|/?\d+)-->')
    marks = list(pattern.finditer(page))
    if not marks:
        return response
    parts_apart = _parts_apart(page[:marks[-1].end()], pattern)

    def apart(mark):
        return any(start <= mark.start() < end for start, end in parts_apart)

    ribbons, filled, moved, start = [], {}, {}, None
    for mark in marks:
        name = mark[1].decode()
        if name.isalpha():
            if not apart(mark):
                ribbons.append(mark)
        elif name.isdecimal():
            start = mark
        elif ribbons and start and not apart(start):
            ribbon = ribbons[-1]
            by_hand = _HEADER.finditer(page, ribbon.end(), start.start())
            if any(not apart(header) for header in by_hand):
                continue
            # A table that is drawn twice has its buttons once.
            filled.setdefault(ribbon.start(), {}).update(noted.tables[int(name[1:])])
            moved[start.start()] = mark.end()
    parts, place = [], 0
    for mark in marks:
        if mark.start() < place:
            continue
        parts.append(page[place:mark.start()])
        place = moved.get(mark.start(), mark.end())
        if mark.start() in filled:
            tools = ''.join(filled[mark.start()].values())
            parts.append((tools if mark[1] == b'beside' else f'<div class="dlux-ribbon-actions">{tools}</div>').encode(response.charset))
    response.content = b''.join([*parts, page[place:]])
    if response.has_header('Content-Length'):
        response.headers['Content-Length'] = str(len(response.content))
    return response
