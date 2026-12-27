# Branding

The name, logo and footer that make the site yours.
Step 1 of [System Settings](../system-configuration.md).

![The Branding step of System Settings](../images/settings-branding.webp)

| Setting | Default | What it does |
|---|---|---|
| **System Names by Language** `system_names` | DjangoLux | The site's name: the first rows, one for each enabled language. It is the title in the titlebar, the sign-in page, the footer and the browser tab, except on a public page that has its own title. A language without a name uses the one of the default language. Direction and control characters that could hide or reverse the text around the name are removed. |
| **System Logo (Logo)** `logo` | the DjangoLux logo | The picture beside the title. The buttons of the card open the current file, choose one of the [managed images](../managed-assets.md), upload a new one (GIF, ICO, JPEG, PNG or WebP), or remove the choice. It is also the logo of the sign-in page while [Login Logo](login-page.md) is empty. |
| **Site Icon (Favicon)** `favicon` | the DjangoLux icon | The small icon of the browser tab, chosen the same way, and the icon when a phone puts the site on its home screen. Empty, the home screen uses the system logo. |
| **Show page footer** `footer_enabled` | on | The faint strip at the foot of every page. Off removes it. A footer that the project writes in its code stays, and replaces the text and link below. |
| **Footer text** `footer_text` | empty | A copyright line or a short note, up to 300 characters. Empty shows © with the year and the system name, or the project's own `footer_text` if it has one. |
| **Footer link text** `footer_link_text` | empty | The words of a link after the footer text. Empty shows the address itself. |
| **Footer link URL** `footer_link_url` | empty | Where that link goes: an `http(s)://` address, `mailto:`, or a path of this site that starts with `/`. Empty or anything else shows no link. |

In the first-run wizard this step also has **Import system setup file** `settings_import_file`: a settings file exported from another DjangoLux site. It fills in every step and replaces what was typed before it, so choose it first. See [First-launch setup](../system-configuration.md#first-launch-setup).
