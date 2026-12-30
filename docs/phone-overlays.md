# Phone Overlays

On a phone the sidebar, the user menu, the grouped titlebar buttons, the notifications, the
[More sheet of the bottom bar](bottom-bar.md) and the [three-dots menu](ribbon.md#on-a-phone) of the
ribbon lie over the page. `dlux/base/js/phone_overlays.js` knows which of them is open. Every page of
`dlux/base.html` has it, except the light ones (sign-in and sign-up).

## What a person sees

- **One at a time.** Opening one closes the others. The notifications inside the grouped
  titlebar buttons belong to them: both are open together and close together.
- **Back closes it.** The first press of Back closes what is open, the next one leaves the
  page. Closed by any other means, it takes no press of Back either.
- **Forward is lost.** Opening one is a step in the history. After going back to a page and
  opening a menu there, Forward no longer reaches the page that was left.
- **Following a link** in it, or signing out from the user menu, adds one step to the
  history, not two. Back from there returns to the page, with nothing open. So does a page
  chosen in the search of the titlebar buttons.
- **A link to a place in the page** (`#place`) closes it. A link to a bare `#` only runs its script.
- **Sending a form** in it closes it, also when the answer is a file.
- **A window goes first.** A window opened from one of them closes it, and when the window
  closes the focus goes to the button that had opened the menu.
- **Escape** closes it too. After Escape and Back a focus that was inside goes to its button.
- The page stays where it was scrolled to meanwhile.

The sidebar is an overlay below 1100 pixels, the others are below 768. On a wider screen
nothing here applies: the user menu may stay open across
[pages switched in place](developer-guide.md#in-place-navigation), and Back leaves the page.

## Your own panel

```js
const overlay = window.DluxPhoneOverlays.register({
    element: panel,
    trigger: button,
    isOpen: () => !panel.hidden,
    close: () => setOpen(false),
});

function setOpen(open) {
    panel.hidden = !open;
    button.setAttribute('aria-expanded', String(open));
    overlay.changed();
}
```

| Option | What it is |
|---|---|
| `element` | What lies over the page. An overlay whose element is inside another one's belongs to that one. |
| `isOpen()` | Whether it is open now. It is asked each time, so nothing can get out of step. |
| `close(reason)` | Closes it. The reason is `'other'` (another one opened, or the one around it closed), `'back'`, `'escape'`, `'window'` or `'page'` (a page or a place in it is opened, or a form is sent). |
| `trigger` | The button that gets the focus back, or a function that returns it. |
| `below` | From this width in pixels on it is no overlay. 768 when left out. |

`register()` returns `changed()`, to call after every opening and closing, and `remove()`,
for a panel that leaves the page.

Good to know:

- Closing on a tap beside the panel stays the panel's own affair.
- A native `<dialog>` can register as well; a dialog that does not counts as a window.
- Do not add a history entry for the panel yourself. The script adds one at the address of the
  page, with your page's own `history.state` in it, and steps back from it. `popstate` listeners
  of the page do not hear of these steps. An entry that the page adds meanwhile stays the
  page's own, also with a copy of the state in it.
- A form is sent with `requestSubmit()` rather than `submit()`, which the browser reports to
  nobody. A button with a `formaction`, `formmethod` or `formenctype` of its own leaves the panel open. After a page that was opened by a script (`location.href = …`) or `submit()`, the
  leftover entry is skipped when Back reaches it.
- `DluxPhoneOverlays.leaveTo(address)` loads a page in the place of that entry. Use it in a script of
  a panel instead of `location.href = …`.
