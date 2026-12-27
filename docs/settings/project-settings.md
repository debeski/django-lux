# Project Settings

The settings your own project adds, in the same windows and with the same guard.
Part of [System Settings](../system-configuration.md).

![A project's own settings tile, Loan Rules, opened from Options](../images/settings-project-settings.webp)

A project registers a **settings tile** with `register_app_settings()`. It appears on the Options page beside DjangoLux's steps, and as a last step of the first-run wizard, where each tile is one section. A site without such tiles has no such step.

| What a tile can hold | How it looks |
|---|---|
| `boolean` | a switch |
| `choice` | a list, or with `control="selector"` a row of cards or toggles that shows every option |
| `multiple_choice` | several of them at once |
| `char`, `text` | one line, or several |
| `integer`, `number` | a number, with a smallest and a largest value if the project sets them |
| `json` | structured data, for a project's own builder |
| a form of the project | anything a Django form can do |

- Several tiles can share one window: `register_app_settings_group()`.
- Only superusers open them. The values are stored apart from DjangoLux's own, under `extra_config['app']`, and are part of a settings export.
- A tile registered with `setup=False` is left out of the wizard.

[Settings tiles in Options](../ui-integration.md#settings-tiles-in-options) shows the code.
