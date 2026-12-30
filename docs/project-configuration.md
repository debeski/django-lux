# Project Configuration

Use this guide for configuration owned by a Django project. Runtime administrators
can refine these defaults later in System Settings; see
[System Configuration](system-configuration.md).

## `DLUX_CONFIG`

Set `DLUX_CONFIG` in the project settings module before calling
`dlux_settings(globals())`. It supplies code-owned defaults beneath the database
singleton, so it is the right place for a deployable baseline rather than per-user
choices.

```python
DLUX_CONFIG = {
    "homepage_config": {
        "default_url": "/dashboard/",
        "allow_user_override": True,
    },
    "search_config": {"enabled": True, "display_mode": "icon"},
    "reports": {"exclude_models": ["billing.LedgerEntry"]},
    "extra": {"app": {"billing": {"warn_overdue_days": 30}}},
}
```

Use `homepage_config` and `search_config` for new work. The legacy homepage/public
page and titlebar search aliases are compatibility mirrors scheduled for removal in
1.26.0; see [Deprecation Countdown](deprecation-countdown.md).

Project-owned application settings belong below `extra_config['app'][namespace]`,
edited through a registered app settings tile rather than by extending the core
System Settings form; see [Project-wide app config](ui-integration.md#project-wide-app-config)
and [Settings tiles in Options](ui-integration.md#settings-tiles-in-options).
`extra_config` itself must not be seeded with DjangoLux defaults: doing so can
overwrite host-project data.

## Themes and fonts

Register project-owned themes with `DLUX_CUSTOM_THEMES` and WOFF2 font families with
`DLUX_CUSTOM_FONTS`. Registered items join the same registry used by setup,
validation, allowlists, previews, per-user selection, the
`/sys/api/styles/<version>.css` stylesheet that `dlux/base.html` links and the
`/fonts/<slug>.css` stylesheet that `dlux/public_base.html` links; do not add a
parallel selector or stylesheet loading path. A face is only downloaded when a
page uses its family, so the page stylesheet lists every registered font.

A rule that applies to one named theme (`:root.theme-dark .x`) lives in that theme's
stylesheet under `dlux/static/dlux/themes/css/`, never in a feature stylesheet;
feature CSS styles every theme through `--dlux-*` tokens whose defaults sit in
`base/css/main.css`. `test_theme_tokens` enforces this for the package. Custom
themes follow the same rule in their own CSS file.

Mono, Dark, Gothic, Retro, Neon, Prism and Aether dress many more components than the
light themes do. They share those rules in `themes/css/components.css`, which reads
tokens; each theme's own file sets the values and holds what only that theme does. The
sheet is linked ahead of the theme, so the theme's own rules win a tie. Light, Royal,
Gold, Green, Red and custom themes do not load it.

- A new component gets its rules in its feature stylesheet, on the component roles
  below. It then needs no rule per theme.
- A rule in `components.css` reads the component's own token first and a role after it:
  `var(--dlux-file-card-shadow, none)`. A theme that wants another value sets the token.
- A rule that only some of the seven have stands under `&:where(.theme-…)`, which adds no
  weight to the selector.

### Component roles

Every theme has these, so a component that uses them fits all twelve. The light values
are in `base/css/main.css`.

| Token | Role |
| --- | --- |
| `--title`, `--dlux-ink-muted` | Text, and its quiet variant. |
| `--dlux-ink-mark`, `--dlux-ink-hover` | Text that stands out (a value, an active entry), and text under the pointer. |
| `--dlux-line`, `--dlux-line-soft` | The edge of a card, menu or field, and a divider inside one. |
| `--dlux-line-hover`, `--dlux-line-focus` | That edge under the pointer, and with the cursor in it. |
| `--dlux-panel-bg` | A panel that stands on the page: a card, a menu, a popup. May be a gradient, so use `background`. |
| `--dlux-strip-bg`, `--dlux-recess-bg` | A band inside a panel, and a sunken area. |
| `--dlux-hover-bg` | The fill of a row or button under the pointer. |
| `--dlux-fill-accent` | The accent as a fill, with `--on-primal` text. May be a gradient. |
| `--dlux-float-shadow` | The shadow of something that floats: a popup, an open menu. |

### Accent and text tokens

Every theme's `:root.theme-<slug>` block declares its accent pair and the text
colour for each:

| Token | Meaning |
| --- | --- |
| `--primal` | The accent fill: primary buttons, the active pill, page and list item. |
| `--primal_dark` | The accent's hover and pressed fill. |
| `--on-primal` | Text and icons on a `--primal` fill. |
| `--on-primal_dark` | Text and icons on a `--primal_dark` fill. |
| `--dlux-accent-text` | The accent as text or an icon on a page surface. Defaults to `--primal`. |
| `--dlux-accent-text_dark` | Its darker shade: headings, hover. Defaults to `--primal_dark`. |
| `--dlux-danger-text`, `--dlux-success-text` | What `.text-danger` and `.text-success` print. |
| `--dlux-warning-text` | What `.dlux-warning-text` prints. `.text-warning` is Bootstrap's yellow, for icons only. Keep Bootstrap's `.text-*-emphasis` for a badge with the matching `.bg-*-subtle`: elsewhere it is dark on dark in the dark themes. |
| `--dlux-btn-outline-bg` | Fill of the outline buttons. Defaults to a translucent white; a dark theme sets a faint one. |
| `--dlux-btn-secondary-bg` | Fill of Close and Cancel (`btn-secondary`), a gradient. Light in a bright theme, a tint of `--title` in a dark one; the text on it follows. |
| `--sidebar-edge-color` | The line between the sidebar and the page, set on `:root.theme-<slug> #sidebar`. Defaults to `--sidebar-divider-color`. |
| `--dlux-table-row-deleted-text`, `--dlux-table-row-deleted-bg` | Text and fill of a soft-deleted record's row (class `row-deleted`). |
| `--dlux-profile-row-bg` | Fill of the profile page's session and sign-in method rows. Defaults to a translucent white; a dark theme sets a faint one. |
| `--bs-body-bg`, `--bs-tertiary-bg`, `--bs-secondary-bg`, `--bs-code-color` | Bootstrap's surfaces and code text. A dark theme sets all four: Bootstrap's own values are for a light page. |

Each `--on-*` colour meets WCAG AA (4.5:1) against its fill. That is usually dark
ink on a light accent and white on a deep one, and a theme may need different ink
for its two fills. Gold, for example, puts dark ink on its amber `--primal` and white
on its brown `--primal_dark`. A staff primary button paints `--primal` into
`--dlux-btn-primary-end`, which defaults to `--primal_dark`. A theme whose
`--on-primal` cannot hold AA across that gradient sets a nearer end colour. CSS that
puts text on an accent fill uses these tokens and never a literal `#fff`. A custom
theme that leaves them out gets white, the light theme's value, from
`base/css/main.css`. `test_theme_tokens` checks every shipped pair, and the
`on_accent_contrast` browser test checks the rendered controls in both shells.

An accent bright enough to carry dark ink is too faint to be text itself, so CSS
that prints the accent on a page or card uses
`color: var(--dlux-accent-text, var(--primal))`, never `color: var(--primal)`. Gold,
green and red set a deeper shade there, and `.text-primary`, links and outline
buttons follow it. A dark custom theme sets the three status tokens to light shades
and the two fills to a faint white such as `rgba(255, 255, 255, 0.06)`, since its
light text is unreadable on the default ones.
The `theme_text_contrast` browser test measures every text on the main staff pages
and on the sign-in, register and password-reset pages (what is typed there included)
in every theme, and samples of what pages show only with data:
status colours, badges, outline buttons, session rows, home page tiles, page numbers.
It measures every kind of button under the pointer and after a click too.

High Contrast (Options, Accessibility) prints black on white, and white on black in a theme
that sets `color-scheme: dark` on `:root.theme-<slug>`. A dark custom theme sets it, or its
dark surfaces get black text there. Buttons and badges keep the theme's colours, and the
open or chosen entry (`.active`) and the tooltips are turned round. The `high_contrast` browser test measures
texts and icons in every shipped theme.

A page links only the active theme's stylesheet, and `components.css` before it for the
seven themes that use it. The server resolves the reader's theme (their preference, the
scope or system default, or the forced public-page theme), and `base.html` emits that one
`<link data-dlux-theme-css="<slug>">`.

- The other allowed themes are listed in an inert
  `<template id="dlux-theme-stylesheets">`.
- `window.setTheme(slug)` loads the chosen sheet beside the active one before it
  switches, so a custom theme's CSS is fetched only by readers who use it. It brings
  `components.css` too, once, when the first of the seven is chosen.
- Project CSS keyed to one theme (`:root.theme-neon .x`) applies whenever that
  theme is active.
- Script that needs another theme's rules without switching to it (a test, a
  preview) awaits `window.dluxLoadThemeStylesheet(slug)` first.

Two tokens every theme sets are for project CSS only, DjangoLux itself does not read
them: `--btn-primary-shadow` (the glow of a primary button) and `--nav-item-color`.

Each custom theme must have a stable slug, translated display name, and a static CSS
path. Each custom font must identify its family and available WOFF2 variants. Keep
assets inside the project static tree and test both LTR and RTL rendering. The exact
accepted setting shapes and defaults are listed in
[Deployment Configuration](deployment-configuration.md).

## Settings integration

The standard integration entry point is:

```python
from dlux.utils import dlux_settings

dlux_settings(globals())
```

It supplies Dlux apps, middleware, context processors, i18n defaults, Crispy Forms
defaults, and URL support. Mount `dlux.urls` at the project root. Do not copy an old
generated settings block: the helper is additive and version-aware.

It also sets the `staticfiles` storage to `dlux.static_storage.VersionedStaticFilesStorage`
when the project uses Django's default `StaticFilesStorage` (or sets no `STORAGES`),
keeping the project's other storages and options. Its `{% static %}` URLs carry
`?v=<DjangoLux version>-<project version>` (the project version from
`release-manifest.json`; in DEBUG also the source file's modification time). Generated
stacks serve `/static/` as immutable for a year, so a project file reaches browsers
only through a new URL, which every DjangoLux update or project release gives.
`collectstatic` ends with a note in `STATIC_ROOT`, `.dlux-release`, of the release its
files are of. While a release is being switched, web can answer before its files are
collected; until it finds its own release in that note, the URLs end in `-early`, so no
browser keeps an earlier file under the new address. A `staticfiles` backend of the
project's own leaves no such note, and its URLs stay as they are.
A project that sets another `staticfiles` backend keeps it, and
`DLUX_VERSIONED_STATIC = False` (before calling `dlux_settings`) turns the swap off.

It makes every `django_redis` cache fail fast: the backend becomes
`dlux.resilient_cache.FailFastRedisCache`, the socket timeouts are capped, and
`CacheOutageMiddleware` goes just before the session middleware. Sessions kept in
such a cache with `django.contrib.sessions.backends.cache` move to
`dlux.cache_sessions` (same data and keys, plus a copy in the database), so a cache
outage answers 503 instead of signing users out, and an emptied cache signs nobody out. This overrides timeouts and the session engine the
settings file declares, because generated settings files are never regenerated;
`DLUX_CACHE_FAIL_FAST = False` keeps the cache and the engine exactly as written.
See [Cache outages](deployment-configuration.md#cache-outages).

It gives every PostgreSQL connection a `connect_timeout` and TCP keepalives, and
puts `DatabaseOutageMiddleware` just outside the session middleware, so a database
that is down, full or read-only answers 503 instead of a 500 or a hung request.
`DLUX_DB_FAIL_FAST = False` turns this off. See
[Database outages](deployment-configuration.md#database-outages).

To add a first-class DjangoLux setting, follow
[Adding a System Setting](adding-system-settings.md); it must participate in the
schema, normalization, forms, import/export, and tests.

## Reports and activity

Set report exclusions under `DLUX_CONFIG['reports']`. A model can also declare
`dlux_report = False`. Use the public `log_activity(...)` API for project actions
that should appear in user-facing reports; it observes the active logging policy and
request scope. See [UI Integration](ui-integration.md#activity-logging).

## Related references

- [Translations](translation-guide.md)
- [UI Integration](ui-integration.md)
- [Template Customization](template-customization.md)
- [Developer Guide](developer-guide.md)
