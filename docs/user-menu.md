# The User Menu

The card that opens under a person's name in the titlebar: the way to everything about
themselves.

| Part | What it does |
|---|---|
| Name and picture | Open [Account](account-page.md) |
| Signature | The line the person wrote about themselves, between the name and the role |
| Help, at one end | Starts the tour of the open page |
| Sections, at the other end | Opens Section Management. Shown to whoever may open that page, in a project with [section models](ui-integration.md#sections-and-dynamic-modals) |
| The gear, beside it | Opens [the Overview](overview-page.md) |
| Sign out, beside the gear | Signs out |

- User management, reports and the activity log are tabs on the Overview, shown to whoever
  may open them. See [the Options tabs](options-tabs.md).
- Sections is a tool of staff, not of administrators alone: `view_sections` or `manage_sections`
  is enough. Everybody else has the menu without it. **Show Sections Button In The User Menu** in
  [Titlebar](settings/titlebar.md) takes it away for all; the page itself stays open.
- [Weather](weather.md) stands in the card when it is placed in the user hub.
- On a computer the menu stays open while its links switch the page, and closes with a click
  elsewhere, `Escape` or the name. On a phone it closes with the page.
- A site can have the personal shortcuts as titlebar buttons instead of this menu:
  **Titlebar and user hub style** in [Titlebar](settings/titlebar.md#user-hub-styles). Every
  shortcut is a button there, and the gear opens the Overview too.
- `Ctrl/Cmd+J` opens the Overview and `Ctrl/Cmd+U` user management, in either style. See
  [Keyboard shortcuts](settings/titlebar.md#keyboard-shortcuts).

## The signature

One line of up to 60 characters. The person writes it under **Edit** on their Account page,
and an empty one is not shown.

- It stands under the name in the menu, on the Account page and in the user details window.
  It is as public as the name: whoever sees one there sees the other.
- Line breaks, control characters and marks that turn the direction of text are taken out when
  it is saved. It is shown as plain text, in its own direction and at the side of the name.
- A change is in the activity log, as a change of the name is.

## For developers

The card is `dlux/users/user_hub.html`, its script `dlux/titlebar/js/user_hub.js`. The line is
`Profile.tagline`; `Profile.save()` cleans it with `one_line()` from `dlux.text`.
Its links are named `data-dlux-inplace-links="user-menu"`, so an entry of the sidebar with the same
address keeps its highlight. `user_menu_has_sections` in the template context says whether Sections
is there.
`{{ user.profile.tagline }}` shows it elsewhere, with `dir="auto"` on its element, and
`{{ user.profile|second:"tagline" }}` in the page's language where it has [a text there](second-labels.md#people-and-scopes).
