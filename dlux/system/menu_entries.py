"""What the sidebar, the navbar and a person's own order of the sidebar share when they are cleaned.

Each says for itself what an entry may hold; the walk through the entries and their
names per language is the same.
"""


def clean_menu_entries(entries, clean, level=0):
    """The cleaned ``entries``, in their order.

    ``clean(entry, inner, level)`` returns the list that takes the place of ``entry``:
    the cleaned entry, nothing when it goes, or its own entries when only they stay.
    ``inner(entries)`` cleans the entries inside it, one level further down; ``level`` is
    0 at the top.
    """
    def inner(children):
        return clean_menu_entries(children, clean, level + 1)

    cleaned = []
    for entry in entries:
        cleaned.extend(clean(entry, inner, level))
    return cleaned


def clean_menu_labels(labels, clean_code, clean_text):
    """The names of an entry per language, ``{code: name}``, without empty codes and names."""
    if not isinstance(labels, dict):
        return {}
    cleaned = {}
    for raw_code, raw_text in labels.items():
        code, text = clean_code(raw_code), clean_text(raw_text)
        if code and text:
            cleaned[code] = text
    return cleaned
