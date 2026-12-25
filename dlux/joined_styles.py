"""A run of DjangoLux's stylesheets as one file, so the first page shows its text sooner.

``dlux/base.html`` links some thirty small stylesheets, and a browser shows nothing before
it has the last of them. ``{% dlux_join_styles %}`` around such a run links one address
instead, ``/sys/api/styles/<tokens>.<signature>.<digest>.css``, which answers with their
contents in the same order. A token names a file by a digest of its path, so an address keeps
its meaning in the next release. The signature is the site's own: nobody else can ask the
server to join, and keep, runs that no page links.

A run stays apart when a project has a file of its own in the place of one of them.

Off in ``DEBUG``, where each file has its own address, and with ``DLUX_JOIN_STYLES = False``.
"""
import hashlib
import re
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.urls import NoReverseMatch, reverse
from django.utils.crypto import constant_time_compare, salted_hmac

from .static_storage import static_revision

TOKEN_LENGTH = 6
MOST_FILES = 60
_ROOT = Path(__file__).resolve().parent / 'static'
_LINK = re.compile(r'<link rel="stylesheet" href="([^"]+)">')
_ADDRESS_IN_CSS = re.compile(r"""url\(\s*(['"]?)(?!data:|/|[a-z][a-z0-9+.-]*:|#)([^'")]+)\1\s*\)""", re.I)


def is_enabled():
    return bool(getattr(settings, 'DLUX_JOIN_STYLES', not settings.DEBUG))


@lru_cache(maxsize=1)
def stylesheets():
    """``{token: path}`` of the stylesheets DjangoLux ships, but for those that import
    another one: that only works at the start of a file."""
    paths = sorted(
        path.relative_to(_ROOT).as_posix() for path in (_ROOT / 'dlux').rglob('*.css')
        if '@import' not in path.read_text(encoding='utf-8')
    )
    return {hashlib.sha256(path.encode()).hexdigest()[:TOKEN_LENGTH]: path for path in paths}


def _without_query(url):
    return url.split('?', 1)[0]


def _is_own(path):
    found = finders.find(path)
    return not found or Path(found).resolve() == (_ROOT / path).resolve()


@lru_cache(maxsize=4)
def _tokens_by_url(static_url):
    tokens = {}
    for token, path in stylesheets().items():
        try:
            address = _without_query(static(path))
        except ValueError:  # a storage with a manifest that lacks the file
            continue
        if _is_own(path):
            tokens[address] = token
    return tokens


def signature(tokens):
    return salted_hmac('dlux.joined_styles', ''.join(tokens), algorithm='sha256').hexdigest()[:16]


def is_signed(tokens, value):
    return constant_time_compare(signature(tokens), value)


def _content(path):
    folder = Path(path).parent

    def absolute(match):
        parts = []
        for part in (folder / match.group(2).split('?')[0].split('#')[0]).parts:
            if part == '..':
                parts.pop()
            else:
                parts.append(part)
        return f'url("{static("/".join(parts))}")'

    return _ADDRESS_IN_CSS.sub(absolute, (_ROOT / path).read_text(encoding='utf-8'))


def _join(tokens):
    known = stylesheets()
    return '\n'.join(_content(known[token]) for token in tokens if token in known) + '\n'


@lru_cache(maxsize=32)
def _joined_once(tokens, revision):
    """Kept per ``revision``, which the addresses of the pictures and fonts inside carry."""
    return _join(tokens)


def joined_css(tokens):
    """The stylesheets of ``tokens`` in their order; tokens of another release are left out."""
    return _join(tokens) if settings.DEBUG else _joined_once(tuple(tokens), static_revision(''))


def digest(css):
    return hashlib.sha256(css.encode('utf-8')).hexdigest()[:16]


def split_tokens(text):
    return tuple(text[start:start + TOKEN_LENGTH] for start in range(0, len(text), TOKEN_LENGTH))


def join_links(html):
    """``html``, a run of stylesheet links, as one link; as it is when it holds anything else."""
    addresses = _LINK.findall(html)
    if len(addresses) < 2 or _LINK.sub('', html).strip():
        return html
    known = _tokens_by_url(settings.STATIC_URL)
    tokens = [known.get(_without_query(address)) for address in addresses]
    if None in tokens or len(tokens) > MOST_FILES:
        return html
    try:
        address = reverse('dlux_joined_styles', kwargs={
            'tokens': ''.join(tokens), 'signed': signature(tokens), 'version': digest(joined_css(tokens)),
        })
    except (NoReverseMatch, OSError):
        return html
    return f'<link rel="stylesheet" href="{address}">\n'
