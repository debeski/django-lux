# Access & Security

Who gets in, how, and for how long.
Step 4 of [System Settings](../system-configuration.md).

![The Access & Security step of System Settings](../images/settings-access-and-security.webp)

## Sign-in and sessions

What needs mail (email 2FA, the forgotten password and public registration) can be turned on only when [email](email.md) is on and a test email was sent. One that is on stays on while mail does not work, and can always be turned off.

| Setting | Default | What it does |
|---|---|---|
| **Enable Email 2FA** `email_2fa` | off | People can protect their account with a code sent by email. Needs working [email](email.md). Codes from an authenticator app need no switch. |
| **Enable "Forgot password?"** `forgot_password_enabled` | off | A link on the sign-in page that sends a reset link by email. Needs working email. |
| **Prevent multiple active sessions** `prevent_multiple_active_sessions` | off | A new sign-in ends the person's other sessions. Apps they signed in to stay signed in. |
| **Enable login lockout** `login_lockout_enabled` | on | Stops sign-in for a while after repeated wrong passwords from one address or for one username. |
| **Lockout after (attempts)** `login_lockout_threshold` | 5 | 1 to 50 wrong tries before the lock. |
| **Counting window (minutes)** `login_lockout_window_minutes` | 15 | 1 to 1440. Wrong tries are forgotten after this long without another one, or after a successful sign-in. |
| **Lockout duration (minutes)** `login_lockout_duration_minutes` | 15 | 1 to 1440. How long the lock lasts. |
| **Enforce strong passwords** `enforce_strong_passwords` | off | New passwords need capital and small letters, a digit, a symbol and the length below. Existing passwords keep working. |
| **Minimum password length** `strong_password_min_length` | 12 | 8 to 64, while strong passwords are enforced. |
| **DjangoLux captcha on public forms** `captcha_enabled` | off | Built in: no outside service, no account and no puzzle. The browser works on a short calculation by itself, usually within a second, before sign-up, signing in with an emailed code and a password reset. Signing in with a password shows it only after two wrong passwords within 15 minutes, from the same address or for the same username. It slows automated attacks and does not prove that a person is there. These forms then need JavaScript. |
| **Sign out on browser close** `purge_session_on_exit` | off | The session lasts until the whole browser is closed. Closing one tab does not end it. |
| **Sign out after inactivity** `inactivity_timeout_enabled` | off | Ends a session nobody uses. A countdown warns first. |
| **Inactivity timeout (minutes)** `inactivity_timeout_minutes` | 10 | 1 to 1440. |

The lockout, password and inactivity numbers are greyed out while their switch is off, and keep their values.

## Emailed codes

| Setting | Default | What it does |
|---|---|---|
| **Code lifetime (minutes)** `email_code_lifetime_minutes` | 5 | 1 to 60. How long an emailed code works. |
| **Wrong tries per code** `email_code_max_attempts` | 3 | 1 to 10. After that the person asks for a new code. |
| **Resend wait (seconds)** `email_code_resend_cooldown_seconds` | 60 | 10 to 3600 between two codes, or two sign-up links, for the same person. |

## Client IP

The address written into the activity log, the device list and the sign-in limits. Choose the header your own proxy sets.

| Setting | Default | What it does |
|---|---|---|
| **Client IP Source** `client_ip_mode` | X-Forwarded-For | *Auto-detect* tries the first address in X-Forwarded-For, then X-Real-IP, `CF-Connecting-IP` and the connection. *X-Forwarded-For* reads the proxy chain without the trusted hops. *Direct Connection* takes the address that connected, for a site without a proxy. *X-Real-IP* is the single value nginx sets. *Cloudflare* reads `CF-Connecting-IP`. *Custom Header* reads the header you name. When the chosen header is missing, every choice falls back to X-Forwarded-For, X-Real-IP, then the connection. |
| **Trusted Proxy Hops** `client_ip_trusted_proxy_hops` | 1 | 0 to 8 proxies of your own, counted from the right of the chain. Shown for X-Forwarded-For. |
| **Custom Header Name** `client_ip_custom_header` | empty | The header to trust, stored with `HTTP_` in front and with that 255 characters at most. Shown for Custom Header. |

## Public registration

Everything below the first switch is greyed out while it is off, with its value kept.

| Setting | Default | What it does |
|---|---|---|
| **Enable Public Registration** `public_registration_enabled` | off | Visitors can ask for an account. Their email address is always checked, so working email is needed. See [Registration](../registration.md). |
| **Sign-up method** `registration_method` | Password and link | *Password and link*: people choose a password and confirm their address from a link. *Emailed code*: they sign up and sign in with a six-digit code and have no password. |
| **Registration Activation Mode** `registration_activation_mode` | Auto-login after verification | *Auto-login after verification* lets the person in as soon as the address is confirmed. *Verified pending approval* waits until a superuser approves the account. |
| **Enable Registration Throttles** `registration_throttle_enabled` | on | In one hour, at most 10 sign-ups, resent links or emailed sign-in codes from one address and 3 for one email; new Google and Apple accounts count too. The resend wait above always applies. |
| **Enable registration honeypot** `honeypot_enabled` | on | A hidden field that only a robot fills in; what it sends is dropped. |
| **Require agreement to sign up** `registration_require_consent` | off | A box people must tick to agree to the policies below. It needs a terms or privacy policy, as a link or as text. |

## Privacy and consent

| Setting | Default | What it does |
|---|---|---|
| **Privacy policy URL** `privacy_policy_url` | empty | Link to your policy, shown on the sign-in and sign-up pages: an `http(s)://` address, `mailto:`, or a path of this site that starts with `/`. Not used when the text is pasted below. |
| **Terms of service URL** `terms_url` | empty | Link to your terms, shown beside it, in the same forms. Not used when the text is pasted below. |
| **Terms text** `terms_text` | empty | The terms themselves, one field for each language, in Markdown, up to 50,000 characters. DjangoLux then serves the page. |
| **Privacy policy text** `privacy_policy_text` | empty | The same for the privacy policy. |
| **Privacy notice text** `privacy_notice_text` | empty | A short line beside the policy links, such as what you collect and why. Empty shows only the links. |
| **Policy version** `registration_policy_version` | empty | A label, such as a date, stored with each agreement. Change it when the terms change. |

## Sign in with Google and Apple

See [Sign in with Google and Apple](../social-signin.md) for where each value comes from. The section shows the redirect address to copy into each provider. It needs Composer 1.12.4 or later; without its agent the fields are locked. A provider that is on needs all of its fields, here or in the server's environment; they are greyed out while its switch is off.

| Setting | Default | What it does |
|---|---|---|
| **Sign in with Google** `signin_google_enabled` | off | Shows *Continue with Google* on the sign-in page, and on the sign-up page when people sign up with a password. New accounts need public registration. |
| **Google client ID** `signin_google_client_id` | empty | The OAuth web client ID from Google Cloud Console. |
| **Google client secret** `signin_google_client_secret` | empty | Its secret. Stored encrypted, never shown again. Leave it empty to keep the stored one; the bin in the field removes it at once, after a second click. |
| **Sign in with Apple** `signin_apple_enabled` | off | Shows *Continue with Apple*, in the same places. |
| **Apple Services ID** `signin_apple_client_id` | empty | The Services ID set up for Sign in with Apple. |
| **Team ID** `signin_apple_team_id` | empty | Your 10-character Apple Developer Team ID. |
| **Key ID** `signin_apple_key_id` | empty | The 10-character ID of the key. |
| **Apple private key (.p8)** `signin_apple_private_key` | empty | The contents of the key file. Stored encrypted, never shown again, and removed with the bin as above. |

A field that is empty here and set in the server's environment uses that value and says so.

## Choosing the client IP source

Configure client-IP resolution to match the proxy chain you control:

- **Proxy-aware X-Forwarded-For** is the default; set trusted proxy hops to the
  number of trusted hops at the right of the chain. The bundled Caddy passes on
  forwarded addresses only from the proxies `DLUX_FRONT_PROXY` trusts (see
  [Getting Started → Behind a Front Proxy](../getting-started.md#behind-a-front-proxy--tls-terminator)).
- **Direct** uses `REMOTE_ADDR` for a directly exposed web service.
- **X-Real-IP**, **Cloudflare**, and **Custom header** select an explicit source.
- **Auto-detect** is a compatibility fallback, not a substitute for correctly
  configuring a reverse proxy.

All modes retain a guarded fallback rather than returning an empty address. See
[Getting Started](../getting-started.md#behind-a-front-proxy--tls-terminator) for the
required front-proxy headers.

Changing the forgotten password link, or a stored Google or Apple secret, asks for your own password
unless you typed it in the last ten minutes; see [DSRP-1](../security-dsrp-1.md#when-the-current-password-is-asked-for).
