"""Whether this stack can make weather calls.

Its own module: `dlux.relay` reaches the updater runtime, and a leaf such as
`dlux.system.weather` importing it would join a deferred-import cluster.
"""

# The Composer relay operations weather needs (dlux.weather's GEOCODE/CURRENT_OPERATION).
RELAY_OPERATIONS = ('weather.geocode', 'weather.current')
OFFERED_CACHE_KEY = 'dlux:weather:offered'
OFFERED_CACHE_SECONDS = 30


def weather_offered():
    """Whether this stack can make weather calls.

    Generated stacks have no route out, so it takes the Composer relay offering both
    operations. A development server (DEBUG) makes the calls directly instead.
    """
    from django.conf import settings

    if settings.DEBUG:
        return True
    from django.core.cache import cache

    offered = cache.get(OFFERED_CACHE_KEY)
    if offered is None:
        from . import relay

        offered = all(relay.available(operation) for operation in RELAY_OPERATIONS)
        cache.set(OFFERED_CACHE_KEY, offered, OFFERED_CACHE_SECONDS)
    return offered
