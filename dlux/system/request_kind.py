"""Who asks: a page, or a script of one."""


def wants_json(request):
    """Does a script wait for this answer, and not somebody at a browser?"""
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return True
    accept = request.headers.get('accept', '')
    return 'application/json' in accept and 'text/html' not in accept
