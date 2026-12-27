# Logging

What the activity log writes down and how long it keeps it.
Step 17 of [System Settings](../system-configuration.md).

![The Logging step of System Settings](../images/settings-logging.webp)

Every value is stored in `log_config`.

| Setting | Default | What it does |
|---|---|---|
| **Enable activity logging** `enabled` | on | The main switch for the two lists below. Security events have switches of their own. |

## User activity and System activity

*User activity* covers the project's own records, *System activity* DjangoLux's. Each list has:

| Setting | Default | What it does |
|---|---|---|
| The list's own switch `enabled` | on | Off writes nothing for that list. |
| **Default actions** `default_actions` | Create, Update, Delete | What is written for a model that has no choice of its own. |
| **Retention (days, 0 = keep)** `retention_days` | 0 | Older entries are removed. 0 keeps them. |
| **Search models…** | | Finds a model in the list. |
| A switch for each model `models` | on | Off writes nothing for that model. |
| **Create**, **Update**, **Delete** on a model | as the defaults | The choice for that model alone. |

## Audit (security events)

The list is always on, and its entries cannot be changed or deleted in the site.

| Setting | Default | What it does |
|---|---|---|
| A switch for each event `events` | on | Successful and failed sign-in, sign-out, locked sign-in, refused captcha, password change, two-factor change and wrong code, ended session, trusted device, connected Google or Apple account, linked app, email change, refused permission, and update check, update and rollback. |
| **Audit retention (days, 0 = keep forever)** `retention_days` | 0 | Removes older events. 0 keeps them forever. |

Reading the log is described in [Operations](../operations.md#activity-logs-and-reports).
