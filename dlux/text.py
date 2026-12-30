"""Text that people type and others see. A leaf module: models and forms both need it."""

import re
import unicodedata

# They join the letters of some scripts and the parts of an emoji, and turn nothing around.
_JOINERS = '\u200c\u200d'
_NOT_SHOWN = frozenset({'Cc', 'Cf', 'Cs', 'Co', 'Zl', 'Zp'})


def one_line(value):
    """``value`` on one line, without control characters and marks that turn the direction of text."""
    text = re.sub(r'\s+', ' ', str(value or ''))
    return ' '.join(''.join(
        char for char in text if char in _JOINERS or unicodedata.category(char) not in _NOT_SHOWN
    ).split())
