# Weather

Weather is an opt-in DjangoLux feature. Configure it in **Options → System
Settings → Extra Features → Weather**, or in the same step of first-run setup.

1. Enable weather and enter an OpenWeather API key with access to
   [Current Weather](https://openweathermap.org/api/current) and
   [Geocoding](https://openweathermap.org/api/geocoding-api). Each deployment
   supplies its own provider account and appropriate subscription.
2. Search by city, optionally adding a country code (for example `Tripoli,LY`).
   The location builder works like the Sidebar builder: select a search result
   and **Add** it, then select a chosen location to **Set as default**, move it
   up or down, rename it in the inspector panel, or **Remove** it. A chosen
   location is also put in order by dragging it
   ([`DluxSortable`](ui-integration.md#sortable-lists); a finger holds it for a
   moment first) or with the arrow keys, Home and End. Up to ten locations.
3. Choose Celsius or Fahrenheit, a display style, and a placement, then save.

Display styles are **icon only**, **temperature only**, **icon + temperature**,
and **full** (icon, temperature and condition text); a stored legacy `text`
display value is read as full. Placements are **titlebar**, **user hub**,
**floating**, and **project embeds only**.

**Floating** is a round floating button, like an assistant's launcher: the icon, with the
temperature as a badge (the condition text is in its panel). It starts in the
chosen corner (start/end follow the UI's LTR/RTL direction); each user can drag
it anywhere, it snaps to the nearer side, and the position is kept as that
user's preference (`weather_float_position`), so it follows them across devices.
Its panel opens away from the edges it sits against. The corner selector stays
disabled, with a bubble that says why, unless Floating is selected.

**Preview**: Extra Features lifts the Options modal off the live page like the
visual steps, so placement, display, units and corner can be tried before
saving. In a preview the widget's reading request carries the draft token, so it
reads the unsaved settings too.

Titlebar and User hub placements make weather a **titlebar action**, like
Search or Notifications: it appears in **System Settings → Titlebar → action
order** (after Notifications by default) and can be reordered there, it takes
the bar's button shape, and it groups into the action rail on narrow screens.
Titlebar keeps it in the bar under every hub style. User hub follows the hub: it
sits in the user-hub dropdown card, or in the bar when the hub style lays its
actions out there. Only an icon fits the round button, so the temperature and
text displays widen it into a pill. A centred title is centred on the bar
itself, not between its sides, so the pill neither moves the title nor makes it
jump when the reading loads.

Click an indicator to open its panel, placed the way the notifications panel
is (under the trigger, under the rail when grouped, across the width under the
header on phones). It shows the location selector (a Dlux choice selector),
condition, temperature,
feels-like temperature, observation time, and provider attribution. Escape or
an outside click closes it. The dashboard card keeps these details visible.
The location selector changes only that widget; it does not change the system
default or other users' settings. English and Arabic interface text is included;
weather descriptions use the active interface language supported by OpenWeather.

Turning weather off disables its settings with bubbles that say why, preserves
the key and locations, and renders no weather widgets. Authenticated users may
read weather for configured locations only. Location searches require a
superuser and an enabled settings draft, so a new key/location can be tested
before saving. A disabled deployment's weather read endpoint returns 404.

## Add weather to a project dashboard

![A library's overview page with the weather card beside the books due next](images/weather-card.webp)

In a template extending `dlux/base.html`, such as a CRM dashboard:

```django
{% load dlux_weather %}
{% weather_widget variant="card" %}
```

For a compact clickable indicator:

```django
{% load dlux_weather %}
{% weather_widget %}
```

Both use System Settings automatically. No project view, credentials, JavaScript
initialization, or API requests are needed. Assets are included once per request.
The tag renders nothing for anonymous users or while weather is disabled.
Choose **Project embeds only** to keep the dashboard card without shell weather.

An optional `location="32.88720,13.19130"` chooses a configured location by its
normalized five-decimal `lat,lon` ID; unknown IDs render nothing. Omit it to use
the system default. The `placement` argument is reserved for DjangoLux's
shell slots; project embeds should omit it.

Floating offsets can be adjusted in project CSS to accommodate other controls:

```css
:root {
  --dlux-weather-bottom-offset: 4.5rem;
  --dlux-weather-top-offset: 5rem;
  --dlux-weather-side-offset: .5rem;
}
```

## Storage, caching, and operation

Configuration lives in `SystemSettings.extra_config['weather']`; project-owned
`extra_config['app']` namespaces remain intact. No migration is needed. Defaults
and normalization live in `dlux/system/weather.py`. Read runtime configuration
through `dlux.weather.get_weather_config()` (server-side only).

The key is stored encrypted ([The deployment key](deployment-configuration.md#the-deployment-key)),
never filled back into the form, and excluded from portable settings export/import.
Leave its field blank to retain it. Enter it again after importing settings into a new
deployment. Imports retain an existing destination key.

**The calls to OpenWeather are made by the Composer agent.** In a Dlux-generated
stack neither `web` nor `worker` can reach the internet: only the Composer agent
(and `smtp-relay`, for mail) sits on the `egress` network. The task worker
(`dlux_worker`, see [Task Runner](task-runner.md)) is part of every Dlux stack, so
web never makes the calls itself. Web queues a task; the task asks
the agent to make the call through the [egress relay](outbound-requests.md) using the
built-in operations `weather.geocode` and `weather.current`; and the answer goes into
the shared cache, which web reads. The API key is sealed to a key only the agent
holds, so it is never on the shared volume in the clear, and the agent returns only
the fields weather reads. This requires **Composer 1.6.0 or later**; nothing has
to change in `compose.yml`.

Weather is offered only when the agent offers both operations. Otherwise the Weather
switch in System Settings is disabled with a note, the widget and titlebar action are
not shown, and the weather endpoints answer `404`; the stored settings are kept. The
operations are built into Composer and need no approval, so this means the agent is not
answering or predates them: `./start.sh self update` and `./start.sh agent update`. Under `DEBUG` (a development server with no task
worker) weather is always offered and web makes the calls itself, which works where
your machine can reach the internet. Keep `web` and `worker` off `egress`
([Outbound Requests](outbound-requests.md)).

The settings page tells you which of these applies when a search fails:

| Reason | Meaning and fix |
| --- | --- |
| `credentials` | OpenWeather refused the key; check it is active and has Geocoding access. |
| `network` | OpenWeather could not be reached from the agent; check the host's internet access. |
| `relay` | The agent did not answer in time: check `composer-agent` is running and up to date. |
| `worker` | No `dlux_worker` is running or it did not answer in time: check the `worker` service is running. |
| `provider` | OpenWeather answered with an error (or an unexpected reply); try again. |

`python manage.py dlux_relay weather.geocode weather.current` shows whether the
agent offers both.

- **Readings.** Web serves the cached reading. When it is missing or older than
  15 minutes, web queues `dlux.tasks.weather_refresh`, at most once per reading
  every 30 seconds. Until a first reading exists the endpoint answers `202
  {"status": "pending"}` and the widget shows *Loading* and asks again every
  three seconds (six times). A failed fetch is reported (`503`) rather than left
  pending. A reading older than 15 minutes is served while it refreshes, marked
  stale, for up to 24 hours; an observation older than two hours is also stale.
- **City search** (superusers only). Web queues `dlux.tasks.weather_search` and
  answers `202` with a token and a `result_url` at once. The settings page polls
  `GET /sys/api/weather/locations/<token>/` every half second: `202` while the
  worker runs it, then `200` with the locations (handed out once), `502` with the
  reason, or `502 worker` when ten seconds pass without an answer. Only the
  superuser who started a search can read it (`404` otherwise). An unsaved key is
  encrypted before it reaches the task queue and sealed again for the agent.

Tasks are sent by name, so the worker must run a DjangoLux release that registers
them. A deployment's `web` and `worker` run the same release, so they always
match. Web checks for a live worker (a fresh `dlux_worker` heartbeat) once a
minute.

The worker and web share Django's default cache, so it must be a shared backend
(Redis, as generated stacks use); LocMemCache is per process and would never see
the worker's answer. Widgets on the same page share in-flight requests, and
hidden browser tabs skip the periodic 15-minute refresh.

Endpoints: `GET /sys/api/weather/?location=<configured-id>` and administrator
`POST /sys/api/weather/locations/` (CSRF protected, body: `query`, `enabled: true`,
optional draft `api_key`). Neither response includes credentials. New assets
require `collectstatic` when installing into a deployed project.

If an administrator's search reports a key error, check the account/key status
and access to both APIs. For local Python installations without a usable CA
bundle, configure a trusted bundle through `SSL_CERT_FILE`; do not disable TLS
verification. On macOS, `/etc/ssl/cert.pem` supplies one.
