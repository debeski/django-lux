# System Backup

Backups that run by themselves, and how many are kept.
Step 18 of [System Settings](../system-configuration.md).

![The System Backup step of System Settings](../images/settings-system-backup.webp)

A backup can always be started by hand from **Backup & Restore**. See [Backups](../backups.md).

| Setting | Default | What it does |
|---|---|---|
| **Enable scheduled backups** `backup_scheduled_enabled` | off | The task worker makes full, encrypted backups by itself. |
| **Backup interval (hours)** `backup_schedule_interval_hours` | 24 | 1 to 8760. The schedule is checked every 15 minutes. |
| **Automatic export target** `backup_auto_export_target` | `dlux_backups` | The folder in the site's storage. A folder that visitors can reach is refused. |
| **Retention age (days)** `backup_retention_days` | 0 | After each new backup, finished ones older than this are deleted. A full backup and its increments go together, once the newest of them is this old. 0 keeps them, up to 3650. |
| **Maximum backups to keep** `backup_max_backups_to_keep` | 0 | Keeps this many of the newest finished backups of each kind: scheduled, made by hand, and made before an update. A full backup and its increments count as one. 0 has no limit, up to 10000. |

## Incremental backups

| Setting | Default | What it does |
|---|---|---|
| **Incremental scheduled backups** `backup_incremental_enabled` | off | Works while scheduled backups are on. A scheduled backup stores only what changed since the one before in its chain. A full backup starts each new chain. So does the first one after a change of the database structure, such as an update, or of the server key. |
| **New full backup every (days)** `backup_full_every_days` | 7 | 1 to 365. The next backup is full once the chain is this old. This also counts for incremental backups made by hand. |
| **Increments per chain** `backup_max_chain_length` | 24 | 1 to 500. After that many the next backup is full. Long chains save space and take longer to restore. |

## Recovery

| Setting | Default | What it does |
|---|---|---|
| **Stall timeout (minutes)** `backup_stall_timeout_minutes` | 30 | 2 to 1440. A backup that reports no progress for this long is marked as failed. |
| **Retry failed backups automatically** `backup_auto_retry_enabled` | on | Starts a failed backup again. One with a passphrase is tried again only while its task still holds the passphrase; after a stall or a lost worker, start it again yourself. |
| **Maximum attempts** `backup_max_attempts` | 3 | 1 to 10, the first try included. |
| **Retry delay (minutes)** `backup_retry_delay_minutes` | 5 | 0 to 1440 before the next try. |
