# Bottom Bar

A bar of links at the bottom of the screen on phones: whether there is one, what stands on it,
and whether the sidebar gives way. Step 8 of [System Settings](../system-configuration.md).
What people see, and what a project can do with it, is in [The Bottom Bar](../bottom-bar.md).

![The Bottom Bar step of System Settings](../images/settings-bottom-bar.webp)

| Setting | Default | What it does |
|---|---|---|
| **Show The Bottom Bar** `bottom_bar_enabled` | off | Shows the bar to signed-in people on screens below 768 pixels. Off greys out everything below. Leave it off while the project draws a bar of its own, or there are two. |
| **Sidebar On Phones** `bottom_bar_mode` | Keep it | *Keep it*: the bar stands beside the sidebar and its button. *Replace it*: both are gone below 768 pixels, and every page of the sidebar that is not on the bar is under **More**. |
| **Entries** `bottom_bar_source` | Follow the sidebar | *Follow the sidebar*: its first pages in its order, folders opened, and a person's own order counts. *A list of its own* opens the editor below. |
| **Places** `bottom_bar_places` | 5 | How many links stand side by side: 4, 5 or 6. When there is more to show, the last place is **More**. |

**The bar** below the settings shows how it looks for somebody who may open every page, and
follows each change. Other people see fewer entries, and the entries after a missing one move up.

## The list of its own

- **Start from the sidebar** puts the first pages of the sidebar in the place of the list, as
  many as there are places, with the names and icons they have there.
- **Available Entries**: press a page to add it, or drag it to its place. Each page is on the list
  once, and the list holds 12 at most. **Show system items** and **Show uncertain entries** work as in the
  [sidebar builder](sidebar.md#the-menu-builder). Folders and plain addresses cannot stand on the bar.
- **Entries of the bar**: drag an entry by its grip into order, or move it with the arrow keys,
  Home and End ([Tree Builder](../tree-builder.md#what-a-person-can-do)). **In More** marks the ones that find no place.
  **Not shown** marks one whose page is gone or in no menu.
- Press an entry for its panel: a **Label** for each language, best one short word, and an **Icon**.
  Left empty, the page's own translated name and icon show. **Remove** takes it off the bar.

People see only the entries whose pages they may open. Somebody who may open none of them has no
bar and keeps the sidebar. The list stays stored while the bar follows the sidebar or is off.
