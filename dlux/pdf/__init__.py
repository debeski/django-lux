"""Optional PDF interface. Projects own documents, permissions and persistence."""

NAMESPACE = 'dlux.pdf'
DEFAULTS = {'editing_enabled': True, 'history_enabled': True, 'max_pages': 500, 'max_source_mb': 100}
PDF_UNAVAILABLE = (
    'Unavailable: this project image does not include the PDF tools. Add django-lux[pdf] to the '
    'project requirements and rebuild the image.'
)


def get_pdf_features(config=None):
    """The saved PDF tool settings, or those of ``config``, within their limits."""
    from dlux.utils import get_app_system_config

    if config is None:
        config = get_app_system_config(NAMESPACE, {})
    if not isinstance(config, dict):
        config = {}
    result = {key: config.get(key, DEFAULTS[key]) is True for key in ('editing_enabled', 'history_enabled')}
    for key, maximum in [('max_pages', 5000), ('max_source_mb', 500)]:
        try:
            value = int(config.get(key, DEFAULTS[key]))
        except (TypeError, ValueError):
            value = DEFAULTS[key]
        result[key] = max(1, min(maximum, value))
    return result


def pdf_available():
    """Whether this install can build PDFs: the ``pdf`` extra (``pypdf``) is installed.

    The editor refuses without it, and a project's own Edit button should check
    it beside ``get_pdf_features()['editing_enabled']``.
    """
    from importlib.util import find_spec

    return find_spec('pypdf') is not None


_registered = False


def register_pdf_options():
    """Show the PDF tools controls in System Settings > Extra Features."""
    global _registered
    _registered = True


def pdf_tools_registered():
    return _registered
