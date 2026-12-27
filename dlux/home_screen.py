"""What a phone needs to put the site on its home screen: a manifest and square icons.

The name, the logo and the theme come from System Settings. The addresses hold a digest of
all of it, so a browser keeps each file for good and a change gives new addresses. Anyone may
fetch them: the sign-in page shows the same name and logo.

There is no service worker, so the site still needs its connection.
"""

import hashlib
import io
import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

from django.contrib.staticfiles import finders
from django.core.cache import cache
from django.templatetags.static import static
from django.urls import NoReverseMatch, get_script_prefix, reverse

#: name in the address -> (pixels, part of them the logo fills, filled background).
#: An iPhone paints what is clear black, and Android cuts a "maskable" icon to a shape of its own.
ICONS = {
    '180': (180, 0.84, True),
    '192': (192, 1, False),
    '512': (512, 1, False),
    'maskable-512': (512, 0.66, True),
}
WHITE = (255, 255, 255)
_OWN_LOGO = 'img/base_logo.svg'
_OWN_PICTURE = Path(__file__).resolve().parent / 'static' / 'img' / 'base_logo-512.png'


@lru_cache(maxsize=1)
def _logo_is_ours():
    """Whether a project left DjangoLux's own logo file in place."""
    found = finders.find(_OWN_LOGO)
    return bool(found) and Path(found).resolve().parent == _OWN_PICTURE.parent


def _is_vector(address):
    return address.split('?')[0].lower().endswith('.svg')


def _drawing(config):
    """``(key, address)`` of what the icons are made of. ``key`` names pictures that can be redrawn,
    ``address`` a project's vector picture, which is linked as it is. The icon comes before the logo."""
    # A static address may end in the release (`?v=`), and a setting holds it without.
    own = static(_OWN_LOGO).split('?')[0]
    addresses = [str(config.get(name) or '') for name in ('favicon_url', 'logo_url')]
    chosen = [address for address in addresses if address and not (address.split('?')[0] == own and _logo_is_ours())]
    if not chosen:
        return 'own', ''
    pictures = [address for address in chosen if not _is_vector(address)]
    return ('|'.join(pictures), '') if pictures else ('', chosen[0])


def _pictures(config):
    """The bytes of the pictures ``_drawing`` names, as far as they can be read."""
    from .models import SystemSettings

    settings = SystemSettings.load()
    root = static('')
    for asset, field in (('favicon_asset', 'favicon'), ('logo_asset', 'logo')):
        file = getattr(getattr(settings, asset, None), 'file', None) or getattr(settings, field, None)
        address = str(config.get(f'{field}_url') or '')
        try:
            if file and file.name:
                with file.open('rb') as stored:
                    yield stored.read()
            elif address.startswith(root) and not _is_vector(address):
                found = finders.find(unquote(address[len(root):].split('?')[0]))
                if found:
                    yield Path(found).read_bytes()
        except (OSError, ValueError):
            continue


def _name(config, language):
    from .utils.config import resolve_system_name

    return resolve_system_name(config.get('system_names') or {}, language, config.get('default_language') or 'en') or 'DjangoLux'


def is_drawn(config):
    """Whether there are icons to draw, and not only a vector picture of the project."""
    return bool(_drawing(config)[0])


def version(config):
    parts = [config.get('system_names') or {}, config.get('default_language'), config.get('default_theme'), *_drawing(config)]
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def theme_colour(config):
    from .themes import get_theme_options

    themes = get_theme_options(allowed_themes=[config.get('default_theme')]) if config.get('default_theme') else []
    return (themes[0].get('color') if themes else '') or '#ffffff'


def links(config, language):
    """``{'manifest', 'touch_icon', 'colour'}`` for a page's head, or None where the addresses are not mounted."""
    current = version(config)
    key = _drawing(config)[0]
    try:
        return {
            'manifest': reverse('dlux_home_manifest', kwargs={'version': current, 'language': language}),
            'touch_icon': reverse('dlux_home_icon', kwargs={'version': current, 'name': '180'}) if key else '',
            'colour': theme_colour(config),
        }
    except NoReverseMatch:
        return None


def manifest(config, language):
    from .utils.localization import normalize_language_catalog

    key, address = _drawing(config)
    current, name, root = version(config), _name(config, language), get_script_prefix()
    direction = normalize_language_catalog(config.get('languages', {})).get(language, {}).get('dir', 'ltr')
    if key:
        icons = [{
            'src': reverse('dlux_home_icon', kwargs={'version': current, 'name': icon}),
            'sizes': f'{pixels}x{pixels}', 'type': 'image/png', 'purpose': 'maskable' if icon.startswith('maskable') else 'any',
        } for icon, (pixels, _part, _filled) in ICONS.items() if icon != '180']
    else:
        icons = [{'src': address, 'sizes': 'any', 'type': 'image/svg+xml'}]
    return {
        'id': root, 'name': name, 'short_name': name, 'start_url': root, 'scope': root, 'display': 'standalone',
        'lang': language, 'dir': direction,
        'background_color': '#ffffff', 'theme_color': theme_colour(config), 'icons': icons,
    }


def _best_picture(config):
    """The picture whose shorter side is longest, decoded, or DjangoLux's own logo."""
    from .utils.images import READ_ERRORS, _decode, eight_bit, open_picture

    best = None
    for data in _pictures(config):
        try:
            image, parts = open_picture(data)
            _decode(image, parts, 1024)
        except READ_ERRORS:
            continue
        # The icon wins a tie, and as soon as it is large enough.
        if best is None or min(best.size) < min(ICONS['180'][0], min(image.size)):
            best = eight_bit(image)
    if best is None:
        from PIL import Image

        best = Image.open(_OWN_PICTURE)
    return best.convert('RGBA')


def _background(image, colour):
    """White, or the theme's colour behind a logo that is itself white."""
    small = image.resize((32, 32))
    seen = [pixel[:3] for pixel in small.getdata() if pixel[3] > 128]
    light = seen and sum(sum(pixel) for pixel in seen) / len(seen) > 3 * 225
    if not light or len(seen) == 32 * 32:
        return WHITE
    from PIL import ImageColor

    try:
        dark = ImageColor.getrgb(colour)[:3]
    except ValueError:
        return (31, 41, 55)
    return dark if sum(dark) < 3 * 160 else (31, 41, 55)


def draw_icon(name, config):
    """The PNG of one icon: the whole logo in the middle of a square."""
    from PIL import Image

    pixels, part, filled = ICONS[name]
    logo = _best_picture(config)
    # Clear edges count for nothing: many logos come with a wide margin of their own.
    logo = logo.crop(logo.getchannel('A').getbbox() or (0, 0, *logo.size))
    inner = max(1, round(pixels * part))
    scale = min(inner / logo.width, inner / logo.height)
    logo = logo.resize((max(1, round(logo.width * scale)), max(1, round(logo.height * scale))), Image.Resampling.LANCZOS)
    background = (*_background(logo, theme_colour(config)), 255) if filled else (0, 0, 0, 0)
    square = Image.new('RGBA', (pixels, pixels), background)
    square.alpha_composite(logo, ((pixels - logo.width) // 2, (pixels - logo.height) // 2))
    output = io.BytesIO()
    (square.convert('RGB') if filled else square).save(output, format='PNG', optimize=True)
    return output.getvalue()


def icon(name, config):
    key = f'dlux:home-icon:{version(config)}:{name}'
    try:
        found = cache.get(key)
    except Exception:  # noqa: BLE001 - the cache only saves work
        found = None
    if found is None:
        found = draw_icon(name, config)
        try:
            cache.set(key, found, 7 * 24 * 3600)
        except Exception:  # noqa: BLE001
            pass
    return found
