# Public Registration Playground

Public registration is a core Dlux playground feature. It is disabled by
default and separate from optional SSO.

## What It Does

![The sign-up page of a language school with a consent box and Google and Apple buttons](images/sign-up.webp)

When enabled, anonymous users can request a local Dlux account at:

```text
/accounts/register/
```

The form asks for email, password, and optional first/last name. Dlux
generates the username internally. The account is created inactive, a
verification token is stored hashed only, and the user must verify email before
the account can become usable.

Public registration supports two activation modes:

| Mode | Behavior |
| --- | --- |
| `auto_login_after_verify` | Email verification activates the local user and signs them in. |
| `verified_pending_approval` | Email verification keeps the user inactive until a superuser approves them. |

Pending approvals are managed at:

```text
/sys/registrations/
```

Approve and reject actions are POST-only and superuser-only.

![Pending registrations with Approve and Reject beside each person](images/registrations.webp)

Users created through this path are marked as public-registration-originated in Dlux runtime surfaces so operators can distinguish them from manually created local accounts.

## Sign-up Methods

`registration_method` (System Settings → Access & Security, beside the
activation mode) picks how public users sign up:

| Method | Behavior |
| --- | --- |
| `link` | The form above: password, then a verification link. |
| `email_code` | Passwordless: email, then a 6-digit emailed code that creates the account or signs it in. `/accounts/register/` redirects to `/accounts/email-code/`, and the sign-in page has a button for it. |

### Emailed-code sign-up and sign-in

```text
/accounts/email-code/           email address (+ honeypot)
/accounts/email-code/verify/    the 6-digit code
/accounts/email-code/resend/    POST: a new code after the resend wait
/accounts/email-code/consent/   agreement, only for a new account when required
```

After a right code:

| The address belongs to | Result |
| --- | --- |
| Nobody | A new account: inactive user with no usable password, `PublicRegistration` with `signup_method='email_code'`, verified, no link token. It is activated and signed in, or waits for approval in `verified_pending_approval` mode. When `registration_require_consent` is on, the consent step comes first, valid for 10 minutes. |
| An active public-registration user | Signed in. A user with 2FA still goes through the second factor unless the device is trusted. |
| A link sign-up still waiting for its link | Verified, as if the link had been opened. |
| A sign-up waiting for approval | The pending-approval page. |
| Staff, superusers, internal accounts, rejected or deactivated users | No code is sent; after any code the page says to sign in with a password. |

No user is created before the code is right. The code is the 2FA emailed code:
hashed in the cache, keyed by a keyed HMAC of the address, with the System
Settings `email_code_lifetime_minutes`, `email_code_max_attempts` and
`email_code_resend_cooldown_seconds`.

The visitor returns to the page they came for. The sign-in page passes its `next`
to the button, and a link of your own can do the same:
`/accounts/email-code/?next=/claim/42/` (`/accounts/register/?next=` passes it on).
It holds through the code, the consent step and the second factor, and only an
address on this site is accepted. Without it the sign-in ends on the user's home
page.

Every address gets the same answer: the page, the redirect and the resend wait
are the same for a new address, an existing account, an address that cannot use
codes and a throttled one. Sends are limited per address and per IP by the
registration throttle (`registration_throttle_enabled`) and by the 2FA send limit;
wrong codes count against the 2FA verify limit per IP, which then refuses even the
right code until the window ends.

### Sending the link again

`/accounts/register/sent/` offers a POST form to `/accounts/register/resend/`.
After the resend wait (`email_code_resend_cooldown_seconds`, counted from the
sign-up), it sends a new link to a pending link sign-up for that address; the old
link stops working. The answer is the same for every address.

## Consent On Every Sign-up Path

Every sign-up path (the link form, and any path a project or a later DjangoLux
feature adds) calls one helper before it creates a user:

```python
from dlux.auth.registration import RegistrationConsentRequired, registration_consent

try:
    consent = registration_consent(agreed)  # agreed: the person ticked the box
except RegistrationConsentRequired:
    ...  # registration_require_consent is on and the box was not ticked
registration, token = PublicRegistration.create_for_user(..., consent=consent, signup_method='...')
```

It enforces `registration_require_consent` and returns the record that
`PublicRegistration` stores: `consented_at` (set whenever the person agreed,
required or not) and `consent_policy_version`, copied from the System Settings
`registration_policy_version` at that moment. `signup_method` names the path
(`link` for the form above, `email_code` for emailed codes). The email-code path
asks for agreement after the code and before it creates the account.

## Activation Signal

`dlux.signals.public_user_activated` is sent once when a public user becomes
active, whatever the path: link verification in `auto_login_after_verify` mode,
staff approval in `verified_pending_approval` mode, or another sign-up path. A
project connects to it to set up its own records without knowing the path:

```python
from django.dispatch import receiver
from dlux.signals import public_user_activated

@receiver(public_user_activated)
def create_customer(sender, user, method, registration, request, **kwargs):
    ...
```

| Argument | Value |
| --- | --- |
| `sender` | `PublicRegistration` |
| `user` | The activated user, already `is_active` |
| `method` | The sign-up path, from `PublicRegistration.signup_method` (`link`, `google`, `apple`, …) |
| `registration` | The `PublicRegistration` row |
| `request` | The request that activated the user, or `None` |

Every path activates through
`dlux.auth.registration.activate_public_registration(registration, request=None)`
(the same as `registration.activate(request=None)`).
It claims `PublicRegistration.activated_at` with one conditional update, so a
second call (a double-clicked link, a repeated approval) returns `False` and
sends nothing. When an administrator has switched the account on in the meantime, its
link closes the registration, changes nothing on the account and signs nobody in: the page
says to sign in. Receivers run inside the activation transaction: an exception in a
receiver rolls the activation back and reaches the caller.

## Required Email Setup

Public registration requires Dlux email delivery. Until it is ready the sign-in
page shows no sign-up link or emailed-code button, and the sign-up form answers
that email delivery is not configured. An internal relay without a provider login
is not ready until a test email has passed; see
[Ready to send](settings/email.md#ready-to-send).

Setup/System Settings
step 3 includes an **Email delivery** subsection with two independent choices:

| Choice | Behavior |
| --- | --- |
| Delivery path: `direct` | DjangoLux connects to the SMTP provider itself, from the task worker (or web when no worker runs). Use this when those services have egress to the SMTP host. |
| Delivery path: `relay` | DjangoLux sends to the generated internal `smtp-relay:1025` service. Use this when web and the worker are isolated and only the relay has internet egress. |
| Provider settings: Entered here (`encrypted_db`) | The provider server is entered on the step and the SMTP password is stored encrypted in `SystemSettings.email_config`. This works with both direct delivery and relay delivery. Exports include only a redacted “password configured” marker, so imported setups must re-enter the secret. |
| Provider settings: Environment (`env`) | The provider comes from the deployment: the relay's `SMTP_RELAY_*` variables, or the web service's `EMAIL_*` settings for direct delivery. The step shows them read-only and asks only for the sender, which defaults to `DEFAULT_FROM_EMAIL`. |

See [System Configuration](settings/email.md#email-delivery) for the step
itself. Direct delivery with environment settings reads the standard Django email
settings:

```text
EMAIL_BACKEND
EMAIL_HOST
EMAIL_PORT
EMAIL_USE_TLS
EMAIL_USE_SSL
EMAIL_HOST_USER
EMAIL_HOST_PASSWORD
DEFAULT_FROM_EMAIL
```

In production, use a real email backend with `EMAIL_HOST`,
`EMAIL_PORT`, and `DEFAULT_FROM_EMAIL`. In local `DEBUG=True` testing,
console, locmem, and file-based backends are accepted.

Generated Docker projects default to an internal SMTP relay so the `web` and
`worker` containers can remain on the internal Docker network. The app talks to
`smtp-relay:1025`; only the `smtp-relay` service joins the public network for
outbound SMTP egress, and the scaffold does not publish an inbound relay port.
The relay's provider can live in `.secrets/.env`:

```text
DEFAULT_FROM_EMAIL
SMTP_RELAY_HOST
SMTP_RELAY_PORT
SMTP_RELAY_USE_SSL
SMTP_RELAY_USE_TLS
SMTP_RELAY_USER
SMTP_RELAY_PASSWORD
SMTP_RELAY_TLS_VERIFY
SMTP_RELAY_CA_FILE
```

With this layout, choose delivery path `Internal SMTP relay`, then either
provider settings `Environment`, which uses those variables with nothing typed,
or `Entered here` with the provider server, for example Gmail host
`smtp.gmail.com`, port `587`, STARTTLS, SMTP username, app password, and
default-from address. The web and worker containers still send only to the
internal relay listener; the relay loads the step's settings on each delivery.
If web and the worker can reach the SMTP server directly, choose delivery path
`Direct SMTP`; both provider settings sources work in that mode.

The setup/System Settings security step refuses to enable public registration
or email 2FA when the selected Dlux email delivery path and secret storage
are not ready. Dlux-owned transactional mail uses this package-owned
configuration through helpers; it does not force the host project’s unrelated
Django email behavior to change.

## Security Defaults

- Email verification is mandatory.
- Consent is enforced and recorded on every sign-up path (see above).
- Verification tokens are generated with `secrets` and stored as SHA-256 hashes.
- Duplicate email signup returns the same generic sent page and does not reveal
  whether an account exists.
- Registration uses cache throttles by IP and email when
  `registration_throttle_enabled` is enabled.
- The form includes a hidden `website` honeypot field; a filled honeypot silently
  returns the generic sent response. The trap is gated by `registration_config.honeypot_enabled`
  (default on), toggleable from *System Settings → Security* — disable it and the
  bounce is skipped.
- With `captcha_enabled` on, every sign-up form, both resend forms and the emailed
  code form carry the captcha described in
  [DSRP-1](security-dsrp-1.md#rate-limiting--session-controls). A filled trap field
  still gets the generic sent response without the check.
- Publicly registered users are not automatically assigned a generated scope by
  Dlux scope auto-creation.
- Login accepts username or email only when public registration is enabled.
- Email verification, readiness checks, and public registration all use the same Dlux email delivery contract as email 2FA.

## Google And Apple

With [Sign in with Google and Apple](social-signin.md) configured, the sign-in and
sign-up pages also offer those providers. A new account made that way skips the
verification email (the provider verified the address), follows the same activation
mode, consent setting and throttle, and has no usable password.

## Relation To SSO

Public registration creates local users in the deployed Dlux project. It
does not create SSO client-originated registration APIs and does not change the
optional SSO provider/client packages.

SSO remains admin-provisioned for now: connected projects receive identities
through OIDC after a provider-side user and per-client role exist. Public
registration is the first local account-signup path that can later support a
broader identity-provider workflow.
