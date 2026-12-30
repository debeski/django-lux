# Template and Form Customization

Project template extensions belong under `templates/dlux/includes/`:

- `custom_head.html` for additional head markup;
- `custom_scripts.html` for project scripts; and
- `custom_footer.html` for the global footer content.

A phone can put the site on its home screen: `dlux/base.html` links a
web manifest, a touch icon and a `theme-color`. The name comes from System Settings in the
page's language, the icons from the icon there or the logo, whichever is large enough (at
least 180 pixels on its short side is best). A vector logo from the project's static files is
linked as it is, without a touch icon. A `<link rel="manifest">`, `apple-touch-icon` or
`theme-color` in `custom_head.html` takes the place of DjangoLux's own. There is no service
worker, so the site still needs its connection.

`dlux/public_base.html` has the bar colour alone, because the manifest and the icons are under
`/sys/`, which some projects open to their staff only. Where visitors may reach
`/sys/api/home-screen/`, a public page links them with

```django
{% load dlux_tags %}
{% block home_screen %}{% dlux_home_screen colour=dlux_public.theme.color %}{% endblock %}
```

These are extension points, not replacements for `dlux/base.html` assets. Avoid
duplicating the DjangoLux form asset partials: `dlux/base.html` loads them once
for dynamic-modal forms.

Bootstrap and the form-field scripts (`dlux/forms/assets_scripts.html`: ScanLink, and
the file widget and asset picker on a page that shows such a field) load without
`defer`, just before `{% block scripts %}`, so a project script there can use
`bootstrap` as it loads. The script
that [shows a save on the page](ui-integration.md#showing-a-save-on-the-page) loads
before them, straight after the content. Every other DjangoLux script is `defer` and
runs in document order once the page is parsed, after every non-deferred script. Project
scripts that use a `Dlux*` global run their code from `DOMContentLoaded`.

The date picker, file fields, lookups and the row menu load only with a page that shows
one; settings editors, the guided tour and PDF.js load on demand
([On-demand assets](ui-integration.md#on-demand-assets)). For a date field, give the
input the class `dlux-datepicker`, and call `window.initDluxDatepickers(root)` for one
that a script adds. A script that builds its own `new Datepicker(...)` waits for
`DluxAssets.load('dates')`, called from `DOMContentLoaded`.

## Page bases

Use `dlux/form_base.html` for a full-page form and `dlux/list_base.html` for a
list/filter surface. Both extend `dlux/base.html` and load the supported assets.

For a submit rail outside a form, use the opt-in `form_content` and `form_footer`
blocks and associate footer buttons through the HTML `form` attribute:

```django
{% extends "dlux/form_base.html" %}

{% block form_content %}
<form id="invoice-form" method="post">
    {% csrf_token %}
    {% crispy form %}
</form>
{% endblock %}

{% block form_footer %}
<footer class="dlux-form-footer">
    <button type="submit" form="invoice-form" class="dlux-form-action dlux-form-action-primary">Save</button>
</footer>
{% endblock %}
```

The footer is page-local at desktop width and returns to normal flow below 768px.
Existing templates that override `content` remain compatible.

Form actions (`dlux-form-actions` holding `dlux-form-action` buttons) are the
icon-only submit and cancel controls of the dynamic modal's form footer, Sections
and Reports. Put the icon in `dlux-form-action-icon` and the label in `aria-label`,
`title` and a `visually-hidden` span. They share the `.btn` surface: the
`--dlux-btn-radius` radius, its height and weight, and the `--dlux-btn-shadow`
shadows. Every colour comes from the active theme:

| Class | Look |
| --- | --- |
| `dlux-form-action-primary` | The theme's accent fill, the same gradient as `.btn-primary`, with `--on-primal` ink. |
| `dlux-form-action-neutral` | The theme's quiet surface (`--hbody`) with `--title` ink. Use it for cancel and reset. |

Form action cards (`dlux-form-cards` holding `dlux-form-card` buttons or links) are
the larger choice of submit paths a document form offers, such as save, save and
add another, or save a copy. Each card carries an icon badge (`dlux-form-card-icon`)
and a `dlux-form-card-copy` block with a `dlux-form-card-title` and an optional
`dlux-form-card-meta` line. The card surface is the theme's quiet surface with
`--title` ink, and the badge marks its role:

| Class | Icon badge |
| --- | --- |
| `dlux-form-card-primary` | The theme's accent fill with `--on-primal` ink. |
| `dlux-form-card-secondary` | An accent tint with accent-toned ink. |
| `dlux-form-card-neutral` | A neutral tint with `--title` ink. |

A document form's own fields take the `dlux-document-form` class on the form, with
`dlux-checkbox-field` on a boxed checkbox. Its colours come from
`--dlux-document-form-surface`, `-border`, `-border-strong`, `-focus-ring` and
`-muted`, which a theme may set on `.dlux-document-form`.

Theme stylesheets do not restyle form actions or card buttons. A theme that
recolours icons globally excludes `.dlux-form-action .bi` and
`.dlux-form-card-icon .bi`, as it does `.btn-primary .bi`.

Place page-specific Bootstrap modals in `dlux/base.html`'s `page_modals` block,
preserving `{{ block.super }}`. It renders directly under `body`, outside content
containers whose containment, transforms or stacking contexts can trap a modal
below Bootstrap's backdrop. Backup Details uses this block while retaining the
backup page's layout containment and inner scrolling.

### Pages for visitors that load less

The sign-in, sign-up, emailed-code, password-reset and policy pages extend
`dlux/base.html` and fill its `light_page` block with any text. A visitor's page then
has the theme, the language, Bootstrap, the form guards, the password helpers and the
project includes (`custom_head.html`, `custom_scripts.html`, `custom_footer.html`), but
not the titlebar, sidebar, tables, ribbon, right-click menu, dynamic modal, date picker
and form widgets, neither their files nor their markup. A signed-in person always gets
the whole page.

A project script in `custom_scripts.html` also runs on these pages, so it checks that
a DjangoLux global it needs is there. A project page that extends
`registration/public_auth_base.html` and uses one of those parts leaves the block empty:

```django
{% block light_page %}{% endblock %}
```

## Static files

Reference project scripts and stylesheets with plain `{% static %}`: through
`dlux_settings()`, their URLs carry the release in `?v=` and change with every
DjangoLux update or project release, so browsers never keep an old copy from the
year-long `/static/` cache ([Settings integration](project-configuration.md#settings-integration)).
`{% dlux_static %}` adds the same `v` where a project keeps another static storage.

## Entrance animation

An index page can fade in as it loads, the way Options does. `data-dlux-reveal`
fades one element up; `data-dlux-reveal-group` fades a container's children up
one after another, `--dlux-reveal-step` apart (70ms), up to the 13th child, after
`--dlux-reveal-start` (0). Set the two properties on the group in the page's
stylesheet:

```django
<h2 class="page-title" data-dlux-reveal>Dashboard</h2>
<div class="row g-3 dashboard-cards" data-dlux-reveal-group>
    {% for card in cards %}<div class="col-md-4">…</div>{% endfor %}
</div>
```

```css
.dashboard-cards { --dlux-reveal-start: 120ms; }
```

It is CSS only (`dlux/base/css/main.css`), so content never waits on a script,
and it plays once per page load: an element moved afterwards (a reordered card,
a tab switch) does not fade in again. It is off under `prefers-reduced-motion`
and in settings previews. When the entrance ends, its animation is removed, so an
animation of your own on the same element would start at that moment. Put such an
animation on a class you add when it should play, as the Options tabs do for
their switch fade.

## Forms and filters

Use `DluxFileInput` or `AssetPickerField` for files, not a raw file input. The
shared base already wires the file, scan-link, double-submit, and form styles.
For a ForeignKey with more rows than a dropdown should hold, use a
[search-and-add field](ui-integration.md#search-and-add-fields). For filters, see
[UI Integration](ui-integration.md#tables-filters-and-row-actions).

If a page must combine list and form behavior, extend one base and include only
the complementary asset partial it genuinely needs. Use `{% include_once %}` when
a reusable partial may be included from multiple paths.

Password inputs need a preceding username autocomplete field in the DOM to
prevent browsers from filling unrelated titlebar controls with saved credentials.

## Public Page And Layout Behavior

Anonymous public page presentation is configured in System Settings: its theme,
title, description, sidebar, and titlebar are category-owned controls beneath the
public-homepage configuration. Both public shells read those settings. Do not
hand-code a third public page chrome.

| Shell | Use it for | What it carries |
| --- | --- | --- |
| `dlux/base.html`, public mode | The public homepage and any public page that needs the sidebar, the titlebar's controls, the dynamic modal or other DjangoLux scripts. | The full DjangoLux runtime: client settings, URL map, strings and nonce-carrying scripts. It needs a `script-src` with the request nonce; `style-src 'self'` is enough. |
| `dlux/public_base.html` | Citizen-facing project pages such as catalogues, notices and public forms, served under a strict policy (`script-src 'self'; style-src 'self'`). | Markup and stylesheets only, plus one small script when the page has [header links](#header-links). No configuration, URL map, preferences, strings or staff scripts, and nothing inline, so it renders the same for every visitor, signed in or not. |

`dlux/public_base.html` follows the public page settings:

- **Title and description:** the public title fills `<title>` (falling back to the
  system name) and the brand. The public description fills `<meta name="description">`.
- **Theme:** the public theme, or the system default theme when none is set. The
  `<html>` element carries `theme-<slug>` and that theme's stylesheet is linked.
- **Titlebar:** the default header, logo plus public title linking to the public
  page, shows only when **Show titlebar** is on for the public page. The shell has
  no sidebar, so a public page that must show it extends `dlux/base.html`.
- **Identity:** the logo and favicon. The footer is `dlux/system/footer.html`, so it
  follows Identity → Footer.
- **Font:** the current language's default font from the registry, linked from
  `/fonts/<slug>.css`, whose `@font-face` rules point at the font files' versioned
  static URLs (`…woff2?v=<release>`). Visitor preferences (theme, font) never apply.
- **Accent fills:** Bootstrap's primary fills take the theme accent (`.btn-primary`,
  active `.nav-pills` links, active pagination, active `.list-group` items and
  `.text-bg-primary`). Their text uses the theme's on-accent tokens: `--on-primal`
  on `--primal`, and `--on-primal_dark` on the `--primal_dark` hover and pressed
  fill. A project's own accent-filled control, such as a selected filter chip, uses
  the same pair (`background: var(--primal); color: var(--on-primal);`), so it stays
  readable in every theme. Accent-coloured text uses `--dlux-accent-text` instead of
  `--primal`. See
  [Project Configuration](project-configuration.md#themes-and-fonts) for the tokens.

Its blocks are `lean_page`, `title`, `meta`, `extra_css`, `home_screen`, `header`, `nav`,
`content`, `footer` and `scripts`. Overriding `title` replaces the whole title, and an empty `home_screen` leaves
the bar colour out. A project's own scripts go
in `scripts` as same-origin files (`<script src="..." defer>`), which a strict
policy allows without a nonce:

```django
{% extends "dlux/public_base.html" %}
{% load static %}
{% block extra_css %}<link rel="stylesheet" href="{% static 'catalog/css/public.css' %}">{% endblock %}
{% block content %}...{% endblock %}
{% block scripts %}<script src="{% static 'catalog/js/public.js' %}" defer></script>{% endblock %}
```

The shell does not decide who may see a page: the project's view does. The public
page's **Enabled** switch governs DjangoLux's own public homepage route only.

### A public page without Bootstrap

Bootstrap and its icons are most of what a small public page downloads. A page that brings its
own styles leaves both out with any text in the `lean_page` block, best in the project's own
public base page:

```django
{% block lean_page %}yes{% endblock %}
```

- The header with its links and menu button, the [public modal](#public-modal), the footer and
  the skip link look and work the same. `container`, `visually-hidden`,
  `visually-hidden-focusable` and `spinner-border` stay.
- Every other Bootstrap class (`btn`, `row`, `form-control`, `d-flex`) and every `bi` icon has no
  effect. Text keeps the theme's colours and font, and the browser's own sizes and margins.
- A few icons: draw them as SVG files, or link `bootstrap/bootstrap-icons.css` in `extra_css`.
- The shared component rules of a large theme are left out too, as they dress Bootstrap's classes.
  The theme's own stylesheet, with its colours, stays.

### Header links

The default header takes a project's links in the `nav` block. Put it in the project's
own public base page, so every public page has them:

```django
{% block nav %}
  {% with page=request.resolver_match.view_name %}
  <a href="{% url 'catalogue:list' %}"{% if page == 'catalogue:list' %} aria-current="page"{% endif %}>{{ DLUX_STRINGS.catalogue_title }}</a>
  <a href="{% url 'catalogue:contact' %}"{% if page == 'catalogue:contact' %} aria-current="page"{% endif %}>{{ DLUX_STRINGS.catalogue_contact }}</a>
  {% endwith %}
  <a class="btn btn-primary" href="{% url 'catalogue:apply' %}">{{ DLUX_STRINGS.catalogue_apply }}</a>
{% endblock %}
```

- **What goes in:** links and buttons, one after the other. DjangoLux adds the `<nav>`,
  the menu button and their labels in the visitor's language. Mark the link of the
  current page with `aria-current="page"`: it is underlined. An element with the class
  `btn` keeps its Bootstrap look, and a project's own class wins over DjangoLux's styles.
- **Row or menu:** the links stand in a row while they fit beside the site's name on one
  line. When they do not, they go behind a menu button. It is measured, not tied to a
  screen width, and measured again when the room, the name or a link changes and after the
  fonts load.
- **Menu:** it opens over the page, across a phone's screen and as a card under the button
  from 576px. The button, Escape, a tap elsewhere, a chosen link and leaving it with the
  Tab key close it. A button chosen with the keyboard leaves the focus on the menu button,
  also when a dialog it opened closes again. A link in it marked `data-dlux-public-modal` opens the
  [public modal](#public-modal), which gives the focus back to the menu button.
- **Titlebar:** the links are part of the default header, so they show only when
  **Show titlebar** is on for the public page. A page that overrides `header` has no
  `nav` block.
- **Without JavaScript:** every link shows, on as many lines as it takes.
- **Policy:** the script is the same-origin file `dlux/public/js/public_nav.js`, right before
  the header and not deferred, so the header has its final form before it is first
  painted. A page whose `nav` block is empty, or only whitespace, gets neither the menu
  nor the script.

### Public modal

A page on `dlux/public_base.html` can open its items in a modal over the list
instead of on their own page, so a visitor keeps their place and filters. The staff
dynamic modal needs `dlux/base.html`; this one needs only the public shell and runs
under the same `script-src 'self'; style-src 'self'` policy.

1. Include `dlux/public/modal.html` once in the `scripts` block of the list page **and
   of the item page**. It adds a native `<dialog>` with its close and loading labels
   rendered in the visitor's language, and the deferred same-origin script
   `dlux/public/js/public_modal.js`. The item page needs it for Back after a reload.
   Include it in the project's public error pages too (such as 404) when an item's
   address can answer with one.
2. Mark each link that should open in the modal with `data-dlux-public-modal`. It
   stays a plain link, so it still works without JavaScript and for crawlers.
3. Mark the item page's content with `data-dlux-public-modal-body`, and optionally its
   heading with `data-dlux-public-modal-title`. The same view serves the full page
   and the modal.

```django
{# catalogue/list.html #}
{% block content %}
  <a href="{% url 'catalogue:service' service.slug %}" data-dlux-public-modal>{{ service.name }}</a>
{% endblock %}
{% block scripts %}{% include "dlux/public/modal.html" %}{% endblock %}

{# catalogue/service.html #}
{% block content %}
  <article data-dlux-public-modal-body>
    <h1 data-dlux-public-modal-title>{{ service.name }}</h1>
    ...
  </article>
{% endblock %}
{% block scripts %}{% include "dlux/public/modal.html" %}{% endblock %}
```

How it behaves:

- **Opening:** a marked same-origin link fetches its page (a plain GET with the
  visitor's cookies, `Accept: text/html`), parses it with `DOMParser`, and shows the
  marked fragment. The heading comes from `data-dlux-public-modal-title`, else the
  fragment's first `<h1>`, else the page's `<title>`; it moves into the modal's
  header and is focused, so screen readers announce it.
- **Address bar:** opening pushes the item's URL, so the link can be shared and
  bookmarked. Back closes the modal, Forward reopens it, and a direct visit renders
  the full page. Marked links inside the modal open in the same modal, each as a new
  history entry; closing goes back past all of them to the list. Back while an item is
  loading closes the modal, or returns to the item before. A reload shows the
  item's full page, and Back from there loads the list where the visitor left it. A `#section` link inside the
  fragment scrolls the modal and adds no history entry; a marked link that ends in
  `#section` opens the item at that section.
- **Closing:** the close button, Escape, or a click on the backdrop. Focus returns to
  the link that opened it. While it is open the page behind cannot be reached, and the
  item's text can be scrolled with the keyboard.
- **Fallback:** a modified click (new tab, new window), a link to another origin, a
  connection that breaks three times in a row, a non-HTML answer, an error page, a download (`Content-Disposition: attachment`), or a
  page without the fragment or without the include all navigate normally. Leave a
  download link inside an item unmarked, or give it the `download` attribute: a marked
  one loads the open item again, and what was typed in its form is lost. Browsers without `<dialog>`, `fetch` or `DOMParser` get plain links.
- **Fetched markup:** scripts, `<style>`, `<link>`, `<meta>`, `<base>`, `<noscript>`,
  `<template>`, `<embed>`, SVG `<animate>` and `<set>`, a frame's `srcdoc`, inline `style`
  attributes, event handlers and `javascript:` URLs are dropped before the fragment is
  shown. Of an `<object>` only the content inside it stays, such as a download link. The
  fragment is under the list page's policy. Nothing in the fragment runs, so a fragment that needs its own
  script is not a fit for the modal. The item page is served under the same policy,
  so it carries no inline style either: the browser parses fetched markup under the
  list page's policy and reports any `style=""` it meets, as it would on the item
  page itself.
- **Ids:** an `id` in the fragment that the page behind also uses (a filter form with the
  same field, for example) gets the prefix `dlux-public-modal-`, and the labels, `aria-*`
  references, popover buttons, `url(#…)` values and `#` links in the fragment follow it.
  The names of image maps, `<details>` and radio buttons outside a form get the prefix
  too, because the browser groups them across the whole page. Other field names stay.
- **Printing:** with the modal open, the item prints whole and without the list.
- **Forms:** a form inside the modal submits as a full page, like any form on the
  item page; rate limits such as `public_form_limit` apply unchanged. Unmarked links
  navigate the whole page.
- **Width:** **Public modal size** in the public page settings (`compact`,
  `standard` or `wide`). From 1200px the modal takes the staff dynamic modal's widths
  (800px, 1140px, up to 1480px); from 576px it is a centred sheet; on phones it fills
  the screen and the page behind is transparent.
- **Look:** the public theme's tokens (`--body`, `--title`, `--hbody`, `--htitle`,
  `--primal`) and logical properties, so it follows the theme and mirrors in RTL.

Each open is a GET to the item's view, so a project that rate-limits GETs counts it.
Fetch Metadata sees a same-origin `cors`-mode request (`Sec-Fetch-Site: same-origin`,
`Sec-Fetch-Mode: cors`, `Sec-Fetch-Dest: empty`); a resource-isolation policy that
admits only navigations must allow that for the item views, and a list page with its
own content policy must allow `connect-src 'self'`.

Use logical CSS properties and DjangoLux classes so layout mirrors in RTL. In
particular, do not position title actions, back links, or rails with physical
left/right assumptions. See [Translations](translation-guide.md) for validation.

Component templates require no theme-specific markup. Mono, for example, supplies
its column-builder control surfaces in `mono.css`, including hover and
keyboard-focus states. Disclosure controls retain link styling without a rounded
button border.

On a touch screen (`@media (pointer: coarse)`) `.glass-input`, the small Bootstrap
fields, filter fields and the titlebar search are at least 16px, because Safari on
iPhone zooms the page into a smaller field and stays zoomed. A project field with its
own smaller size needs the same rule.

A full-screen height sets `100vh` and then `100dvh`: on a phone `100vh` reaches under the
browser's address bar, and `100dvh` is the part that shows.

## Assisted entry

Independent aids for data entry, each a user preference:

| Preference | Default | Behaviour |
| --- | --- | --- |
| `autofill_from_related` | on | Choosing a ForeignKey copies that record's matching-named fields into the form. Reacts only to a deliberate selection. |
| `sticky_forms` | off | A new form starts pre-filled from the last record the user created. Off by default because it changes a form nobody touched. |
| `second_label_suggestions` | on | Offers the text of a field [in the site's other language](second-labels.md#suggestions). |

No feature gates another. Only sticky forms gets an inline switch, on the
forms that support it; filling from a related record reacts to a deliberate
selection and is configured from Options alone. Turning sticky off clears the
remembered record id.

The cookie-based `enable_prefill` switch is removed (see
[Deprecation Countdown](deprecation-countdown.md#removed-in-v180)); read the
preference through the helpers below instead.

### How a form opts in

A form advertises what it supports:

- **Fill from related** — FK selects carrying `data-autofill-source`, which
  `resolve_form_class_for_model` adds automatically.
- **Sticky forms** — `data-model-name` + `data-app-label` on the `<form>`. The
  dynamic modal emits them on **create** forms only, since pre-filling an existing
  record from a different one would be data loss. A project rendering its own form
  templates must emit them itself for sticky forms to apply there; the attributed
  `<form>` may be the root element the modal inserts.

Forms that support sticky forms get a thin `dlux-assist-bar` at the top, with the
switch at its end. That switch is the shared `dlux-settings-toggle-field` control
— `helpers/toggle/css/main.css` (loaded on every page) and the themes style it by
those exact class names, so JS building it must use them and `type="checkbox"`, or
it renders as a bare browser checkbox. With the [entry clipboard](entry-clipboard.md)
enabled, its popover button shares this row.

### Server-side sticky prefill

Sticky prefill is a **server-side** concern when the initial data has to be in
the form before it renders, so dlux owns the gate rather than a cookie:

```python
from dlux.utils import sticky_forms_enabled, sticky_form_initial

# either read the gate directly...
if request.method == 'GET' and sticky_forms_enabled(request):
    ...

# ...or let dlux build the initial dict
initial = sticky_form_initial(request, Contract, {
    'category': 'category',
    'number': lambda last: increment_number(last.number),
})
form = ContractForm(initial=initial, request=request)
```

`sticky_form_initial(request, model, fields, *, order_by='-pk', transform=None)`
maps each form field to a model attribute name or a callable taking the last
record — the first row of the model's default manager in `order_by` order.
`transform(initial, last)` can post-process the whole dict. It returns `{}` when
the preference is off, on a POST, or when the model has no rows, so a call site
never has to branch.

A form that calculates its own sticky initial values must set
`dlux_sticky_server = True` on the form class. The shared dynamic-modal form then
emits `data-sticky-server` alongside `data-app-label`/`data-model-name`;
handwritten templates must emit it themselves. This preserves server
transformations such as an incremented reference number and bound validation
input, instead of copying the old number back from the last-entry API: Dlux skips
its own client-side fill on such a form. Keep the declaration even when sticky
entry is switched off or the form is bound after a validation error — the server
owns both the blank defaults and submitted values.

Flipping the switch on a `data-sticky-server` form saves the preference and then
reloads, since only a reload can apply or undo work that happened before render;
Save and add more reopens a fresh GET form.
