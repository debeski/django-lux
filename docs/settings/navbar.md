# Navbar

A trail above the page that shows where you are, or where you have been.
Step 8 of [System Settings](../system-configuration.md).

![The Navbar step of System Settings](../images/settings-navbar.webp)

| Setting | Default | What it does |
|---|---|---|
| **Enable Navbar** `navbar_enabled` | off | Shows the trail above the content for signed-in people. Off greys out everything below. |
| **Default Navbar Style** `navbar_default_mode` | Hierarchy | *Hierarchy* follows the tree you build below. *History* shows the pages recently opened in this browser session. |
| **Allow User Navbar Style Override** `navbar_allow_user_mode_override` | on | People choose between the two in Options. |

## The hierarchy builder

Stored in `navbar_config`.

- **Navigation Root**: where every trail begins. *Default Root* is a neutral word, *Configured Homepage* is the home page, under *Specific Page* you choose a page of the project; pages of a single record and form pages are not offered. It does not change the tree.
- **Available Routes**: the pages of the project. **Search Route Labels** finds one; **Show system items** and **Show uncertain entries** work as in the [sidebar builder](sidebar.md#the-menu-builder). "Needs an id" marks a page of a single record: it appears in the trail and cannot be clicked.
- **Hierarchy Tree**: click a page in **Available Routes** to add it below the selected node, or at the top when none is selected. **Add Group** adds a word that only groups, in the same place. **Up** and **Down** move the selected node among its neighbours, **Move To Root** takes it to the top level, and **Remove** deletes it with everything below it.
- Select a node, and a small panel opens beside it: its name in each language, and an **Optional URL**, meant for groups. Leave it empty for a word that is not a link.
