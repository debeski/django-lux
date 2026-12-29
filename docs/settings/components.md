# Components

Forms, windows, the Options page and how pages change.
Step 11 of [System Settings](../system-configuration.md).

![The Components step of System Settings](../images/settings-components.webp)

| Setting | Default | What it does |
|---|---|---|
| **Default Form Density** `default_form_density` | Balanced | *Dense*, *Balanced* or *Roomy* spacing between the fields of a form. Each person can change it in Options. |
| **Default Modal Size** `default_modal_size` | Standard | The width of windows that open over a page: *Compact* for short forms, *Standard*, or *Wide* for crowded ones. Each person can change it in Options. |
| **Options page style** `options_style` | Tabs | *Tabs*: one card at a time. *Cards*: a grid that people can rearrange. *Compact*: one dense page, like the settings of a desktop program. |
| **Switch pages without a reload** `inplace_navigation` | Automatic | What a click from one page to another changes. *Automatic*: only the page, while the sidebar and the titlebar stay, on DjangoLux's pages and on those of the project that surely work this way. *On*: the same on every page. *Off*: every click loads the whole page. |

A script that a project adds may start only when a page loads, and then it does nothing on a page reached
without a load. *Automatic* leaves such pages alone. With *On*, try the pages that the project adds: if a
button or a list on one of them stops answering, go back to *Automatic*, which needs no change in the
project. The [System Check](../doctor.md) names scripts that keep all of the project's pages loading.
A page loads the first time anyone opens it after an update.

The eye beside **Forms** and the one beside **Modals** show the choice on a sample form and a sample window.
