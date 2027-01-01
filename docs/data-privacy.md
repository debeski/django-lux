# Data & Privacy

> **Not legal advice.** This page documents what personal data DjangoLux
> stores so that *you*, the operator, can meet your own obligations.
> Data-protection law is jurisdiction-specific (GDPR/UK GDPR, CCPA/CPRA, PIPEDA,
> LGPD, and local/public-sector rules). Confirm your obligations with your own
> counsel or Data Protection Officer.

## Who is responsible

DjangoLux is a **platform**. Under GDPR-style law the legal duties — publishing a
privacy notice, having a lawful basis, capturing consent where required, and
handling access/deletion requests — fall on the **data controller**: the
organization that deploys DjangoLux and decides why it processes user data. The
platform cannot write a legally-correct notice for your deployment because it
does not know your identity, purposes, retention, processors, or jurisdiction.
What it does provide are the hooks to disclose and (optionally) capture consent —
see [Operator controls](#operator-controls-what-djangolux-gives-you).

## Transparency vs. consent

Most of what DjangoLux collects is **security / operational** data. For that kind
of processing the usual lawful basis is **legitimate interest, legal obligation,
or contract — not consent**. You generally should *not* gate audit logging or
brute-force protection behind an opt-in checkbox. What you *do* owe is
**transparency**: a privacy notice telling users what is collected and why.
DjangoLux's cookies are all **essential** (session, CSRF, signed device-trust,
presence, and a ten-minute note that the password was typed), which typically do
not require a cookie-consent banner. Consent mainly matters if you add
optional/marketing/analytics processing on top — which DjangoLux does not do.

## Personal data DjangoLux stores

| Area | Model / store | Data |
| --- | --- | --- |
| **Profile** | `Profile` | Phone number, profile picture (redrawn on upload: no location, camera or other hidden data), per-user preferences and [pins](pins.md), 2FA flags, encrypted TOTP secret, hashed backup codes, email-verification timestamp |
| **Managed images** | `ManagedAsset` | Logos, backgrounds and the pictures of project records; name, checksum and the user who uploaded it. An upload loses its location, camera and other hidden data before it is stored; a file adopted from a project's field keeps what it holds. A project's own file fields store what they are given unless the form [asks for clean pictures](ui-integration.md#picture-fields), and one that keeps the original beside it holds that data on purpose |
| **Activity / audit log** | `ActivityLog` | Actor (user), action, category (user/system/audit), model + object identity, document number, **IP address**, timestamps. Sensitive field values are masked; audit rows are append-only |
| **Known devices** | `UserKnownDevice` | Per-user device history keyed by a **signed, hashed** first-party device cookie — device label, **IP address list**, **user-agent list**, first/last seen |
| **Trusted devices (2FA)** | `TrustedDevice` | Hashed device token, session key, device label, **IP address**, **user agent**, expiry (30-day 2FA trust) |
| **Presence / online status** | `UserPresenceSession` | Per-user last-seen, device label, **IP address list**, **user-agent list** |
| **Sessions** | Django cache, with a copy in `django_session` | Who is signed in, and the device label data of that session: **IP address**, **user agent**, first/last seen. Visitors who are not signed in get a session only when a page needs one. Emptied at sign-out; the row itself is deleted once a day after expiry (`SESSION_COOKIE_AGE`) |
| **Login lockout** | Django cache (not the DB) | Rolling per-**IP** and per-**username** (normalised) failed-attempt counters with the time each ends, lock keys, a per-account counter for each browser that signed in before (keyed by the hash of its device cookie), and a once-a-day marker for the account's lock notification; all expire on their own |
| **2FA limits** | Django cache (not the DB) | Per-IP and per-account wrong-code counters and the last accepted TOTP time step per account; expire within minutes |
| **Public form limits** | Django cache (not the DB) | Per-form POST counters keyed by a `SECRET_KEY`-keyed HMAC of the client address (IPv6: its /64), never the address itself; expire a few seconds after their window ends |
| **Google and Apple sign-in** | `SocialIdentity` | Provider, the account's subject identifier, the email at linking, whether it was an Apple private relay address, last use (only when a user signs in that way) |
| **Linked devices** | `LinkedDevice`, `ClientGrant` | On which device a person uses which app: the device's name, model and system and the app's version, as the app sent them, a random device ID, since when, last use, and digests of the token and of one-time codes, never the values. No IP address. Deleted when the device is signed out |
| **Signed-out devices** | `SignedOutToken` | The digest of a token that was ended on purpose, and when. Names neither person nor device; kept for good, so that a device which comes back online erases its copy |
| **Public registration** | `PublicRegistration` | Email, hashed verification token, **IP address**, **user agent**, sign-up method, consent time and policy version, activation/approval metadata (only when public registration is enabled) |
| **Notifications** | `DluxNotification` | User-facing event content and target metadata, delivered only through per-recipient state after scope and view-permission checks |

Client-IP resolution (which header DjangoLux trusts for the IP addresses above) is
itself configurable in step 4, **Access & Security**, of
[System Configuration](system-configuration.md).

## Retention

- **Activity logs** have configurable retention/pruning per category
  (System Settings → logging); **audit** rows are kept by default (retention `0` =
  keep forever) and are never auto-pruned unless you set a retention window. The worker
  deletes what is older than its window once a day.
  An update entry keeps the old and new value of each changed field, masked for
  secret-looking names. A setting stored as one JSON value (System Settings'
  `extra_config`, `email_config` and the rest) is logged whole, with the secrets
  inside it masked: text under an `encrypted_*`, private-key, API-key or
  secret-looking key, and any sealed (Fernet) value wherever it appears. A removed
  secret logs as empty. Every `migrate` also masks the sealed values in System
  Settings entries already stored (audit entries are never changed), and the log
  pages mask them in any entry they show. A model with `dlux_log_values = False` keeps only the
  changed field names and the record's number
  ([Developer Guide](developer-guide.md#rows-that-belong-to-one-user)).
- **Trusted devices** expire after 30 days; users can revoke device trust and
  individual sessions from Devices on their [Account page](account-page.md).
- **Linked devices** stay until they are signed out. A device that was not used for the
  app's number of days must sign in again and keeps its row, so that it can still be
  signed out.
- **Login-lockout** counters live only in the cache and expire automatically.
- **Public form limit** counters live only in the cache and expire a few seconds
  after their window ends (one hour unless the form sets another).

## Data subject rights (what already helps)

- **Access/export**: the per-user **User Report** (`/sys/users/<pk>/report`) and
  the activity-log views expose a user's recorded activity; system settings export
  is available for operators.
- **Rectification**: users edit their own profile; staff can edit users.
- **Erasure**: deleting a user cascades their profile/devices/presence; audit rows
  are intentionally durable — decide your audit-retention policy accordingly.
- **Session/device control**: users can revoke trusted devices and active sessions
  themselves.

There is not yet a one-click "export all my data / delete my account" self-service
flow; if you need that for your jurisdiction, build it on top of the surfaces
above (or ask for it as a feature).

## Operator controls (what DjangoLux gives you)

Configure these in **System Settings → Access & Security → Privacy & Consent**
(or via `DLUX_CONFIG['registration_config']`):

| Setting | Key | Effect |
| --- | --- | --- |
| Privacy policy URL | `privacy_policy_url` | When set, a small privacy line/link appears on the **sign-in and sign-up** pages |
| Terms of service URL | `terms_url` | Optional link shown alongside the privacy policy (and in the consent line) |
| Terms text / Privacy policy text | `terms_text` / `privacy_policy_text` | The policy pasted as Markdown, one box per language (`{"en": "...", "ar": "..."}`, up to 50,000 characters each). DjangoLux shows it at `/policies/terms/` or `/policies/privacy/`, and every link to that policy points there instead of the URL |
| Privacy notice text | `privacy_notice_text` | Optional short sentence shown with the privacy link on the auth pages |
| Require agreement to sign up | `registration_require_consent` | Adds a **required** "I agree to the Terms & Privacy Policy" checkbox to every public sign-up path |
| Policy version | `registration_policy_version` | Optional label (up to 64 characters, such as a date) stored with each sign-up's agreement as `PublicRegistration.consent_policy_version`; change it when the policy changes |

Each sign-up stores `PublicRegistration.consented_at` when the person agreed,
whether or not agreement was required, so you can show who agreed to which
version and when.

DjangoLux ships **no legal text** — you supply each policy, either as a URL or as
pasted text. Pasted text wins over the URL for that policy. The policy page shows
the visitor's language, or another language's text when theirs is empty, and
renders Markdown with the same escaping renderer as the login hero message; it opens
in a new tab, and it returns 404 when nothing is pasted.

The privacy line renders only when you set a policy or notice text; the consent
checkbox appears only when you enable it and only affects public sign-up. System
Settings will not save **Require agreement to sign up** unless at least one policy
is set, as a URL or pasted text. The consent line names and links whichever
policies are set; if none are (an imported configuration, say), it reads "I agree
to the terms and privacy policy" without links.

## Recommended baseline

1. Publish your own privacy policy: set `privacy_policy_url` (and `terms_url`), or
   paste the text in `privacy_policy_text` (and `terms_text`).
2. Decide your **activity-log/audit retention** and set it deliberately.
3. If your jurisdiction/users need it, enable `registration_require_consent`.
4. Have your legal/compliance function review the above for your jurisdiction.
