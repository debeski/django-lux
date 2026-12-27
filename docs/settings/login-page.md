# Login Page

The first thing people see.
Step 13 of [System Settings](../system-configuration.md).

![The Login Page step of System Settings](../images/settings-login-page.webp)

| Setting | Default | What it does |
|---|---|---|
| **Login Layout Style** `login_style` | Split | *Split (form + banner)*: the form beside a coloured panel with the logo. *Centered card*: the logo above one card. *Floating with background*: one card over the background picture. *Full-page split*: half the page for your message, half for the form. |
| **Show Logo** `login_show_logo` | on | The logo, in every layout. |
| **Login Logo** `login_logo` | the system logo | Another logo for the sign-in and sign-up pages, from the managed images. |
| **Login Background** `login_background` | none | A picture behind the form. |
| **Banner Colour** `login_banner_color` | the theme's colour | The colour of the side panel, as a hex value or a CSS colour. |
| **Login Logo Treatment** `login_logo_treatment` | None | *None*, *Plate*, *Halo* or *Contrast*, as for the [titlebar logo](titlebar.md). |
| **Logo Treatment Shape** `login_logo_treatment_shape` | Soft | *Soft*, *Pill* or *Square*, for the Plate treatment. |
| **Hero Message** `login_hero_message` | empty | The message of the *Full-page split* layout, one field for each language. Markdown works: bold, italic, links, headings and lists. |
