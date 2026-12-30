# Components

Forms, windows, the Preferences page and how pages change.
Step 12 of [System Settings](../system-configuration.md).

![The Components step of System Settings](../images/settings-components.webp)

| Setting | Default | What it does |
|---|---|---|
| **Default Form Density** `default_form_density` | Balanced | *Dense*, *Balanced* or *Roomy* spacing between the fields of a form. Each person can change it in Preferences. |
| **Default Modal Size** `default_modal_size` | Standard | The width of windows that open over a page: *Compact* for short forms, *Standard*, or *Wide* for crowded ones. Each person can change it in Preferences. |
| **Preferences page style** `options_style` | Compact | *Compact*: every setting on one page, in rows like the ones here. *Tabs*: one card at a time. *Cards*: a grid that people can rearrange. The first save of this step settles it for the site, see [The Preferences Page](../options-page.md#which-style-a-site-has). |
| **Switch pages without a reload** `inplace_navigation` | Automatic | What a click from one page to another changes. *Automatic*: only the page, while the sidebar and the titlebar stay, on DjangoLux's pages and on those of the project that surely work this way. *On*: the same on every page. *Off*: every click loads the whole page. |

A script that a project adds may start only when a page loads, and then it does nothing on a page reached
without a load. *Automatic* leaves such pages alone. With *On*, try the pages that the project adds: if a
button or a list on one of them stops answering, go back to *Automatic*, which needs no change in the
project. The [System Check](../doctor.md) names scripts that keep all of the project's pages loading.
A page loads the first time anyone opens it after an update.

The eye beside **Forms** and the one beside **Modals** show the choice on a sample form and a sample window.
**Preview** shows the page behind the window with what is chosen here, so opened from Preferences it
shows the Preferences page in the chosen style.
