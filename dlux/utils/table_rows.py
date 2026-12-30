"""dlux.utils.table_rows — the records of a table, as a download needs them."""
from .word_search import without_near


def shown_rows(table, scope='page'):
    """The records of ``table`` in the order on screen, for a download.

    ``'page'`` gives those of the page as a list, ``'all'`` every record that the filters
    left: a queryset where the table has one. The records that miss a word of a search are
    only among those of the page. The table has to be built for the request that
    asks for the download, because the request names the page, its size and the clicked header.
    """
    if scope not in ('page', 'all'):
        raise ValueError(f"shown_rows() takes 'page' or 'all', not {scope!r}.")
    if scope == 'all':
        return without_near(table.data.data)
    if not getattr(table, '_dlux_request_configured', False):
        raise ValueError('This table knows no page: build it with request=request.')
    page = getattr(table, 'page', None)
    return list(page.object_list.data if page else table.data.data)
