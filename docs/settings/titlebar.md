# Titlebar

The bar at the top of every page: its logo and title, its buttons, and where they sit.
Step 6 of [System Settings](../system-configuration.md).

![The Titlebar step of System Settings](../images/settings-titlebar.webp)

| Setting | Default | What it does |
|---|---|---|
| **Show Titlebar Logo** `titlebar_show_logo` | on | The logo beside the title. |
| **Show Titlebar Title** `titlebar_show_title` | on | The system name in the bar. |
| **Show Titlebar Home Button** `titlebar_show_home_button` | on | The house button that opens the home page. |
| **Show Sections Button In The User Menu** `titlebar_show_sections_button` | on | A button to Section Management in [the user menu](../user-menu.md), or among the titlebar buttons. It shows to whoever may open that page, in a project that has section models, whether the sidebar is on or off. The page can also be put into the sidebar. |
| **Show Titlebar Language Switcher** `titlebar_show_language_switcher` | off | One button that goes through the languages. Needs two languages, and people allowed to change theirs. |
| **Titlebar accent edge** `titlebar_accent_edge` | off | A line in the theme's colour under the bar. |
| **Titlebar Buttons Shape** `titlebar_home_shape` | Circle | The shape of every button in the bar: *Circle*, *Square* (slightly rounded) or *Squircle* (rounder). It can be changed only while the Home button is shown. |
| **Title Alignment** `titlebar_title_align` | Start | *Start*, *Center* or *End*. Start is the left in English and the right in Arabic. Locked while the title is hidden. |
| **Title Size** `titlebar_title_size` | Medium | *Small*, *Medium* or *Large*. Locked while the title is hidden. |
| **Titlebar Height** `titlebar_height` | Balanced | *Dense*, *Balanced* or *Roomy*. |
| **Titlebar Surface** `titlebar_surface` | Default | *Default*, *Muted* (less contrast) or *Glass* (the page shines through, blurred). |
| **Logo Treatment** `titlebar_logo_treatment` | None | Helps a logo that is hard to see on some themes. *Plate* puts it on a plate, *Halo* gives it a soft glow, *Contrast* adds contrast and a shadow. Greyed out while the logo is hidden. |
| **Logo Plate Shape** `titlebar_logo_treatment_shape` | Soft | *Soft*, *Pill* or *Square*. Shown when *Plate* is chosen. |
| **Titlebar and user hub style** `titlebar_user_hub_style` | Dropdown | *Dropdown* keeps [a small menu](../user-menu.md) under the person's name. *Titlebar Actions* turns them into buttons on the bar. |
| **Titlebar action layout** `titlebar_actions_layout` | Scattered | For Titlebar Actions, greyed out otherwise. *Scattered* keeps the buttons on the bar where there is room. *Grouped* collects them, except Home, behind one arrow. Narrow screens always group. |
| **Titlebar action order** `titlebar_actions_order` | search, theme, language, notifications, weather, home, then the personal shortcuts | Drag the buttons into the order you want by mouse or finger, move them with the arrow keys on their handle, or use the up and down buttons. Buttons the current style does not offer are not listed; the round arrow brings the original order back. |

## How the actions sit

The Titlebar step stores its layout in `titlebar_config`. Three keys decide where the
titlebar's actions sit:

| Key | Values | Default |
| --- | --- | --- |
| `user_hub_style` | `dropdown`, `titlebar_actions` | `dropdown` |
| `actions_layout` | `scattered`, `grouped` | `scattered` |
| `actions_order` | ordered action keys | `search`, `theme`, `language`, `notifications`, `weather`, `home`, `profile`, `help`, `users`, `activity`, `reports`, `sections`, `settings`, `auth` |

`actions_order` drops unknown and repeated keys; a key it lacks is inserted at its
default position rather than appended, `sections` always right before `settings`. The step puts the actions in order with their
handles ([`DluxSortable`](../ui-integration.md#sortable-lists)) or their up and down buttons;
the actions that the chosen style does not offer are hidden there and keep their place.

### User hub styles

- **`dropdown`** has [the user menu](../user-menu.md), the `dlux/users/user_hub.html`
  card. Only the search, theme, language, notification and Home actions sit on the
  bar. The card opens from the user hub trigger with a click, `Enter` or `Space`.
- **`titlebar_actions`** suppresses the dropdown card and renders the available
  shortcuts as `.dlux-titlebar-action` buttons, shaped by the shared
  `titlebar.buttons_shape` setting.

Every available action is rendered, and its `data-titlebar-action-scope` says which
style shows it (`shared` under both styles); CSS hides the rest, so a style change
previews without a round trip. Weather's scope follows its own placement setting.

Users, activity, reports and sections show only to people who may open them. A hidden
Home button or a disabled notification drawer omits that action. Authenticated
logout is always a POST form with CSRF.

### Grouped actions

`actions_layout` applies to the Titlebar Actions style; the Dropdown style never
groups by choice, and the setting is locked while it is selected.

- **`scattered`** leaves every action on the bar.
- **`grouped`** moves the optional ones into `#dlux-titlebar-rail` under the
  titlebar, behind the caret in `.titlebar__constants`. Home, that caret and the
  user hub trigger never move.

Either style groups regardless of the setting on viewports under 576px, and when a
scattered row would leave the title less than a readable minimum width.

The rail's buttons keep `dlux-titlebar-btn` styling because the shared rules are
scoped to `:is(.titlebar, .dlux-titlebar-rail)`. The rail mirrors
`data-titlebar-user-hub-style`, `data-titlebar-buttons-shape`,
`data-titlebar-home-shape`, `data-titlebar-show-home` and
`data-titlebar-show-language-switcher` from the titlebar.

Action nodes are moved rather than cloned, so any panel nested inside a toggle keeps
working. A project adding its own titlebar action gets the same treatment without
registering anything.

The rail, the user hub card and the admin command rail on Options are
`visibility: hidden` while closed, so they take neither clicks nor the keyboard focus.
`Escape` closes the open one and returns the focus to the control that opened it. A
project menu hidden with `opacity` alone needs the same.

### Keyboard shortcuts

| Keys | Action |
| --- | --- |
| `Ctrl/Cmd+K` | Focuses the global search box, opening the rail that holds it when the actions are grouped. |
| `Ctrl/Cmd+J` | Opens the Overview through the rendered link of the gear. |
| `Ctrl/Cmd+H` | Opens Home through the rendered titlebar Home link. |
| `Ctrl/Cmd+U` | Opens User Management through the rendered Users link. |

They work in every keyboard layout: with Arabic letters, press the same keys. With Shift or Alt
held they do nothing, so the browser keeps its own shortcuts such as `Ctrl+Shift+J`.

The navigation shortcuts follow links the server rendered (for Users,
`[data-titlebar-action-key="users"]`, which is in the page under both styles), so a reader without the directory permission has no link and
the key does nothing.
