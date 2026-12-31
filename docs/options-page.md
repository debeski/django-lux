# The Preferences Page

`/sys/options/` holds what each person sets for themselves: theme, language, font, spacing,
landing page, accessibility, assisted entry, and ScanLink on their computer. Administrators
have the admin panel at its top. It is the **Preferences** tab of
[the Options tabs](options-tabs.md).

## Three styles

An administrator picks the style for everybody: **System Settings → Components → Preferences page
style** (`options_style`).

| Style | Looks like |
|---|---|
| **Compact** (default) | Every setting on one page, in panels of rows like the System Settings windows. The label is on one side and a small choice beside it on the other; a stitched line separates two settings. Two short settings share a line on a wide screen, and on a phone a choice goes under its label. |
| **Tabs** | One card at a time behind a strip of tabs. |
| **Cards** | A grid of cards that each person puts in order by mouse, finger or keyboard. The order stays in the browser. |

The settings, who sees them and the admin panel are the same in every style. A choice is saved
as it is made, and a message says so when it could not be saved. The pin icon beside a setting puts it on the person's
[Overview](overview-page.md) too, see [Pins](pins.md).

In Compact the panels are:

| Panel | Settings |
|---|---|
| **Appearance** | Theme, Typography, Language |
| **Spacing and size** | Table density, Form density, Sidebar density, Modal size |
| **Navigation** | Landing page, Navbar style |
| **Accessibility** | High contrast, Grayscale, Invert colors, Large display, Reduce animations |
| **Assisted entry** | Fill from related record, Reuse my last entry, [Suggest texts in the other language](second-labels.md#suggestions) |
| **ScanLink** | The scanning helper of this computer |
| **More options** | The cards of the project |

A setting the site does not offer is left out, and so is a panel with nothing in it.

## Which style a site has

Compact applies until an administrator saves the Components step. That save counts as the
choice, whichever style it holds, and stays. The style an earlier release stored as its own
default does not count, so a site that comes from a release without this rule opens in Compact
once; Tabs or Cards are one save away.

- The stored style of such a site is left as it is. The earlier release, started again after a
  rollback, shows the page as before.
- A choice made here survives a rollback and the next update.
- An exported settings file holds the style in force and the mark that it counts
  (`"options_style_rev": 1`, beside `dlux_version`). Without the mark the style of a file is
  left out where nobody reviews it: a first-launch `config.json`, the file of the first setup
  and `dlux_settings import`. In a `config.json` written by hand, add the mark beside
  `options_style`.
- The import on this page lists the style of every file as a change that can be ticked; a
  ticked one counts as a choice. Undoing the import brings back what was there.
- `options_style` in `DLUX_CONFIG` sets nothing.

## For developers

A project's cards need nothing for this: `register_card()` stays as it is, see
[Options-page cards](ui-integration.md#options-page-cards).

`option_cards()` in `dlux/option_units.py` gives the cards of a person and `option_panels()`
puts them into the panels of Compact (`OPTION_PANELS`). `dlux/system/_options_compact.html`
draws them with `{% dlux_option_row %}`, and `system/css/options_compact.css` holds the rows;
the panel and its stitches are the `.dlux-settings-section` of the settings forms. Rows and
one-card panels carry the class and `data-options-card` of a card, so deep links, the tour and
`dlux:options-ready` work alike in every style. What a setting is made of is described in
[Units of the Options page](developer-guide.md#units-of-the-options-page).

`options_style_in_force()` in `dlux/system/options_style.py` answers which style a settings row
gives; it only reads. `SystemSettings.options_style_rev` is the mark.
