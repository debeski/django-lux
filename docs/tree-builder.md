# Tree Builder

`DluxTreeBuilder` arranges entries in levels beside a list of what can be added. The
[Sidebar](settings/sidebar.md#the-menu-builder), [Bottom Bar](settings/bottom-bar.md#the-list-of-its-own)
and [Navbar](settings/navbar.md#the-hierarchy-builder) steps of System Settings run on it. Moving is [`DluxSortable`](ui-integration.md#sortable-lists),
the panel of an entry the [inspector shell](ui-integration.md#inspector-shell).

## What a person can do

- **Add:** press an entry in the list to add it at the end of the chosen entry, or drag it
  to its place. A line above the list names the entry that new ones go into, with a button
  back to the top level. Several entries added in a row stand side by side, and a double
  click adds one. **Add Group** right after another stands beside it while that one is
  empty; press the name of an empty group to put the next one into it. **Search** and the
  switches narrow the list.
- **Move:** drag the grip, or the whole row with the mouse. A finger drags the grip at once
  and holds the row for a moment first, so the list still scrolls. While something is
  dragged, an entry without others in it shows the place **Inside**. Dropped on the list of
  what can be added, an entry is removed.
- **Keyboard,** on the grip or the name: the arrow keys, Home and End within a level, Page
  Up and Page Down to the list before or after, Ctrl (or Command) with the arrow of the
  reading direction into the entry above, with the other arrow out one level. The new
  place is read out with the name of the entry it is in.
- **Change:** press the name for a panel with its fields and its buttons: up, down, into
  the entry above, out one level, to the top level, and remove. Escape closes the panel and
  leaves the dialog open. Enter opens it with the focus in the first field.

An entry never goes deeper than the builder stores: the place is not offered, and the
keyboard says that there are no more levels.

## Markup and script

`dlux/helpers/tree_builder.html` draws both lists; the comment at its top lists the texts and
switches it takes. The files belong to the `settings` bundle
([On-demand assets](ui-integration.md#on-demand-assets)).

```html
{% include 'dlux/helpers/tree_builder.html' with name='menu-tree' tree_title=… catalog_title=… %}
```

```js
const builder = DluxTreeBuilder.create(element, place);
builder.nodes();       // the entries as they stand
builder.load(nodes);   // show other entries; nothing is written
builder.destroy();

DluxTreeBuilder.component('[data-my-builder]', (element, { signal }) => {
  const builder = DluxTreeBuilder.create(element.querySelector('[data-tree-builder]'), place);
  return builder.destroy;
});
```

`component()` is [`DluxDom.component()`](developer-guide.md#in-place-navigation) for a builder:
it starts once `DluxSortable`, a bundle of its own that the markup brings, is on the page.
When that file cannot be loaded, the builder says so in place of its lists and the stored
value stays. For markup that has more than the builder in it,
`DluxTreeBuilder.whenReady(element, signal, start)` waits for the lists alone; what `start`
returns runs when `signal` aborts.

`element` is the box with `data-tree-builder`. The entries are your own objects, such as the
nodes of a stored JSON value: the builder puts them in order and adds no key to them. It
tells two entries with the same id apart. `place` says what they are:

| Key | Meaning |
| --- | --- |
| `nodes` | The entries at the top level |
| `inside` | The key under which an entry holds others, such as `children` |
| `levels` | How many levels there may be. With 1 there are no buttons for levels, and `one_level=True` leaves **Add Group** out of the markup |
| `most` | Optional: how many entries there may be. The text `full_text` of the markup shows when no more fit |
| `holds(node)` | Whether it may hold others |
| `topOnly(node)` | Optional: whether it stays on the top level |
| `describe(node)` | What its row shows: `label`, `icon`, `note` (small, below the name), `folder` (bold, with a place for entries while it is empty) and `marks`, a list of `{ text, help, warning, name }` |
| `badge(node)` | The small word in the head of its panel |
| `fields(node, changed)` | The [field specs](ui-integration.md#inspector-shell) of its panel; call `changed()` after a change |
| `catalog({ search, switches })` | What can be added: groups of `{ label, entries }`. An entry is `{ id, label, icon, note, used, entry }`. A group with `id` and `entry` can be added as a whole, and shows its `count` |
| `make(entry)` | A new node for an `entry` of the catalog |
| `newGroup()` | A new node for **Add Group** |
| `addAll()` | The nodes for **Add All**, when the markup has `add_all` |
| `copy(node)` | Optional: a copy, for the button **Duplicate** |
| `commit(nodes)` | Called after each change: write the value here |

Showing, choosing and searching never call `commit()`, nor does a drag that ends where it
began, so an untouched form stays unchanged.
