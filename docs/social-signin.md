# Sign in with Google and Apple

Public users can sign in, or sign up while [public registration](registration.md)
is on, with a Google or Apple account. DjangoLux is an OpenID Connect client using
the authorization-code flow. It finds, links or creates a local user from the
account's verified email, and checks every `id_token` itself.

> **Requirement.** The code exchange and the signing keys come through the
> [Composer relay](outbound-requests.md) (`signin.google.token`,
> `signin.google.keys`, `signin.apple.token`, `signin.apple.keys`), which needs
> Composer 1.12.4 or later. Without those operations the buttons stay hidden, and
> the provider's switch and fields in System Settings are disabled, keeping their
> stored values, with a tooltip on the switch saying why.

## Setting it up

Both providers are configured in **System Settings → Access & Security → Sign in
with Google and Apple**. Secrets are stored encrypted, are never shown again, and a
blank field keeps the stored one. Exports leave secrets out; after an import, enter
them again. Settings live in `extra_config['signin']`.

Register a redirect URI with each provider. The settings section shows both in
full, with a copy button, built from the address the settings page is open on, so
open it on the public address users sign in on:

```text
https://<your host>/accounts/social/google/callback/
https://<your host>/accounts/social/apple/callback/
```

The section warns when that address would be refused: not https (Apple requires
https; Google accepts http only for `localhost` testing), or not a public domain name
(an IP address, `localhost`, a single-label name or a local suffix such as `.local`,
`.lan` or `.internal`). The redirect URI each sign-in sends is built the same way
from the request, so people must reach the site on the registered address.

| Provider | What you enter | Where it comes from |
| --- | --- | --- |
| Google | Client ID, client secret | Google Cloud Console → APIs & Services → Credentials → OAuth client ID (Web application) |
| Apple | Services ID, Team ID, Key ID, private key (`.p8`) | Apple Developer → Identifiers (a Services ID with Sign in with Apple and the return URL above) and Keys (a Sign in with Apple key) |

### From the server's environment

The same values can come from `.secrets/.env` instead, so that no secret is typed on a
page or kept in the database:

| Variable | Value |
| --- | --- |
| `DLUX_SIGNIN_GOOGLE_CLIENT_ID` | Google client ID |
| `DLUX_SIGNIN_GOOGLE_CLIENT_SECRET` | Google client secret |
| `DLUX_SIGNIN_APPLE_CLIENT_ID` | Apple Services ID |
| `DLUX_SIGNIN_APPLE_TEAM_ID` | Apple Team ID |
| `DLUX_SIGNIN_APPLE_KEY_ID` | Apple Key ID |
| `DLUX_SIGNIN_APPLE_KEY_FILE` | Path of the `.p8` key file inside `web` and `worker` |

- A value set here wins over System Settings, one by one. Its field is then read-only and
  names the variable; what was stored before stays stored, unused, and applies again when
  the variable is removed. An empty variable counts as unset.
- The switches stay in System Settings: the environment never shows a button by itself.
- None of it is written to the database, so no export or backup contains it. A backup
  restored on another server needs the variables there.
- A value that is not valid, or a key file that cannot be read, keeps that sign-in off. It
  never falls back to the stored value. The settings section and the doctor
  (`security.social_signin`) name the variable.

Apple's key is a file. Save it as `.secrets/signin-apple.p8`, uncomment its line under
`volumes:` in both `web` and `worker` in `compose.yml`, and point the variable at it:

```yaml
    volumes:
      - ./.secrets/signin-apple.p8:/etc/dlux/signin-apple.p8:ro
```

```text
DLUX_SIGNIN_APPLE_KEY_FILE=/etc/dlux/signin-apple.p8
```

Then run `./start.sh`. The app's user must be able to read the file: an app that does not
run as root needs `chgrp 0` and `chmod 640` on it. Save the file before starting, because
Docker makes a folder in the place of a missing one. On an existing stack,
`./start.sh check --fix` (Composer 1.13.0 or later) adds the missing lines to `compose.yml`.

DjangoLux makes Apple's client secret itself: a JWT signed with the `.p8` key
(ES256), valid for five minutes, made fresh for each exchange.

The provider's button appears on the sign-in and sign-up pages when the provider is
switched on, every field above is filled, and the Composer agent offers both of its
operations. `DEBUG` does not change this: every exchange goes through the relay,
so a button never shows for a sign-in that could not finish.

## The flow

```text
browser  POST /accounts/social/<provider>/start/      (CSRF-protected button)
web      state, nonce and (Google) a PKCE verifier into the session; a hand-off page
browser  the hand-off page opens the provider (script, or its Continue link)
browser  signs in at the provider, comes back to /callback/
web      checks and spends the state; code into the cache; queues dlux.tasks.social_exchange
worker   relay: code -> id_token; relay: signing keys; id_token verified
browser  /continue/ waits (polls /status/), then POSTs /finish/
web      finds, links or creates the user; signs in (through 2FA when the user has it)
```

`web` and `worker` have no internet: the worker asks the Composer agent, and the
browser redirect needs no relay. Apple answers with a cross-site POST that carries
no session cookie (`SameSite=Lax`), so its callback holds that answer under the
state's digest and sends the browser on to the same address with a GET, which
does. Only the session that issued the state can claim it, once.

The start answers with a page rather than a redirect. Browsers hold the redirect
that answers a form post to the posting page's CSP `form-action`, which is `'self'`
in a generated project, so a redirect to the provider would be refused and the
button would appear to do nothing. A navigation from the page is not covered by
`form-action`, so the CSP stays as it is.

Both pages work without JavaScript: the hand-off page's **Continue** link opens the
provider, and the continue page's **Continue** button posts the same form
`dlux/auth/js/social_signin.js` submits once the worker has answered.

Every page of the flow sends `Referrer-Policy: same-origin`, so the provider and
other sites never see its addresses. `no-referrer` would break it: under that policy
a browser posts with `Origin: null`, which Django's CSRF check refuses with a 403. A
project that sets `SECURE_REFERRER_POLICY = "no-referrer"` breaks its other forms the
same way.

## What an `id_token` must pass

- Signature: RS256 only (never `none` or an HMAC), with an RSA key of at least 2048
  bits that the provider publishes under the token's `kid`. An unknown `kid`
  fetches the keys once more (at most once a minute per provider); keys are
  otherwise reused for an hour.
- `iss`: `https://accounts.google.com` (or `accounts.google.com`), or
  `https://appleid.apple.com`.
- `aud`: the configured client ID; with several audiences, `azp` must be it too.
- `exp` not passed and `iat` not in the future (two minutes of clock difference),
  and `iat` no older than ten minutes.
- `nonce`: the one this sign-in sent; `sub` present.

State, nonce and the exchange are single-use. A callback whose state does not match
the session, arrives after ten minutes, or comes back a second time is refused, and
the worker's answer is read once. Starts are limited to 30 per address per ten
minutes.

## Linking rules

| The account | Result |
| --- | --- |
| Already linked (same provider and `sub`) | Signs in, whatever the email is now. |
| Not linked, verified email matches one ordinary account | Linked to it, then signs in. The account keeps its password. |
| Email matches a staff or superuser account | Refused: those accounts sign in with their password. Nothing is linked. |
| Email matches more than one account | Refused. |
| Email missing or not verified by the provider | Refused. Nothing is linked or created. |
| Apple private relay address (`@privaterelay.appleid.com`, or `is_private_email`) | Never linked by email: matched by `sub` only, otherwise a new account. |
| No account, public registration off | Refused ("no account for this email"). |
| No account, public registration on | A new public user: email as verified, no usable password, name from the provider. `auto_login_after_verify` signs them in; `verified_pending_approval` leaves them waiting for a superuser. |

Every new account passes the registration throttle and, when
`registration_require_consent` is on, asks for agreement first. The
`PublicRegistration` row records `signup_method` (`google` or `apple`) and, when the
person agreed, `consented_at` and the policy version. The account's activation sends
`dlux.signals.public_user_activated` with `method` set to the provider: at once in
`auto_login_after_verify`, on staff approval in `verified_pending_approval`
([Activation Signal](registration.md#activation-signal)). An existing account is
never asked and sends no signal. An account with two-factor authentication still goes through its
second factor unless the browser is a trusted device. An inactive account does not
sign in.

Linked accounts are `SocialIdentity` rows (provider, `sub`, the email at linking,
whether it was an Apple relay address, last use).

A user who changes their password on the profile chooses whether to disconnect these
accounts (`disconnect_providers`). The choice appears only while one is connected,
lists each with its email, and starts ticked when an email is not the account's own,
because that one may belong to somebody else. A password set any other way (by an
administrator, through the emailed reset or with `manage.py changepassword`) always
removes the links, so a link that somebody else made does not outlive it. The next
sign-in with the same email links an ordinary account again. An Apple account behind a
relay address is never offered or removed: its link exists only on the account it
created, and no address could match it again. After a break-in, put the account's email
right first and change the password second.

## Troubleshooting

| What the user sees | Likely cause |
| --- | --- |
| No button | Provider switched off, a field missing, a variable on the server that is not valid (`python manage.py dlux_doctor --group security`), or the agent does not offer the operations: `python manage.py dlux_relay signin.google.token`. |
| "This sign-in option is not available right now." | The relay or the worker did not answer, or the stored secret cannot be read (its [key](deployment-configuration.md#the-deployment-key) changed): re-enter it. |
| "This sign-in link is no longer valid." | The callback came from another browser, took over ten minutes, or was replayed. |
| Provider error page before coming back | The redirect URI registered with the provider does not match the site's address exactly. |
