# Notifications

How the site tells people that something happened.
Step 16 of [System Settings](../system-configuration.md).

![The Notifications step of System Settings](../images/settings-notifications.webp)

| Setting | Default | What it does |
|---|---|---|
| **Enable notifications** `notifications_enabled` | on | The main switch for everything on this page: short notices, the bell, emails and automatic messages. |

## Flash notices

Short notices that appear and go.

| Setting | Default | What it does |
|---|---|---|
| **Show flash notices** `notification_flash_enabled` | on | Shows them. |
| **Flash position** `notification_flash_position` | Top center | *Top center*, *Top start*, *Top end*, *Titlebar end* (just under the titlebar), *Bottom start* or *Bottom end*. Start is the left in English and the right in Arabic. |
| **Flash size** `notification_flash_size` | Balanced | *Compact*, *Balanced* or *Prominent*: the width and padding. |
| **Flash style** `notification_flash_style` | Panel | *Accent* has a coloured edge, *Panel* is raised, *Flat* has only a thin border. |
| **Flash text size** `notification_flash_text_size` | Medium | *Small*, *Medium* or *Large*. |
| **Flash timeout (ms)** `notification_flash_timeout_ms` | 3200 | 0 to 60000 thousandths of a second. 0 keeps a notice until it is closed. |
| **Max visible flash notices** `notification_flash_max_visible` | 3 | 1 to 10 at the same time. |

## The bell

| Setting | Default | What it does |
|---|---|---|
| **Enable titlebar notification drawer** `notification_drawer_enabled` | on | Keeps notifications in a list under the bell. |
| **Show unread badge** `notification_badge_enabled` | on | The number of unread ones on the bell. |
| **Import legacy Django messages** `notification_bridge_enabled` | off | Shows the project's Django messages as flash notices too. |

## Email

| Setting | Default | What it does |
|---|---|---|
| **Enable notification email channel** `notification_email_enabled` | off | Notifications may also be sent by email. Needs working [email](email.md). |
| **Email by default** `notification_email_default` | off | Sends every stored notification by email unless its rule or the code says otherwise. |

## Automatic messages

Written by DjangoLux when somebody creates, changes or deletes a record.

| Setting | Default | What it does |
|---|---|---|
| **Enable automatic ScopedModel CRUD notifications** `notification_auto_crud_enabled` | on | Tells the people who may see the record and watch it. The person who made the change gets only a flash notice. |
| **Automatic create notifications** `notification_auto_create` | on | For new records. |
| **Automatic update mode** `notification_auto_update` | Summary | For changes: *Off*, *Summary* (one line that names the record) or *Full* (every changed field). |
| **Automatic delete notifications** `notification_auto_delete` | on | For deleted records. |

[Notifications](../ui-integration.md#notifications) describes the rules and how a project sends its own.
