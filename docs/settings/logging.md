# Logging

What the activity log writes down and how long it keeps it.
Step 17 of [System Settings](../system-configuration.md).

![The Logging step of System Settings](../images/settings-logging.webp)

Every value is stored in `log_config`.

| Setting | Default | What it does |
|---|---|---|
| **Enable activity logging** `enabled` | on | The main switch for the two lists below. Off greys out everything on this page, the security events too, but those are still written as they were last set. |

## User activity and System activity

*User activity (project)* covers the project's own records, *System activity (dlux)* DjangoLux's. Each list has:

| Setting | Default | What it does |
|---|---|---|
| The list's own switch `enabled` | on | Off writes no created, changed and deleted records for that list, nor what the project logs itself, and greys out the rest of the list. Exports, downloads, backups and restores are still written. |
| **Default actions** `default_actions` | Create, Update, Delete | What is written for a model that has no choice of its own. |
| **Retention (days, 0 = keep)** `retention_days` | 0 | How old entries may get. Once a day the task worker deletes older ones for good. `python manage.py dlux_prune_activity_log --dry-run` counts them beforehand. 0 keeps them. |
| **Search models…** | | Finds a model in the list. |
| A switch for each model `models` | on | The same for one model. |
| **Create**, **Update**, **Delete** on a model | as the defaults | The choice for that model alone. A model with actions of its own, such as Download or Approve, has a switch for each, on by default. |

## Audit (security events)

The list is always on, and its entries cannot be changed or deleted in the site.

| Setting | Default | What it does |
|---|---|---|
| A switch for each event `events` | on | Successful and failed sign-in, sign-out, locked sign-in, refused captcha, password change, two-factor change and wrong code, ended session, trusted device, connected Google or Apple account, linked app, email change, a wrong password at a question that asks for it (*Permission denied*), and update check, update and rollback. Failed and locked sign-ins are written only while the [login lockout](access-and-security.md) is on. |
| **Audit retention (days, 0 = keep forever)** `retention_days` | 0 | As above, for security events. 0 keeps them forever. |

Some events have no switch and are always written: operations on the stack, data resets, old entries that were deleted, email held back while it is switched off, making everyone change their password, image updates and changes to the update settings.

Reading the log is described in [Operations](../operations.md#activity-logs-and-reports).
