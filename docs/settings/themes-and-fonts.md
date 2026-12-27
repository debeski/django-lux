# Themes & Fonts

The colours, letters and corners of the whole site.
Step 5 of [System Settings](../system-configuration.md).

![The Themes & Fonts step of System Settings](../images/settings-themes-and-fonts.webp)

| Setting | Default | What it does |
|---|---|---|
| **Allow user theme override** `allow_user_theme_override` | on | People choose their own theme from the allowed ones. Off, everyone gets the default theme. |
| **Theme picker location** `theme_picker_location` | Sidebar toolbar | *Sidebar toolbar*: beside density and reorder. *Titlebar action*: a button in the titlebar, also used by itself when the sidebar toolbar is not there. *Options only*: no button; people change it on the Options page. |
| **Default Theme** `default_theme` | Light | Click a card to make it the theme of everyone who has not chosen one. |
| **Allowed themes** `allowed_themes` | all twelve | The tick on each card. Only ticked themes are offered; the default theme always stays ticked. *Light, Royal, Gold, Green* and *Red* are light palettes. *Mono, Dark, Gothic, Retro, Neon, Prism* and *Aether* are complete looks of their own. A project's own themes appear here too. |
| **Allow user font override** `allow_user_font_override` | on | People choose their own font from the allowed ones. |
| **Allowed fonts** `allowed_fonts` | all | *Cairo, Changa, Readex Pro* and *Alexandria* come with DjangoLux and cover Latin and Arabic. Uploaded fonts from the [Asset Manager](../managed-assets.md#ui-managed-fonts) and the project's fonts appear here too. |
| **Default Fonts by Language** `default_fonts` | the first font | One font for each language, so Arabic and English pages can use different ones. |
| **Table edges** `table_edges` | Curved | *Curved*: the round table shell. *Half-rounded*: square top corners, round bottom corners. *Normal*: small standard corners. |
| **Card edges** `card_edges` | Curved | The same three shapes for cards. |
