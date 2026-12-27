# Sidebar

The menu at the side: what is in it, for whom, and how it behaves.
Step 7 of [System Settings](../system-configuration.md).

![The Sidebar step of System Settings](../images/settings-sidebar.webp)

| Setting | Default | What it does |
|---|---|---|
| **Enable Sidebar** `sidebar_enabled` | on | Off removes the menu and the page takes its place. People then need links, dashboards or search to get around. Everything below is greyed out. |
| **Show the sidebar to** `sidebar_audience` | Everyone | *Everyone*, or *Staff only*: standard users then work without it. It hides the menu, not the pages; each page checks its own permission. |
| **Sidebar accent edge** `sidebar_accent_edge` | off | A line in the theme's colour between the menu and the page. |
| **Sidebar toggle icon** `sidebar_toggle_icon` | `bi-list` | The icon of the button that opens and closes the menu, from the icon picker. Locked while the menu is always expanded. |
| **Enable sidebar toolbar** `sidebar_enable_toolbar` | on | The small bar at the foot of the menu with the theme picker, density, reorder and sections buttons. Greyed out when none of them is in use. Without the bar, the theme picker moves to the titlebar. |
| **Enable sidebar reorder** `sidebar_enable_reorder` | on | People can put the entries in their own order, with the arrows button in the toolbar: by mouse, by finger or with the arrow keys. It changes only their view. Needs the toolbar. |
| **Show Sections Manager Shortcut** `sidebar_show_sections_manager` | on | A toolbar button to the page that manages sections, when the project has any. The page stays reachable either way. |
| **Show Sidebar Icons** `sidebar_show_icons` | on | Icons beside entries and folders while the menu is open. Without them, *Icons Only* below becomes *Hide Completely*. |
| **Show Notification Badges In Sidebar** `sidebar_show_notification_badges` | on | The number of unread notifications beside the entry they are about, and on its folder. Needs [notifications](notifications.md) on. |
| **Sidebar Density** `sidebar_density` | Balanced | *Dense*, *Balanced* or *Roomy* rows. |
| **Allow User Sidebar Density Override** `sidebar_allow_user_density` | on | People choose their own density. |
| **Desktop Collapse Mode** `sidebar_collapse_mode` | Icons Only | What closing the menu does on a large screen: *Icons Only* keeps a narrow strip, *Hide Completely* removes it, *Always Expanded* does not let it close. |

## The menu builder

Two lists side by side, stored in `sidebar_config`.

- **Available Entries**: the pages DjangoLux found in the project. Search them, select one and press **Add**, or use **Add All**.
  - **Show system items** adds DjangoLux's own pages.
  - **Show form pages** adds pages that open a form.
  - **Show uncertain entries** adds addresses that may not be full pages. Open one before you add it.
- **Selected Sidebar**: the menu itself. Drag entries into order and into folders. **Add Group** makes a folder (an empty one is not saved), **Remove** takes the selected entry out, and **Remove All** starts again. An entry marked **Not shown** is left out of the menu: its address is not a page, or no longer exists.
- Select an entry or a folder, and a small panel opens beside it.
  - **Label**: a name for each language. Leave a language empty to use the translated name of the page.
  - **Icon**: from the icon picker. A new folder starts with a folder icon.
  - **Duplicate** copies an entry (a copied folder starts empty), and **Move To Root** takes an entry out of its folder.

People see only the entries whose pages they may open.

## Who sees the menu

The sidebar is permission-aware: a page does not open merely because it appears in the tree. Personal reordering is a layer on top of the saved menu: it decides positions only, and icons and names always come from here.

While the sidebar is on, **Show the sidebar to** (`sidebar_config.audience`, in
step 7, **Sidebar**) chooses who sees it: `everyone` (the default) or `staff`, which
draws it only for staff and superusers. For everyone else the page renders as if
the sidebar were switched off: no sidebar, no sidebar toolbar, no Sidebar Density
card on Options or in global search, and the main layout expands. Public page
visitors count as everyone else. The audience hides navigation only: every page
still checks its own permission, and users without the sidebar reach their pages
through links, dashboards and search.

## The toggle icon

`toggle_icon` (in `sidebar_config`) is the glyph on the titlebar's sidebar-toggle
button. It is set in step 7 (**Sidebar**) with the same searchable icon picker used
for sidebar entry icons, and defaults to `bi-list`.

The picker is disabled while the sidebar is off, and while `collapse_mode` is
`locked_expanded`: that mode hides the toggle on desktop (it still renders below
1100px).

Any class from the bundled Bootstrap Icons font is accepted. Because the value is
rendered straight into a `class` attribute, the normalizer requires a plain `bi-*`
token (lowercase, no spaces, at most 64 characters) and falls back to the default
for anything else, so a hand-edited or imported `sidebar_config` cannot inject
markup.

Icons listed in `SIDEBAR_TOGGLE_DIRECTIONAL_ICONS` (arrows, chevrons, sidebar
panels) point *toward* the sidebar, so the template tags them
`dlux-icon-directional`: CSS mirrors them under `[dir="rtl"]` and flips them while
the sidebar is collapsed. Symmetric glyphs render as authored.

## Imported menus

Imported navigation is validated against the live URLconf. Sidebar entries and
Navbar route nodes naming a route this project does not define are dropped on
import — from a first-launch `config.json`, an Options-page settings import, or
`dlux_settings import` — so the builders only ever show entries that can actually
render.

A menu entry's own `url` may be relative, `http(s):`, `mailto:` or `tel:`. The sidebar
and the Navbar render no link for any other scheme, `javascript:` included.

A stale Navbar node's children are kept and lifted into its place, and a stale
Navigation Root falls back to neutral. Manual Navbar nodes and sidebar entries
carrying a literal `url` are never route-checked.
