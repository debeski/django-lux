# Themes & Fonts

The colours, letters and corners of the whole site.
Step 5 of [System Settings](../system-configuration.md).

![The Themes & Fonts step of System Settings](../images/settings-themes-and-fonts.webp)

| Setting | Default | What it does |
|---|---|---|
| **Allow user theme override** `allow_user_theme_override` | on | People choose their own theme from the allowed ones. Off, everyone gets the default theme, or the default theme of their scope if it has one. |
| **Theme picker location** `theme_picker_location` | Sidebar toolbar | *Sidebar toolbar*: beside density and reorder; it cannot be chosen while the sidebar or its toolbar is off. *Titlebar action*: a button in the titlebar. *Options only*: no button; people change it on the Options page. Greyed out while people may not choose. With one allowed theme there is no picker; with exactly two, the button switches between them. |
| **Default Theme** `default_theme` | Light | Click the coloured circle of a card to make that theme the default for everyone who has not chosen one; this also ticks it. Rest the pointer on a circle to see the theme's name. |
| **Allowed themes** `allowed_themes` | all twelve | The tick on each card; a click beside the circle switches it. Only ticked themes are offered. If you untick the default theme, the first theme still ticked becomes the default; the last ticked theme cannot be unticked. *Light, Royal, Gold, Green* and *Red* are light palettes. *Mono, Dark, Gothic, Retro, Neon, Prism* and *Aether* are complete looks of their own. A project's own themes appear here too. |
| **Allow user font override** `allow_user_font_override` | on | People choose their own font from the allowed ones. |
| **Allowed fonts** `allowed_fonts` | all | *Cairo, Changa, Readex Pro* and *Alexandria* come with DjangoLux and cover Latin and Arabic. Uploaded fonts from the [Asset Manager](../managed-assets.md#ui-managed-fonts) and the project's fonts appear here too. With no font ticked, all are allowed. |
| **Default Fonts by Language** `default_fonts` | the first font | One font for each language, chosen from the ticked fonts, so Arabic and English pages can use different ones. If a language's font is unticked, the language takes the first ticked one. |
| **Table edges** `table_edges` | Curved | *Curved*: the round table shell. *Half-rounded*: square top corners, round bottom corners. *Normal*: small standard corners. |
| **Card edges** `card_edges` | Curved | The same three shapes for cards. |

The eye beside **Surfaces & Edges** shows the edges on a sample list.
