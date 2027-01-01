# Sidebar

The menu at the side: what is in it, for whom, and how it behaves.
Step 7 of [System Settings](../system-configuration.md).

![The Sidebar step of System Settings](../images/settings-sidebar.webp)

| Setting | Default | What it does |
|---|---|---|
| **Enable Sidebar** `sidebar_enabled` | on | Off removes the menu and the page takes its place. People then need links, dashboards or search to get around. Everything below is greyed out. |
| **Show the sidebar to** `sidebar_audience` | Everyone | *Everyone*, or *Staff only*: standard users then work without it. It hides the menu, not the pages; each page checks its own permission. |
| **Sidebar accent edge** `sidebar_accent_edge` | off | A line in the theme's colour between the menu and the page. |
| **Place of the sidebar toggle** `sidebar_toggle_position` | In the titlebar | *In the titlebar*, or *On the sidebar*: a small tab at the lower end of the menu's edge. For screens from 1100 pixels; narrower ones always have the button in the titlebar. Locked while the menu is always expanded. |
| **Sidebar toggle icon** `sidebar_toggle_icon` | `bi-list` | The icon of the button that opens and closes the menu, from the icon picker. Locked while the menu is always expanded. |
| **Enable sidebar toolbar** `sidebar_enable_toolbar` | on | The small bar at the foot of the menu with the theme picker, density and reorder buttons. Greyed out when none of them is in use. Without the bar, the theme picker moves to the titlebar. |
| **Enable sidebar reorder** `sidebar_enable_reorder` | on | People can put the entries in their own order, with the arrows button in the toolbar: by mouse, by finger or with the arrow keys. It changes only their view. Needs the toolbar. |
| **Show Sidebar Icons** `sidebar_show_icons` | on | Icons beside entries and folders while the menu is open. Without them, *Icons Only* below becomes *Hide Completely*. |
| **Show Notification Badges In Sidebar** `sidebar_show_notification_badges` | on | The number of unread notifications beside the entry they are about, and on its folder. Needs [notifications](notifications.md) on. |
| **Sidebar Density** `sidebar_density` | Balanced | *Dense*, *Balanced* or *Roomy* rows. |
| **Allow User Sidebar Density Override** `sidebar_allow_user_density` | on | People choose their own density. |
| **Desktop Collapse Mode** `sidebar_collapse_mode` | Icons Only | What closing the menu does on a large screen: *Icons Only* keeps a narrow strip, *Hide Completely* removes it, *Always Expanded* does not let it close. |

## The menu builder

Two lists side by side, stored in `sidebar_config`.

- **Available Entries**: the pages DjangoLux found in the project. Press one to add it, or drag it to its place; a page in the menu is no longer offered. Press the name of a group to add it as a folder with its pages. **Add All** adds everything the list shows. Search it, or widen it:
  - **Show system items** adds DjangoLux's own pages.
  - **Show form pages** adds pages that open a form.
  - **Show uncertain entries** adds addresses that may not be full pages. Open one before you add it.
- **Selected Sidebar**: the menu itself, with folders one level deep. Pages you add go to the end of the folder you chose last, or of the menu; the line above **Available Entries** names the folder. **Add Group** makes a folder, and **Remove All** starts again. A folder marked **Empty** is not saved until it holds an entry. An entry marked **Not shown** is left out of the menu: its address is not a page, or no longer exists.
- **Moving**: drag an entry by its grip into order, into a folder or out of it; dropped on **Available Entries** it leaves the menu. The keyboard moves it too ([Tree Builder](../tree-builder.md#what-a-person-can-do)).
- Press an entry or a folder, and a small panel opens beside it.
  - **Label**: a name for each language. Leave a language empty to use the translated name of the page.
  - **Icon**: from the icon picker. A new folder starts with a folder icon.
  - The buttons move it up, down, into the folder above and out of its folder. **Move To Root** takes it to the end of the menu, **Duplicate** copies it (a copied folder starts empty), and **Remove** takes it out.

People see only the entries whose pages they may open.

## Who sees the menu

The sidebar is permission-aware: a page does not open merely because it appears in the tree. Personal reordering is a layer on top of the saved menu: it decides positions only, and icons and names always come from here.

While the sidebar is on, **Show the sidebar to** (`sidebar_config.audience`, in
step 7, **Sidebar**) chooses who sees it: `everyone` (the default) or `staff`, which
draws it only for staff and superusers. For everyone else the page renders as if
the sidebar were switched off: no sidebar, no sidebar toolbar, no Sidebar Density
card on Options or in global search, and the main layout expands. Visitors without
an account never see it. The audience hides navigation only: every page
still checks its own permission, and users without the sidebar reach their pages
through links, dashboards and search.

## The toggle

`toggle_position` (in `sidebar_config`) says where the sidebar is opened and closed on a
screen of 1100 pixels or more: `titlebar`, the button at the start of the titlebar, or
`sidebar`, a tab above the footer at the edge that faces the page. The tab

- stands at the edge of the open sidebar and of the icon rail, and at the edge of the page
  when the sidebar hides completely, on the right-hand side in a right-to-left language;
- keeps within the space beside the page's content, so it covers nothing;
- is a button: the Tab key reaches it after the sidebar, Enter and Space press it, and it
  tells a screen reader whether the sidebar is open.

With `collapse_mode` `locked_expanded` there is neither, and the setting is greyed out.
Below 1100 pixels the sidebar lies over the page, and the titlebar has the button in either
case, with the id `sidebarToggle`. Every toggle carries `data-dlux-sidebar-toggle`. A step
of a tour that points at `#sidebarToggle` shows whichever is on the screen.

### Its icon

`toggle_icon` (in `sidebar_config`) is the glyph on the titlebar's sidebar-toggle
button; the tab has an arrow of its own. It is set in step 7 (**Sidebar**) with the same searchable icon picker used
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

An entry's `id` and `url_name` are texts: a number becomes one, and an entry with a list or an
object there is dropped.

A menu entry's own `url` may be relative, `http(s):`, `mailto:` or `tel:`. The sidebar
and the Navbar render no link for any other scheme, `javascript:` included.

A stale Navbar node's children are kept and lifted into its place, and a stale
Navigation Root falls back to neutral. Manual Navbar nodes and sidebar entries
carrying a literal `url` are never route-checked.

## Personal sidebar order

The arrows button in the sidebar's toolbar turns the reorder mode on
(`sidebar_config.enable_reorder` offers it, on by default). A grip takes the place of
each icon and the links lead nowhere until the mode ends:

- **Mouse and finger:** drag the grip. An entry goes into a folder, out of it or to
  another one; a folder moves on the top level only. A drag that rests on a closed folder
  opens it, and so does its own button. Beside the grips a finger scrolls the sidebar.
- **Keyboard,** on the grip: the arrow keys, Home and End within the list, Page Up and
  Page Down to the list before or after; a closed folder opens for the entry. The new
  place is read out, or that nothing moved.
- **Site order,** a button at the end of the list, shows while the person has an order of
  their own. After a confirmation it deletes that order and loads the page again with the
  site's, emptied folders included. Without an answer within ten seconds the window says so,
  and the deletion is not sent again.
- The arrows button, Escape or a click outside the sidebar ends the mode.

Each change is saved at once in `Profile.preferences['sidebar_tree']`, one request at a time.
What still waits when the page is closed or left goes out with it. The order alone is saved:

```json
{"entries": [{"kind": "group", "id": "work", "items": [{"kind": "item", "id": "manage_users"}]},
             {"kind": "item", "id": "reports_overview"}]}
```

The preferences endpoint drops every other key and answers 400 to anything that is no such
order: a folder inside a folder, more than 1,000 entries, an id over 500 characters. `null`
returns the person to the site's order. Entries that the site gained later show in the
folder the site keeps them in. A folder whose entries were all moved elsewhere can be
filled again until the page is loaded; after that it is not drawn, as anywhere in the
sidebar. **Site order** brings it back; so does **Reset Defaults** in Preferences, together with
the person's other preferences at their defaults.
