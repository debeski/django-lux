# Pins

A person pins the settings and actions they use often, and these stand on their
[Overview](overview-page.md) and work there as they do on [Preferences](options-page.md).

## Pinning

The small pin icon stands

| Preferences page style | Where the icon is |
|---|---|
| **Compact** | beside the label of each row |
| **Cards** | on each card, beside the grip |
| **Tabs** | on the page that is open |
| all three | on the tiles of the admin panel, in the corner of the tile's own icon, and on its commands; with a mouse it shows when they are pointed at, on a touch screen always |

A filled pin means pinned; another click takes the pin away. The icon of a card with several
settings, such as Accessibility, pins them all. When only some of them are pinned it stays empty in
the accent color, and a click adds the rest.

What can be pinned: the person's own settings, the System Settings steps, a project's cards and
settings tiles, and the commands that open a window. System Info, Updates and the export of the
settings file cannot.

## On the Overview

- The pins are put in order by dragging their grip with the mouse or a finger. With the keyboard,
  the arrow keys, Home and End move the pin whose grip has the focus.
- The pin at the end of a row takes it away, and **Remove all pins** all of them, after a question.
- 40 pins can be seen at once.

The pins belong to the person, not to the browser: they are the same on every device. Resetting the
preferences leaves them.

## A pin gives no permission

- The server accepts only what the person can see on Options at that moment, and asks again each
  time the Overview is drawn.
- A pin whose setting is switched off, whose app is gone or whose permission was taken away is left
  out without a word. It stays stored and is back at its place when it returns. Such pins do not
  count towards the 40; **Remove all pins** takes them too.
- What a pinned action does is checked by the page it opens, as always.

## For developers

A project's cards and settings tiles can be pinned without any change. A pinned card is drawn once
on the Overview, body and script included, with `dlux:options-ready` and `data-dlux-app-pref` as on
Options; see [Options-page cards](ui-integration.md#options-page-cards).

- `Profile.pins` holds the ids of [units](developer-guide.md#units-of-the-options-page) in order.
  A pin always names units, never a card of several.
- `dlux/option_pins.py` has the rules. `change_pins(request, change, ids)` makes one change under a
  lock of the profile row and writes nothing else; the activity log has no entry for it.
- The page sends one request at a time to `/sys/api/preferences/pins/` (`update_pins`):
  `{"change": "add", "ids": ["option:theme"]}`, with `add`, `remove`, `order` or `clear`. It never
  sends the whole list, because it does not know the pins that are left out. Pins clicked while a
  request is on its way go together in the next one, and are refused together.
- A change that is refused, or has no answer after 20 seconds, goes back on the page with a message, and
  the next one is sent.
- A page that is left before its changes are saved sends the rest at once and names them in
  `sessionStorage`. The next page with pins sends them again, which changes nothing that is
  saved already, and shows the list as it is after that.
- `{% dlux_option_pin ids title %}` draws the icon for one id or several separated by spaces, and
  `system/js/option_pins.js` works it. A unit with `pinnable=False` cannot be pinned.
