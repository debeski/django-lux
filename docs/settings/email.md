# Email Service

How the site sends mail: sign-in codes, password resets, notifications and alerts.
Step 3 of [System Settings](../system-configuration.md).

![The Email Service step of System Settings](../images/settings-email.webp)

Features that need mail cannot be turned on until this is on **and** a test email was sent without an error. The site cannot see whether it arrived, so look into the inbox.

## Email Delivery

| Setting | Default | What it does |
|---|---|---|
| **Enable email delivery** `email_config_enabled` | off, or on where the server's environment is set up to send | Opens the settings below. Off, the site sends no mail at all: the settings are greyed out with their values kept, and the settings elsewhere that need mail are locked. See [Switching email off](#switching-email-off). |
| **Delivery path** `email_config_transport` | Direct SMTP | *Internal SMTP relay*: web and the task worker hand mail to the relay service, which connects to your provider. This is the way in a generated stack, where they have no internet access. *Direct SMTP*: DjangoLux connects to the provider itself. While the relay is not running it is locked, with the reason, unless it is already the saved path. |
| **Provider settings** `email_config_secret_storage` | Environment (.secrets/.env) | *Entered here*: type the provider's server below; the password is stored encrypted. *Environment (.secrets/.env)*: the settings come from there, and the step shows them read-only. |
| **Provider preset** `email_config_provider_preset` | Custom / manual | *Gmail*, *Outlook / Office 365*, *Amazon SES* and *Mailgun* fill in host, port and encryption. Amazon SES fills in the `us-east-1` server; change the host if your account is in another region. *Custom / manual* leaves them to you. Shown with *Entered here*. |

## Provider Server

Shown with *Entered here*. With *Environment* only the timeout stays, beside the read-only values.

| Setting | Default | What it does |
|---|---|---|
| **Provider SMTP host** `email_config_host` | empty | The provider's mail server, such as `smtp.example.com`. |
| **Provider SMTP port** `email_config_port` | 587 | 1 to 65535. 587 goes with STARTTLS, 465 with SSL. |
| **Provider STARTTLS** `email_config_use_tls` | on | Starts plain and switches to an encrypted connection. |
| **Provider SSL** `email_config_use_ssl` | off | Encrypted from the first byte. Use one of the two: with both on, SSL is used and STARTTLS is switched off. |
| **Verify the provider's certificate** `email_config_tls_verify` | on | The relay signs in only to a server whose certificate a trusted authority issued for this host. For a private authority, set `SMTP_RELAY_CA_FILE` in the relay's environment instead of turning this off. Shown for the relay with *Entered here*. |
| **Provider SMTP username** `email_config_username` | empty | The login at the provider. |
| **Provider SMTP password** `email_config_password` | empty | Stored encrypted and never shown again. Leave it empty to keep the stored one. After changing the delivery path, type it again: the stored one is dropped. |
| **SMTP timeout (seconds)** `email_config_timeout` | empty | Seconds to wait for the provider, 5 to 300. Empty waits 60 seconds through the relay and 30 seconds direct; 1 to 4 count as 5. |

## Sender & Alerts

| Setting | Default | What it does |
|---|---|---|
| **Default from email** `email_config_default_from_email` | empty | The sender people see: one address, with a name if you like, such as `Office <office@example.com>`. Empty uses `DEFAULT_FROM_EMAIL`. |
| **Failure alert recipients** `email_config_failure_recipients` | empty | Addresses of people with an account here, separated by commas or lines, at most 10. They are warned in the site when a message could not be sent; an address without an active account gets nothing. Needs [notifications](notifications.md) on. |
| **Apply email settings** | | Saves this step without leaving it, so the test uses what you typed. |
| **Send test email** | | Sends one message to the address you type, with the applied settings. The address is not stored. A test sent without an error unlocks the features that need mail. |

## How the settings work together

The Email step is grouped as:

- **Email Delivery** — the main switch, the delivery path (Internal SMTP relay or
  Direct SMTP), where the provider settings come from (Entered here or
  Environment), and the provider preset (Entered here only);
- **Provider Server** — STARTTLS/SSL, certificate check (Internal SMTP relay
  only), host, port, credentials (Entered here only), and the timeout;
- **Sender & Alerts** — default from address, failure recipients, then the
  service status with **Apply email settings**, and the test email.

The sender accepts one email address, optionally with a display name, for example
`Office <office@example.com>`.

The first selector decides the hop. **Internal SMTP relay** is the route for
generated stacks: web and the task worker have no internet access and hand mail to
the relay service, which connects to the provider. **Direct SMTP** has DjangoLux
connect to the provider itself, from the task worker or, for the test email and
when no worker runs, from the web service. The relay's own listener is an internal
detail and never appears on the page; every other field describes the provider's
server.

The second selector decides where the provider settings come from:

| Provider settings | Delivery path | The step shows | A send uses |
|---|---|---|---|
| Entered here | either | editable provider fields; the password is stored encrypted | the stored values |
| Environment | Internal SMTP relay | read-only: the relay's host, port, encryption, user, password set or not set, certificate check | `SMTP_RELAY_*` in `.secrets/.env` |
| Environment | Direct SMTP | read-only: the web service's `EMAIL_*` settings | Django's `EMAIL_*` settings |

A generated stack's web service points `EMAIL_*` at the internal relay. There,
Direct SMTP with Environment shows a notice instead of the relay's own host and
port: mail sent that way goes through the relay with `SMTP_RELAY_*`, which the
Internal SMTP relay option shows, and a failed send names the relay's hops.

With Environment nothing is typed: the step reads what the relay or web service
will use and checks readiness against those values. The password never reaches
the page, only whether one is set. Values typed under Entered here stay stored, so
switching back restores them. When web cannot see the relay's variables (a
`compose.yml` that does not share them, see
[Deployment Configuration](../deployment-configuration.md#secret-and-email-settings)),
the panel says how to fix it and a test send is still allowed: the relay holds its
own settings.

Each choice is a Dlux selector rather than a dropdown, so every option and its
consequence is visible before it is picked. Provider presets (Gmail, Outlook /
Office 365, Amazon SES, Mailgun) prefill a provider's host, port and encryption.
When the internal SMTP relay is not listening, the relay option is locked with
the reason attached — unless it is already the stored delivery path, which is
never taken away. The page waits at most 1.5 seconds for that check; when the
stack's name resolver does not answer in time, the relay reads as not listening.
A check that finished in the last 10 seconds is reused, so a relay that has just
started can take that long to unlock.

**Verify the provider's certificate** is on by default and appears only for the
internal relay with Entered here: the relay signs in only to a server whose
certificate a trusted CA issued for the host entered. Turn it off only to accept an
unverified provider; for a provider with a private CA, give the relay that CA with
`SMTP_RELAY_CA_FILE` instead (see
[Provider certificate](../deployment-configuration.md#provider-certificate)). On the
Environment route the panel shows the relay's own check: against the system CAs,
against them and the CA file, or off (`SMTP_RELAY_TLS_VERIFY=False`). When the
running relay is a DjangoLux older than 1.16.2 (its greeting has no `cert-check`),
the panel and the switch both say the certificate is not checked, whatever is set:
that relay signs in to any certificate until the stack runs a project image built on
1.16.2 or later. Direct SMTP always verifies, against the web service's system CAs.

**SMTP timeout** is how long to wait for the provider, through the relay or
directly, on either settings route. Blank keeps the default: 60 seconds through
the relay, 30 seconds direct. Through the relay it bounds the whole delivery, and
web waits 15 seconds longer than the relay, so the relay's reason arrives first
and a send web gave up on is never delivered later.

**Apply email settings** saves the Email step, timeout included, without leaving
it; an invalid value is reported with its field label. **Send test email** then
sends with the applied configuration, which is the only way to validate the
separate relay. The test address is an argument of the test, not a setting: it is
never saved. The **Email service** status line above follows both buttons, so it shows
at once what a passed or failed test changed. A successful send verifies the exact
connection fingerprint; changing delivery path, provider settings source, host,
port, TLS/SSL, certificate check, credentials, or sender requires another test.

Saving or applying such a change [asks for your current
password](../security-dsrp-1.md#when-the-current-password-is-asked-for) once in ten
minutes, and so does switching **Forgot password?** on or off. What was typed into
the step stays while the question is open.

With provider settings from the environment, the test vouches for the provider the
environment named at the time: host, port, encryption, user, certificate check and
sender. After a change to one of them in `.secrets/.env`, the email service card
on the Options page reads **Not checked** and the dependent settings lock until a new
test passes; going back to the tested values brings the verification back, unless a
test ran in between. When web cannot see the relay's variables, a change to them is
not noticed. A changed password there is not noticed either: send a test after
changing it. Re-locking the stored secrets with
[`dlux_key`](../deployment-configuration.md#the-deployment-key) does not count as a change.

### Switching email off

**Enable email delivery** is on when an administrator turned it on, and also on a
server whose environment names a mail server, so it always says whether the site
sends. Switched off, DjangoLux sends nothing: no sign-in codes, password resets,
sign-up mails, security notices, notification emails or test emails. The connection
stays saved, and so do the switches of the features that need mail; they work again
when email is back on.

Under the switch, the step names the features that stop and counts the people who get
their sign-in code only by email. Those without backup codes cannot sign in while
email is off. An administrator in that position cannot switch it off.

When a feature has mail to send while email is off, the superusers and the
failure-alert recipients get a notification in the site, at most one a day for each
feature, and the audit log an `EMAIL_HELD` entry. Neither names the message or its
recipient. The held message is not sent later.

A project's own `django.core.mail` calls are stopped too when they go through the
internal relay. Calls that reach a provider directly are not; ask
`dlux.utils.email_switched_off()` before them.

### Ready to send

Sign-up, emailed sign-in codes, password reset and setting up email 2FA tell someone
to wait for an email, so they are offered only when mail can be expected to arrive
(`dlux.utils.email_flow_ready()`). The connection must be complete, and the internal
relay must have a login for the provider: `SMTP_RELAY_USER` and
`SMTP_RELAY_PASSWORD`. A generated stack starts without one, and the step then says
so. Some providers take mail without a login; one passed test email proves that and
opens the same features. Saving settings, the test email and notification emails do
not wait for this.

### A failed test

A failed test names the hop and the SMTP step that failed, and the likeliest fix:

| Hop | Steps |
|---|---|
| Internal relay (web to the relay service) | connect, greeting, send |
| Provider server, through the internal relay | config, connect, TLS handshake, greeting, sign-in, send |
| Provider server, over direct SMTP | connect, TLS handshake, greeting, sign-in, send |

For example, a connection that gets no answer on port 465 reads "connecting to
smtp.example.com:465 failed — no answer within 60 seconds", followed by a firewall
hint; plain SMTP against an implicit-TLS port fails at the greeting with a hint to
turn SSL on. The same text goes to the failure-alert recipients and the audit log
when transactional mail fails.

### How mail leaves

No request waits on SMTP. Email 2FA codes, password-reset links, registration
verification and notification emails are queued for the task worker
(`dlux.utils.queue_dlux_mail`, tasks `dlux.tasks.send_mail` and
`dlux.tasks.send_notification_emails`) once the request's transaction commits, and
the response returns at once. The worker claims mail before any other run and
keeps a thread for it, so mail does not wait behind backups or OCR: it leaves
about a second after the request, the worker's poll interval (see
[Task Runner](../task-runner.md#priorities)). The queued arguments of a
`send_mail` run, the code or link included, are encrypted at rest and cleared
when the run ends.

When no `dlux_worker` heartbeat is fresh, the web service sends the message itself
after the transaction commits, so a slow provider still never holds a database
transaction open. A failed send, queued or not, alerts the failure recipients
and is never an error page: the user sees the usual "sent" response and can ask
again. A failed queued send also fails its run, which the Options Tasks row
counts.

Each notification email goes to one recipient, so no recipient sees another's
address. Its notification state records `queued`, then `sent` (with
`emailed_at`), `failed` (with the error) or `held` (email was switched off in the
meantime); the failure recipients get one alert per notification, not one per address.

Queueing also makes the password-reset and registration forms answer in the same
time whether or not an account exists for the address, while a worker runs.

**Send test email** stays synchronous, from the web service: it is a
superuser's one-off check whose answer is the failed hop and step, read from the
SMTP exception as it happens. It holds one web thread for at most the SMTP
timeout.

Email 2FA, password reset, public registration, and notification-email controls are
locked until delivery is enabled and verified, unless they are on, so that they can still be turned off: saving the Email step is not enough,
a test email has to succeed. The tooltip of a locked control says whether email is
off or only untested. A passed **Send test email** verifies the connection it ran
over; saving any settings step keeps that, the Email step with the same password
still in its box included, and only changing a connection field, the password or the
provider in the environment asks for a new test. An imported settings file never carries verification: importing the
connection already in use keeps it, and importing another asks for a new test. Taking
the import back restores the verification of the restored connection, unless a later
test on it failed. Locked controls
retain their saved values. At runtime the same features need working delivery: users
are offered email 2FA on their profile only while Email 2FA is on and email can be
sent, and enabling it is refused otherwise. Local debug backends are supported too; see
[Deployment Configuration](../deployment-configuration.md) for the runtime settings.
