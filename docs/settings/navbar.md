# Navbar

A trail above the page that shows where you are, or where you have been.
Step 8 of [System Settings](../system-configuration.md).

![The Navbar step of System Settings](../images/settings-navbar.webp)

| Setting | Default | What it does |
|---|---|---|
| **Enable Navbar** `navbar_enabled` | off | Shows the trail above the content for signed-in people. |
| **Default Navbar Style** `navbar_default_mode` | Hierarchy | *Hierarchy* follows the tree you build below. *History* shows the pages recently opened in this browser session. |
| **Allow User Navbar Style Override** `navbar_allow_user_mode_override` | on | People choose between the two in Options. |

## The hierarchy builder

Stored in `navbar_config`.

- **Navigation Root**: where every trail begins. *Default Root* is a neutral word, *Configured Homepage* is the home page, *Specific Page* is a page you choose. It does not change the tree.
- **Available Routes**: the pages of the project. **Search Route Labels** finds one; **Show system items** and **Show uncertain entries** work as in the [sidebar builder](sidebar.md#the-menu-builder). "Needs an id" marks a page of a single record: it appears in the trail and cannot be clicked.
- **Hierarchy Tree**: select a node and add pages below it. **Add Group** adds a word that only groups.
- **Node Inspector**: the label in each language, and for a group an **Optional URL**. Leave the address empty for a word that is not a link.
