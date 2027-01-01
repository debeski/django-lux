# Login Page

The first thing people see.
Step 14 of [System Settings](../system-configuration.md).

![The Login Page step of System Settings](../images/settings-login-page.webp)

| Setting | Default | What it does |
|---|---|---|
| **Login Layout Style** `login_style` | Split | *Split (form + banner)*: the form beside a coloured panel with the logo. *Centered card*: the logo above one card. *Floating with background*: one card over the background picture. *Full-page split*: half the page for your message, half for the form. |
| **Show Logo** `login_show_logo` | on | The logo. The *Floating with background* layout shows it on phones only. |
| **Login Logo** `login_logo` | the system logo | Another logo for the sign-in and sign-up pages: choose a saved image or upload a new one. |
| **Login Background** `login_background` | none | A picture behind the sign-in card, darkened a little, chosen the same way. *Full-page split* covers it. |
| **Banner Colour** `login_banner_color` | the theme's colour | The colour of the panel in the two split layouts, as a hex value or a CSS colour. In *Centered card* it colours the box behind the logo; *Floating with background* does not use it. |
| **Login Logo Treatment** `login_logo_treatment` | None | *None* shows the logo as it is. The others stand it on a light plate: *Plate* lets you choose its corners, *Halo* adds a glow around it, *Contrast* adds contrast and a shadow to the logo. |
| **Logo Treatment Shape** `login_logo_treatment_shape` | Soft | *Soft*, *Pill* or *Square*. Shown when *Plate* is chosen. |
| **Hero Message** `login_hero_message` | empty | The message of the *Full-page split* layout, one field for each language. Markdown works: bold, italic, links, headings and lists. A settings file may give one text for all languages; the window shows it in the field of the default language. A visitor whose language has an empty field sees the message of another language; for no message at all, leave every field empty. |
