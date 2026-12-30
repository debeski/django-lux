# Notifications

How the site tells people that something happened.
Step 17 of [System Settings](../system-configuration.md).

![The Notifications step of System Settings](../images/settings-notifications.webp)

| Setting | Default | What it does |
|---|---|---|
| **Enable notifications** `notifications_enabled` | on | The main switch for everything on this page: short notices, the bell, emails and automatic messages. Off greys out the rest. |

## Flash notices

Short notices that appear and go.

| Setting | Default | What it does |
|---|---|---|
| **Show flash notices** `notification_flash_enabled` | on | Shows them. Off locks the flash settings below. |
| **Flash position** `notification_flash_position` | Top center | *Top center*, *Top start*, *Top end*, *Bottom start* or *Bottom end*. The top positions sit just under the titlebar. Start is the left in English and the right in Arabic. |
| **Flash size** `notification_flash_size` | Balanced | *Compact*, *Balanced* or *Prominent*: the width and padding. |
| **Flash style** `notification_flash_style` | Panel | *Accent* has a coloured edge, *Panel* is raised, *Flat* has only a thin border. |
| **Flash text size** `notification_flash_text_size` | Medium | *Small*, *Medium* or *Large*. |
| **Flash timeout (ms)** `notification_flash_timeout_ms` | 3200 | 0 to 60000 thousandths of a second. 0 keeps a notice until it is closed. |
| **Max visible flash notices** `notification_flash_max_visible` | 3 | 1 to 10 at the same time. When a page has more, the others are not shown. |

## The bell

| Setting | Default | What it does |
|---|---|---|
| **Enable titlebar notification drawer** `notification_drawer_enabled` | on | Keeps notifications in a list under the bell. |
| **Show unread badge** `notification_badge_enabled` | on | The number of unread ones on the bell. Locked while the drawer is off. |
| **Import legacy Django messages** `notification_bridge_enabled` | off | Shows the project's Django messages as flash notices too, even while **Show flash notices** is off. |

## Email

| Setting | Default | What it does |
|---|---|---|
| **Enable notification email channel** `notification_email_enabled` | off | Notifications may also be sent by email. It can be turned on only with working [email](email.md). One that is on stays on while mail does not work, and nothing is sent until it does; saving Email Service without working mail turns it off. |
| **Email by default** `notification_email_default` | off | Sends every stored notification by email unless its rule or the code says otherwise. Locked while the channel is off. |

## Automatic messages

Written by DjangoLux when somebody creates, changes or deletes a record that belongs to a scope. Only what the [Logging](logging.md) step records sends a message.

| Setting | Default | What it does |
|---|---|---|
| **Enable automatic ScopedModel CRUD notifications** `notification_auto_crud_enabled` | on | Tells the people who watch that kind of record, and those the record itself names, such as its owner, if they may see it. The person who made the change gets only a flash notice, for new and deleted records. Off locks the three below. |
| **Automatic create notifications** `notification_auto_create` | on | For new records. |
| **Automatic update mode** `notification_auto_update` | Summary | For changes: *Off*, *Summary* or *Full*. *Summary* sends one line with the record and the names of up to three changed fields. *Full* also lists every changed field with its old and new value when the notification is opened, without the fields its reader may not see, and reports a change whose fields are not known. |
| **Automatic delete notifications** `notification_auto_delete` | on | For deleted records. |

[Notifications](../ui-integration.md#notifications) describes the rules and how a project sends its own.
