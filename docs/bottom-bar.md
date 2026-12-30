# The Bottom Bar

A row of links at the bottom of a phone's screen, below 768 pixels, beside the sidebar or in its
place. It is off by default, and nothing on a page changes while it is off.

## What a person sees

- **Places.** Four to six links side by side, each with its icon above its name. The entry of the
  open page is marked. Pages that [switch in place](developer-guide.md#in-place-navigation) do so
  from the bar too.
- **More** is the last place when there is more to show than fits. It opens a sheet from the
  bottom with the rest. A tap beside it, its button, Escape and Back close it; it is one of the
  [phone overlays](phone-overlays.md), so nothing else is open at the same time.
- **In place of the sidebar,** the sidebar and its toggle are not there below 768 pixels. Every
  page of the sidebar that the person may open is on the bar or in More, under the name of its
  folder. Preferences
  offers the theme there although the toolbar has the switch between two themes. From 768 pixels
  on the sidebar works as always.
- **Somebody with nothing on the bar** has no bar, and keeps the sidebar and its toggle.
- **The strip of the footer** goes to the end of the page. With `DLUX_PHONE_PAGE_SCROLL = False`
  the page has no end of its own, and the strip is not shown.
- **While typing,** a browser that shortens the page for its keyboard hides the bar meanwhile.
- **Section Management** is in the [user menu](user-menu.md), not on the bar. Pages without a
  titlebar, the terms and the privacy policy, have the bar but no way to it.
- Visitors, the first setup and printed pages have no bar.

## The setting

The [Bottom Bar step](settings/bottom-bar.md) of System Settings switches it on and builds its
list. It is stored in `SystemSettings.bottom_bar_config`, and `DLUX_CONFIG['bottom_bar']` holds
until a bar is stored. A settings file or [`config.json`](system-configuration.md) may bring it too:

```json
{
  "bottom_bar_config": {
    "enabled": true,
    "mode": "beside",
    "source": "own",
    "places": 5,
    "entries": [
      {"url_name": "documents:incoming_list", "labels": {"en": "In", "ar": "الوارد"}, "icon": "bi-inbox"},
      {"url_name": "user_profile"}
    ]
  }
}
```

| Key | Default | What it does |
|---|---|---|
| `enabled` | `false` | Whether there is a bar. |
| `mode` | `beside` | `beside` keeps the sidebar as it is. `replace` puts the bar in its place. |
| `source` | `sidebar` | `sidebar` follows the sidebar's entries in their order, folders opened. `own` takes `entries`. |
| `places` | `5` | How many links fit side by side: 4, 5 or 6. |
| `entries` | `[]` | The pages of the bar's own list, by route name, 12 at most and each once. `labels` holds a short name for each language and `icon` a Bootstrap icon; without them the page's own name and icon show. |

Folders and plain addresses are no entries of the bar, and no permission is stored: who sees an
entry is the page's to say. An import drops entries whose page the project does not have or that
no menu may show. Export, the review before an import, its undo and the activity log treat the
setting like the sidebar's.

## The entries of one person

```django
{% load dlux_tags %}
{% dlux_bottom_bar as bar %}
```

The tag answers `None` for visitors, in the first setup, while the bar is off, and for a person
who may open none of its pages. Otherwise:

| Key | Holds |
|---|---|
| `bar.mode` | The stored `mode`. |
| `bar.replaces_sidebar` | True when the bar takes the place of a sidebar this person has. The sidebar and its toggle may give way only then. |
| `bar.entries` | The links in their places: `label`, `url`, `icon`, `url_name`, `active`, and the unread counts of the sidebar entry. |
| `bar.more` | What the last place opens, or `None` when everything fits. |
| `bar.more.entries` | Entries of the own list that found no place. |
| `bar.more.sidebar` | Pages of the sidebar that are not on the bar. A folder has `kind` `group`, `label`, `icon` and `items`. |
| `bar.more.active` | True when the open page is in More. |

- **Permissions.** An entry shows under the rules of the
  [sidebar](developer-guide.md#sidebar-permission-inference): the page decides, and one that asks
  for nothing it can name shows to superusers only. What a person may not open is in no part of the
  answer. Hiding a link protects nothing by itself; each page still checks its own permission.
- **The page a folder opens itself** stands first among the pages of the folder. The sidebar links it
  for everybody who sees the folder. With `replace` the bar does too, plain addresses included, and
  leaves out only a page that names its permission itself when the person lacks it. With `beside` the
  rules of the entries hold.
- **Each address once.** A second link to the same address is left out. Links of a project that lead
  through one page to different addresses, such as one for each record, all stay.
- **More** takes the last place when there are more entries than places, and with `replace` as
  soon as a page of the sidebar is not on the bar, so no page is lost on a phone.
- **The open page** marks one entry: the one with its address, else the one whose view says it
  stands for the page (`menu_active_for`), else the nearest page above it. An entry at `/` is
  active on that page only. The entries and their places are the same on every page.

The tag reads `sidebar_entries` from the template context, so it runs after the project's own
context processors. `dlux/base.html` calls it as `DLUX_BOTTOM_BAR`,
before the titlebar and the sidebar, and draws `dlux/bottom_bar/main.html` in the block
`bottom_bar`. A page that empties the block has no bar, and its sidebar and toggle stay.

## What a project says

- `dlux_exclude = ('bottom_bar',)` on a view keeps it off the bar
  ([Overriding discovery per view](developer-guide.md#overriding-discovery-per-view)). Where the
  bar replaces the sidebar, such a page of the sidebar is in More.
- `menu_active_for` on a view names the pages its entry also stands for, by route name or by
  namespace: `menu_active_for = ('mail', 'inbox:message')`.
- A page that a project's context processor takes out of `sidebar_entries` leaves the bar too,
  the own list included.
- `dlux_hidden_routes` in the template context names more pages to leave out for this request, by
  route name or by namespace. A project that switches modules off names them there, since an
  administrator may put a page on the bar that the sidebar does not have, or switch the sidebar off:

  ```python
  def shop_context(request):
      return {'dlux_hidden_routes': () if workshop_is_on() else ('workshop',)}
  ```

## A number or a dot on an entry

The entries carry the count of unread notifications about their records, on the bar as in the
sidebar (**Show Notification Badges In Sidebar** is for both). A project adds a badge of its own
where its app starts:

```python
from dlux.menu_badges import register_menu_badge

class ShopConfig(AppConfig):
    def ready(self):
        register_menu_badge('shop:orders', open_orders, text='shop_orders_wait')

def open_orders(request):
    return Order.objects.filter(open=True).count()
```

- The function returns a number, `True` for a dot, or nothing. It is asked once a page and only
  when the entry is drawn, so never for somebody who does not see the entry. One that fails is
  logged and shows nothing.
- `text` is what a screen reader says: a text or the key of one in the project's `dlux_translations`,
  with `{count}` for the number. Without it, it says "3 new" or "New".
- The badge is on the entry in the bar, in More and in the sidebar, in place of the unread count.
  A folder of the sidebar shows one number: the badges of its own page and of the pages in it, and
  their unread notifications. More has a dot while something in it has a badge.

A script that learns of a change says so. The next page brings the server's number again:

```js
window.DluxMenu.setBadge('shop:orders', 4);     // a number, true for a dot, 0 for none
window.DluxMenu.setBadge('shop:orders', 1, 'One order waits');
```

## Moving a bar of your own over

A project that draws a bar itself shows two when this one is switched on. To move:

1. Take out the project's markup, stylesheet and script of the bar, and what it did to hide the
   sidebar toggle and the footer on phones.
2. Choose its entries as [the bar's own list](settings/bottom-bar.md#the-list-of-its-own), with the
   short names for each language and the icons, or ship them in `DLUX_CONFIG['bottom_bar']`.
   A page has to be offered in menus: see
   [Overriding discovery per view](developer-guide.md#overriding-discovery-per-view). A view that
   says `sidebar_exclude = True` is in no menu; `dlux_exclude = ('sidebar', 'navbar')` keeps it
   out of those two only.
3. Conditions on a link become the permission of its page. A link that led to different pages for
   different people gets one address that sends each to theirs, with `menu_active_for` on its view
   for the pages it stands for.
4. Counts and dots become `register_menu_badge()`, and a script that refreshed them calls
   `DluxMenu.setBadge()`.
5. Distances that made room for the bar become `var(--dlux-page-bottom, 0px)`.
6. Switch the bar on in the same release. The same entries as tabs on a wide screen stay the
   project's own.

## Room on the page

The bar sets its height, `--dlux-bottom-bar`, on the root, without the safe area under it. It is
0 where there is no bar. The end of the page, bars of form buttons, notices, the floating weather, the signature and the
footer strip then keep clear of it, also with `DLUX_PHONE_PAGE_SCROLL = False`, and what gets the
focus is scrolled above it. Dialogs, the sidebar and the bar itself keep to `--dlux-safe-bottom`:
they lie over the page or carry the safe area themselves.

An element of a project that is fixed to the bottom of a page keeps clear with
`bottom: var(--dlux-page-bottom, 0px)`, which is the bar and the safe area together.
