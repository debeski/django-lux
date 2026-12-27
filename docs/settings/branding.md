# Branding

The name, logo and footer that make the site yours.
Step 1 of [System Settings](../system-configuration.md).

![The Branding step of System Settings](../images/settings-branding.webp)

| Setting | Default | What it does |
|---|---|---|
| **System Names by Language** `system_names` | DjangoLux | The site's name, one field for each enabled language. It is the title in the titlebar, the browser tab, the sign-in page and the footer. Direction and control characters that could hide or reverse the text around the name are removed. |
| **System Logo** `logo` | the DjangoLux logo | The picture beside the title. The card opens the [managed images](../managed-assets.md): choose one, or upload a new one, which is cleaned and stored for reuse. It is also the logo of the sign-in page while [Login Logo](login-page.md) is empty. |
| **Site Icon** `favicon` | the DjangoLux icon | The small icon of the browser tab, chosen the same way. |
| **Show page footer** `footer_enabled` | on | The faint strip at the foot of every page. Off removes it completely. |
| **Footer text** `footer_text` | empty | A copyright line or a short note, up to 300 characters. Empty shows "© year · system name". |
| **Footer link text** `footer_link_text` | empty | The words of a link after the footer text. Empty shows the address itself. |
| **Footer link URL** `footer_link_url` | empty | Where that link goes: an `http(s)://` address, `mailto:`, or a path of this site that starts with `/`. Empty or anything else shows no link. |

In the first-run wizard this step also has **Import system setup file** `settings_import_file`: a settings file exported from another DjangoLux site. It fills in every step and replaces what was typed before it, so choose it first. See [First-launch setup](../system-configuration.md#first-launch-setup).
