# Navbar

A trail above the page that shows where you are, or where you have been.
Step 9 of [System Settings](../system-configuration.md).

![The Navbar step of System Settings](../images/settings-navbar.webp)

| Setting | Default | What it does |
|---|---|---|
| **Enable Navbar** `navbar_enabled` | off | Shows the trail above the content for signed-in people. Off greys out everything below. |
| **Default Navbar Style** `navbar_default_mode` | Hierarchy | *Hierarchy* follows the tree you build below. *History* shows the pages recently opened in this browser session. |
| **Allow User Navbar Style Override** `navbar_allow_user_mode_override` | on | People choose between the two in Preferences. |

## The hierarchy builder

Stored in `navbar_config`.

- **Navigation Root**: where every trail begins. *Default Root* is a neutral word, *Configured Homepage* is the home page, under *Specific Page* you choose a page of the project; pages of a single record and form pages are not offered. It does not change the tree.
- **Available Routes**: the pages of the project. Press one to add it, or drag it to its place. **Search Route Labels** finds one; **Show system items** and **Show uncertain entries** work as in the [sidebar builder](sidebar.md#the-menu-builder). A check marks a page that is in the tree; it can be added again, and each copy is an entry of its own. "Needs an id" marks a page of a single record: it appears in the trail and cannot be clicked.
- **Hierarchy Tree**: up to seven levels. Pages you add go to the end of the entry you chose last, side by side; the line above **Available Routes** names it and leads back to the top level. **Add Group** adds a word that only groups, in the same place; pressed again, it puts the next one beside it while the first is empty.
- **Moving**: drag an entry by its grip, before or after another one or onto **Inside** to put it into a page. The arrow keys, Home, End, Page Up and Page Down move it too, and Ctrl with the left or right arrow changes its level ([Tree Builder](../tree-builder.md#what-a-person-can-do)).
- Press an entry, and a small panel opens beside it: its name in each language, and an **Optional URL**, meant for groups. Leave it empty for a word that is not a link. Without a name in the reader's language, a page shows its own translated name; a page that has none, and a group, show the name typed for another language. The buttons move the entry up, down, in and out; **Move To Root** takes it to the top level, and **Remove** deletes it with everything in it.
