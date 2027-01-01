# DSRP-1 Security Standard

DSRP-1, the Dlux Secure Runtime Policy, is the active security contract for
runtime-exposed Dlux surfaces. It exists so visual affordances, direct URL
access, AJAX endpoints, and state-changing flows all agree on the same backend
authorization decision.

## Core Rules

- UI visibility is never the only control. Every protected route or action must
  enforce the matching backend authorization rule.
- Direct URL access, sidebar discovery/rendering, dashboard shortcuts, user-hub
  shortcuts, modal CRUD, context actions, diagnostics, setup/security flows, and
  2FA mutators must use the same permission intent.
- Prefer shared helpers and internal permission tokens resolved by
  `user_matches_permission_token()` over ad hoc `is_staff` checks.
- State-changing security flows must be POST-only unless the endpoint is
  explicitly read-only.
- Runtime HTML must not rely on inline CSS, inline `style=` attributes, or
  executable inline JavaScript unless there is a documented unavoidable need.
  Prefer dedicated static assets plus `json_script` or `data-*` bridges so CSP
  can stay strict and consistent across Dlux surfaces.
- Diagnostics and system-wide configuration surfaces are privileged-only, while
  authenticated users may retain their own personal preference controls.
- Sensitive stored security material must be hashed or externally protected
  where practical; Dlux backup codes are hashed at rest.
- All user-facing UI strings must be resolved through the DjangoLux translation catalogs. Hardcoded English or Arabic literals are prohibited in Python, templates, and JavaScript to ensure consistent localization and prevent information leakage via untranslated internal labels.

## Applied Dlux Measures

- Pages hand their scripts only `CLIENT_CONFIG_KEYS` (`window.DLUX_CONFIG`: theme,
  fonts, password rules, inactivity timeout). The system configuration, with mail
  transport, lockout thresholds, backup and proxy settings, stays server-side for
  every visitor, signed in or not.
- The generic detail modal escapes stored values. Only markup DjangoLux builds
  itself (download links, boolean icons) is marked safe. A model's
  `extra_detail_fields` row with `is_html` renders unescaped, so its value is built
  with `format_html()`, never from raw input.
- XLSX exports (`fetch_excel()`, Export Entries, user reports) write strings as
  text cells through `append_text_safe_row()`, so a stored value, activity-log
  entry or user agent that starts with `=` never becomes a formula.
- Browser code that builds markup keeps data text. The section manager's View and
  blocked-Delete modals escape record names, field values and related rows;
  row-action labels and dynamic-modal errors are set as text; the shared Markdown
  renderer (`dlux/helpers/markdown/js/main.js`, used by the login hero and pasted
  policy pages) escapes quotes, so a link URL cannot leave its `href`. Superuser- and
  staff-editable values are escaped too: sidebar and navbar builder entries,
  language names in the translation matrix, the permissions tier preview (tier,
  scope name, badges, capabilities, warnings), and translated labels placed beside
  an icon or spinner. `dlux/tests/test_js_html_sinks.py` guards these scripts.
- Stored files follow the app's authorization (stack schema 4). The proxy asks `/sys/files/media-access/` before serving any `/media/` file outside the public folders, so a direct link to a registered document file reaches only users who may view the document, and backups, protected assets and file history are never served from `/media/`. Backups are recognised by the backup folder configured now (read per request), by the backup records' own paths and by the `.dlb` suffix, so a custom or changed backup folder stays private; the backup folder can't be a public one, and uploaded restore files get unguessable names. See [Stored files](deployment-configuration.md#stored-files-media).
- The generated proxy applies the Fetch Metadata resource isolation policy
  (`cross_site_request`): what another site's page makes a browser request in the
  background (images, scripts, `fetch()`, form posts, `<object>`/`<embed>`) gets a
  403 before it reaches the app. Links from other sites, same-site requests and
  clients without `Sec-Fetch-*` headers pass, and static files and public media
  stay open to other sites. `composer check` warns (`fetch-metadata`) when a
  stack's proxy lacks it. See
  [Cross-site requests](deployment-configuration.md#cross-site-requests-fetch-metadata).
- The internal SMTP relay verifies its provider before signing in: the
  certificate must chain to a system CA or to one in `SMTP_RELAY_CA_FILE` and name
  the host dialled, over SSL and STARTTLS. A failure stops the delivery before any
  credential is sent and reports step `tls`, reason `certificate`. Turning the
  check off is a deliberate setting (`SMTP_RELAY_TLS_VERIFY=False`, or the Email
  step's switch, which a POST can clear only together with the marker the step
  renders beside it), and the relay logs a warning on every delivery made without
  it. See [Provider certificate](deployment-configuration.md#provider-certificate).
- Dynamic modal manager/delete views enforce backend authorization for model,
  user, and profile surfaces.
- Table row context-menu actions are permission-filtered server-side
  (`filter_context_actions`): each action declares its required permission and is
  omitted from the emitted `data-dlux-actions` JSON when the user lacks it, so the
  **Delete** entry only appears for holders of `delete_<model>` (matching the
  delete view's own 403 gate). The `manage_sections` override applies only to
  actions explicitly flagged `section_action` and never bypasses per-model
  delete/change permissions on generic data grids. `delete_<model>` permissions
  are assignable from the grouped permission UI so deletion can be delegated;
  sensitive `auth`/internal-`dlux` deletes stay non-assignable.
- Shared modal/runtime helper scripts are shipped as external static assets.
  Scripts that arrive in modal markup run under the page's nonce only when they
  carry the nonce of the response that delivered them (see
  [Content Security Policy](#content-security-policy)).
- User directory, user detail, reset-password, activity-log, section-management,
  dashboard, user-hub, and sidebar surfaces use helper-backed authorization.
- Changing another user requires that the target does not outrank the actor
  (`can_modify_target_user()`), and generic reads of user rows — autofill details,
  last entry, data search — stay within the user directory's tiers
  (`restrict_user_rows()`).
- Rows that belong to one user: the project's row filters
  (`dlux.access.register_modal_queryset_filter()`) apply to the dynamic modal, the
  stored-file routes, autofill details, last entry and data search alike, and a
  filter that raises shows no row. A model with `dlux_log_values = False` keeps its
  field values and record text out of the activity log
  ([Developer Guide](developer-guide.md#rows-that-belong-to-one-user)).
- Fields that need a permission of their own: `dlux_field_permissions` on the model is asked
  by every general reader of records, through `dlux.utils.hidden_fields()`
  ([Developer Guide](developer-guide.md#fields-that-need-a-permission)). A new reader asks it too.
- Global search follows links only as far as the person sees: visible link, visible field, a row they
  may read, and without the view permission nothing but the record's shown name
  ([Links](search.md#links-that-the-search-at-the-top-follows)).
- The order of a model's records (`dlux_save_order`) is POST-only, exists only for models that
  declare `dlux_order_field`, and asks for the change permission, the order field's own
  permission, the scope and the row filters
  ([Save order](ui-integration.md#save-order)).
- Built-in system sidebar entries use internal permission tokens:
  `__dlux_user_directory__`, `__dlux_activity_log__`, `__dlux_sections_view__`,
  `__dlux_sections_manage__`, and `__dlux_authenticated__`.
- Staff management follows the documented Superuser, Global Staff, Central Staff,
  and Scoped Staff tiers.
- 2FA enable/setup/disable/resend/backup-code mutators are POST-only and backup
  codes are hashed. Email OTPs are generated with `secrets` and stored hashed in
  cache with short TTL and attempt limits. Email OTPs can be automatically
  delivered on login to reduce challenge friction.
- Profile session revocation is POST-only and restricted to sessions belonging
  to the current authenticated user. "Trusted" status can be applied to a session
  for 30 days to bypass 2FA challenges on the same browser, and untrusted
  sessions cannot revoke trusted sessions. When configured, a newly trusted
  session can revoke every other active session for that user.
- User Reports are sensitive audit surfaces. The full report (devices, IP
  addresses, user agents, sessions, e-mail) must remain backend-gated by
  user-directory access, target-management access, and activity-log access.
  A General Reports viewer (`dlux.view_reports`) gets only the *activity* view
  of a user the reports page lists to them (`user_report_access()` →
  `activity`): identity basics and report-eligible actions within their report
  scope; the sensitive sections are never queried for that view.
  Durable non-auth device grouping uses a signed first-party cookie stored only
  as a hash and must not be treated as authentication or trusted-device proof.
- Client IP resolution is centralized and configurable (direct, header, or
  proxy-aware) to ensure security logs and throttles remain accurate across
  varied deployment environments.
- Public registration is disabled by default, SMTP-gated, email-verified before
  activation, protected by cache throttles plus a honeypot, and uses hashed
  verification tokens only.
- Public registration approval/rejection is superuser-only and POST-only.
- Options diagnostics are restricted to superusers and Global Staff; ordinary
  authenticated users keep personal preference controls and receive no
  diagnostic context values.
- All new security surfaces (2FA, Trusted Devices, IP resolution) strictly
  follow the translation-first policy, utilizing the Dlux translation
  catalogs for all user-facing copy and challenge messages.
- Inline updater state is readable only to superusers/Global Staff; check/apply/
  rollback mutations are superuser-only CSRF-protected POSTs, and apply/rollback
  also require the [current-password guard](#when-the-current-password-is-asked-for) and
  emit audit events.

## Content Security Policy

Generated projects send this policy from `config/settings.py` (django-csp):

| Directive | Sources |
| --- | --- |
| `script-src` | `'self'`, the request's nonce (`[SELF, NONCE]`) |
| `style-src` | `'self'` |
| `default-src`, `frame-ancestors`, `form-action`, `base-uri` | `'self'` |
| `object-src` | `'none'` |
| `img-src` | `'self'`, `data:`, `blob:` |
| `font-src` | `'self'`, `data:` |
| `connect-src` | `'self'`, `BASE_URL`, the ScanLink tray origins |

`base-uri 'self'` keeps injected markup from adding a `<base>` element that would
repoint the page's relative script URLs, and `object-src 'none'` refuses plugin
content outright instead of leaving it to `default-src`.

Scripts run only from the site or inline with `nonce="{{ request.csp_nonce }}"`.
There is no `'unsafe-inline'` or `'unsafe-eval'` in `script-src`, so markup injected
into a page cannot run script, and neither can an inline `on…=` handler or a
`javascript:` URL. DjangoLux needs neither source: its templates have no inline
scripts, its JavaScript never calls `eval`, `new Function` or string timers, and
PDF.js runs with `isEvalSupported: false`. Scripts it adds at run time (asset
bundles, the strings script) carry the page's nonce.

DjangoLux pages need no inline style either, so `style-src` is `'self'` alone.
Templates carry no `<style>` blocks or `style=""` attributes, and scripts never hand markup with `style=` to `innerHTML` or call
`setAttribute('style', …)`; they style through the CSSOM (`el.style.x = …`,
`style.setProperty()`), which `style-src` does not govern. The font and theme
registry rules come from the `/sys/api/styles/<version>.css` stylesheet, and the
page font is set on `<html>` by `base_head.js`. The vendored Bootstrap, Chart.js,
datepicker and driver.js style through the CSSOM too. Project templates and
scripts follow the same rules: move a `style=""` into a class in a static
stylesheet, and set computed sizes from a script. An existing project keeps the
`style-src` its own settings hold; once its templates and scripts follow these
rules, set `"style-src": [SELF]` and drop `UNSAFE_INLINE` from its `csp.constants`
import if nothing else uses it.

The dynamic modal runs the scripts in the markup it fetches. A script that carries
the nonce of the response it came in runs with the page's nonce; any other inline
script keeps its own nonce and is blocked. Markup that a stored value smuggles
into a modal therefore cannot borrow the page's nonce.

A project's own pages follow the same rules: move inline script to a static file or
give it the nonce, replace `onclick=`/`onsubmit=` handlers with listeners in a
script, and pass data through `json_script` or `data-*` attributes. A print window
opened with `window.open('')` inherits the page's policy, so a `<script>` written
into it needs the nonce too.

An existing project keeps the policy its own settings hold; DjangoLux never
rewrites them. While that policy lets scripts run without a nonce, system check
`dlux.W201` is an error that stops `manage.py check`, `migrate` and the deploy.
It names the setting that allows `'unsafe-inline'` or `'unsafe-eval'`:
`CONTENT_SECURITY_POLICY["DIRECTIVES"]["script-src"]`, `default-src` when there is
no `script-src`, or django-csp 3.x's `CSP_SCRIPT_SRC`. To clear it, fix the
project's inline scripts and handlers as above, then set:

```python
from csp.constants import NONCE, SELF

CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        # ...
        "script-src": [SELF, NONCE],
    }
}
```

A project that has to keep an extra script host (a CDN) lists it beside
`SELF, NONCE`. One that still depends on either source can start with
`SILENCED_SYSTEM_CHECKS = ["dlux.W201"]`. Injected script can still run on such a
site, so remove that line once the dependency is gone.

A project image with DjangoLux older than 1.17 may hold such a policy, so the Updates
card does not offer it this release and asks for a new project image first
([image floor](inline-updater.md#when-the-image-is-below-the-release-floor)).

## Inline Updater Boundary

- Inline updates default off outside recognized generated Compose deployments.
- The updater has no Docker socket and publishes no ports. Only its dedicated
  egress bridge can reach PyPI; database/Redis access stays on the internal
  network. Web and nginx mount `dlux_runtime` read-only; `worker` is the only
  DjangoLux service that mounts it read-write.
- Composer's agent discovers and downloads releases, with redirects allowlisted
  to official PyPI hosts, and accepts a wheel only after SHA-256 and PyPI
  attestation verification for `debeski/django-lux` plus
  `.github/workflows/release.yml`; the integrity API's canonical workflow field
  is the basename `release.yml`. `web` and `worker` never fetch a wheel.
- The active pointer is an atomic JSON file; version strings and release paths
  are normalized and constrained below the persistent runtime root.
- Stored secrets are locked in one module, `dlux.sealing`, with a separate key per
  purpose derived from `DLUX_KEY`; a test refuses a second place. Keys are typed or
  read from the environment, never taken from a command line, printed or logged, and
  only a one-way fingerprint is stored. A restore takes another server's key for one run;
  it clears secrets it cannot open only when the superuser chose that, because clearing a
  two-factor secret turns that user's app code off.
- The direct web version probe is authenticated with an HMAC derived from the
  deployment `SECRET_KEY`; external requests without the updater probe fail as
  not found.
- Composer stages wheels only into isolated version directories, without their
  dependencies; the baked Python environment is never mutated. Candidate
  subprocesses execute before maintenance and pointer switching.
- Reconcile never downloads or installs a release. A missing or unreadable
  active pointer is rewritten only to the recorded release when it is still
  staged inside `releases/`, is newer than the baked image, and its
  `dlux/release-manifest.json` names its directory's version; anything else
  reverts to the baked image.
- Release summaries render as escaped text. Updater logs are bounded, NUL-free,
  and redact password/secret/token/authorization-shaped values.
- Automatic recovery restores code/static state only. It never automatically
  restores the database; inline-safe migrations must stay backward compatible,
  and the completed pre-operation `.dlb` backup remains a manual recovery tool.

## Rate Limiting & Session Controls

All brute-force and timeout controls are dependency-free (Django cache + session).
Operator-editable System Settings own the normal policy; static deployment
settings provide the controls that are not database-backed and the documented
fallbacks when runtime configuration cannot be resolved.

- **Failed-login lockout.** Repeated failed password attempts are throttled per
  client IP and per attempted username via the cache (`login_throttle.py`). After
  the resolved `login_lockout_threshold` failures (default 5), the identifier is
  locked for `login_lockout_duration_minutes` (default 15); failures count within
  `login_lockout_window_minutes` (default 15). A successful login clears the
  counters. The locked POST is rejected with HTTP 429 before authentication runs,
  and `login_lockout_enabled` gates the policy (default on).
  A browser that has signed in to the account before is exempt from both locks:
  its signed `dlux_device_id` cookie matches one of the account's
  `UserKnownDevice` rows, which are written only after a complete sign-in (2FA
  included). It has its own counter for that account instead, with the same
  threshold, window and duration; its failures do not count against the username,
  and its successful sign-in clears only its own counter, so the account owner
  signing in never hands strangers a fresh set of attempts. A script failing one
  username therefore cannot lock its owner out. A device cookie known to another
  account, or one whose signature does not verify, gets no exemption.
  When strangers' failures lock a username that belongs to an account, the account
  gets a security notification (warning, linked to Security on its profile) at most once every
  24 hours: in-app, and by email when notification email is on and the account has
  an address. Accounts locked at the same moment are each notified. The browser
  making the attempts is told nothing more than the 429.
  The username key is the NFKC-normalised, case-folded username — the form Django
  authenticates with — and an email the login form accepts resolves to its
  account's username, so compatibility spellings (`ｕ_noperm`, `ｕ＿ｎｏｐｅｒｍ`,
  `U_NOPERM`) and the email share one counter. Each attempt reserves its slot with
  an atomic `cache.incr` before the password is checked, so a parallel burst gets
  at most the threshold of password checks; attempts past it are refused with 429.
  People who sign in at the same moment from one address have not failed: while no lock
  is armed and the counter was filled less than 30 seconds ago, such an attempt is told
  that it was not checked, without a time. Later it is told when the counter ends, one
  counting window after the last attempt that was let through: refused attempts do not
  renew it. A time on the page is always the longest that the address, the username and
  their locks have left.
  The attempt that brings a counter to the threshold arms that counter's lock once
  its password check fails, or at once when the other counter refuses it (a burst
  fills the address and username counters in different orders), so every lock is
  armed, audited and, for a username, notified. An attempt that finds a lock
  armed after reserving its slot is refused too.
  Every failure writes a `LOGIN_FAILED` audit row and each new lock a `LOCKOUT`
  row; anonymous events are stored without an actor (`created_by` empty). The
  audit log's two-second duplicate window keys anonymous events on the attempted
  account and the client address too, so a burst keeps one row per account and
  sender in each window.
  `DLUX_LOGIN_LOCKOUT_MAX_ATTEMPTS` and `DLUX_LOGIN_LOCKOUT_SECONDS` are legacy
  fallbacks used only when resolved System Settings cannot be read.
- **Captcha.** `captcha_enabled` (System Settings → Access & Security → DjangoLux
  captcha on public forms, default off) puts a self-hosted proof-of-work check on
  sign-up, sending the link again, asking for an emailed code or a new one, password
  reset, and sign-in once two wrong passwords came from the same address or for the
  same username within 15 minutes (`dlux/auth/captcha.py`). The page carries a signed
  challenge: a random salt and the SHA-256 of the salt followed by a secret number
  below 250,000. `auth/js/captcha.js` tries numbers in short slices, with its own
  SHA-256 because browsers offer theirs only on HTTPS pages, and writes the answer
  into the form; a submit before that waits for it. This takes a fraction of a
  second on a computer and about a second on a cheap phone. No outside script, no
  puzzle and no internet access are involved, and the script runs under the strict
  CSP. The server checks the signature, the form the challenge was made for, its
  age (15 minutes), the hash, and that it was never used: each challenge is
  recorded in the cache, and a cache that does not answer raises, so no answer
  passes without the record. A refused check is answered with HTTP 400 and the form
  again with a fresh challenge. On the sign-in form it comes before the attempt is
  reserved, so it never counts toward the lockout. Refusals write one
  `CAPTCHA_FAILED` audit row per address every ten minutes. The check slows bots
  but proves nobody is a person, so the limits, the trap field and the lockout stay
  on beside it. While it is on, these forms need JavaScript.
- **Public form limits.** Anonymous public forms (reviews, complaints, contact
  forms) limit their POSTs with `dlux.utils.ratelimit`, per client address and in
  total for each form, over fixed windows:
  `@public_form_limit(bucket, per_address=5, total=300, window=3600)` by default.
  A POST counts against its sender first, and only a POST inside its sender's
  limit counts toward the total, so one sender cannot spend the budget every other
  sender shares. The address comes from the centralized client-IP resolution, and
  IPv6 addresses count per /64. Cache keys hold a `SECRET_KEY`-keyed HMAC of the
  address, never the address, and expire a few seconds after their window ends,
  so a request that read the window just before it ended still counts against
  it. Log lines name the form, not the sender. A refused POST gets HTTP 429 with
  `Retry-After` and the
  translated `msg_public_form_rate_limited` message (JSON for script requests), or
  the response of the view's own `on_limited` handler. `DLUX_PUBLIC_FORM_LIMITS`
  overrides a form's limits per deployment. Windows are aligned to the clock, so a
  sender can fit up to twice its limit around a window boundary. Exact counts under
  concurrency need a cache with an atomic `incr` (Redis in generated stacks). A
  cache that cannot be reached lets the POST through and logs the error.
- **2FA completion window.** The pre-2FA challenge carries a server timestamp and
  is abandoned after `DLUX_2FA_CHALLENGE_WINDOW_SECONDS` (default 300s), so a
  half-finished challenge cannot persist for the whole session lifetime. This is
  in addition to the email-code lifetime (`email_code_lifetime_minutes`, default
  5), the per-code limit of wrong tries (`email_code_max_attempts`, default 3),
  per-IP 2FA send/verify limits, and the resend wait
  (`email_code_resend_cooldown_seconds`, default 60).
- **2FA wrong codes.** Every wrong code is counted before anything else runs:
  against the client IP (`DLUX_2FA_IP_VERIFY_LIMIT` per
  `DLUX_2FA_IP_VERIFY_WINDOW`, one counter per flow whatever `intent` a POST
  names), against the account (`DLUX_2FA_USER_VERIFY_LIMIT`, default 10, per
  `DLUX_2FA_USER_VERIFY_WINDOW`, default 900s, held across fresh sign-in
  challenges and cleared by a completed 2FA sign-in), and against the sign-in
  challenge, which ends after `DLUX_2FA_CHALLENGE_MAX_FAILURES` (default 5) wrong
  codes and sends the user back to the password step. A wrong code then writes a
  `2FA_FAILED` audit row naming the pending account in `details.user_id`.
  Email-code attempts are reserved atomically before the code is compared.
- **TOTP codes are single-use.** A time step accepted for an account is recorded
  in the cache; the same code, or an older step, is refused for the next sign-in.
  `/sys/2fa/setup/totp/` answers 409 once TOTP is enabled, so the live seed is
  never shown again; disabling TOTP (current password required) clears it for a
  new enrolment. Each setup draws a new key, and a key counts at the sign-in only
  once its setup was confirmed.
- **Password-reset links.** Reset tokens come from
  `DluxPasswordResetTokenGenerator`, which also refuses a token stamped more than
  five minutes ahead of the server clock. One reset mail goes to an address per
  minute, and one client address may request ten resets an hour; requests past
  either limit get the same "sent" page as any other.
- **Idle + absolute session timeouts.** `DluxMiddleware` enforces optional
  sliding-idle (`DLUX_SESSION_IDLE_TIMEOUT_SECONDS`) and hard absolute
  (`DLUX_SESSION_ABSOLUTE_TIMEOUT_SECONDS`) windows beyond Django's
  `SESSION_COOKIE_AGE`; both default to `0` (disabled — opt-in per deployment
  policy). On expiry the user is logged out and routed to the session-ended
  interstitial with an `idle_timeout` / `session_timeout` reason. Timestamps are
  middleware-managed on the session; the idle clock write is throttled to ~30s.
- **Sensitive actions need the current password.** Some ask for it once in ten minutes,
  the others every time; see
  [When the current password is asked for](#when-the-current-password-is-asked-for).
- **Your own email and password need the current password.** The account's email
  receives password resets and is what a Google or Apple sign-in is matched on, so an
  open session alone must not change it. The profile form and the user manager ask for
  the current password when people change the email on their own account
  (`OwnEmailNeedsPasswordMixin`), and turning on emailed two-factor codes asks for it
  when the address is another one; a wrong one is refused and writes a
  `PERMISSION_DENIED` audit row. An account without a password cannot change its own
  email; an administrator can. The user manager's password reset, which never asks for
  the current password, refuses the signed-in user's own account: that one changes on
  the profile page. That form takes five wrong current passwords in 15 minutes
  (`dlux.auth.typed_password`, a count of its own that does not touch the sign-in lock
  and starts again when the password is typed at the sign-in; like that lock it needs
  Redis or another cache that counts in one step), writes the same audit row, and says
  nothing about the new password until the current one is right.
- **Accounts never open in the generic editor.** `DynamicModalManagerView` refuses
  `User` and `Profile` unless the view names its own `form_class` (or, for a surface
  without a form, its own `template_name`), because an auto-built form carries every
  column: the superuser flag, the password hash, the scope and the 2FA switches. This
  holds for superusers too.
- **Neither do DjangoLux's own tables.** Jobs, backups, sessions, groups, sign-ins and
  the like open on their own pages, with the checks those pages make, and never by name in
  the generic window or its delete (`is_framework_table()`). The record readers of the API
  do not read sessions.
- **A new password can end provider sign-in.** The profile form asks; every other way
  of setting a password does it. See
  [Connected accounts](social-signin.md#connected-accounts).
- **Connected accounts need more than an open session.** Connecting Google or Apple asks
  for the current password every time, disconnecting unless it was
  [typed lately](#when-the-current-password-is-asked-for); with two-factor on both ask for
  a fresh code, in a trusted browser too. The provider flow is tied to the user who started it. A
  disconnected account is remembered and refused, whatever its email, and links end when
  an ordinary user becomes staff. The owner is told of each change, and of a new email at
  the old address as well.
- **Accounts without a password confirm another way.** `/accounts/confirm/` takes an
  emailed code or a sign-in at a provider already connected to the account, and lasts ten
  minutes in that session. Only a person's own sign-in settings accept it
  (`require_current_password(allow_confirmed=True)`). Administration is not among them:
  it takes a password, typed for that action or within the last ten minutes.
- **Password-change session revocation.** While multiple active sessions are
  allowed, the authenticated user's profile password form can retain its newly
  rotated current session and revoke every other recorded session. The control is
  omitted and server-side ignored when `prevent_multiple_active_sessions` is on;
  trusted-device records remain independent of session revocation.

## Public Registration Boundary

Public registration creates local Dlux users only. It does not add
client-originated SSO registration APIs and does not alter optional SSO provider
or client packages.

The first v1 policy is intentionally narrow:

- The deployer must explicitly enable `public_registration_enabled`.
- Email delivery must be ready through the selected delivery path (`direct` or
  generated Docker `relay`) and selected secret storage (`env` or
  `encrypted_db`). Export/import redacts secrets and requires re-entry after
  import.
- Public signup creates an inactive user first.
- Email verification (a link or an emailed code) is mandatory before activation or approval.
- `auto_login_after_verify` activates and signs in the verified local user.
- `verified_pending_approval` keeps the user inactive until a superuser POSTs an
  approval.
- Duplicate, throttled, and honeypot submissions use generic responses and must
  not disclose account existence.
- Every sign-up path enforces `registration_require_consent` server-side through
  `registration_consent()` before it creates a user, and stores the consent time
  and policy version on `PublicRegistration`.
- The emailed-code path creates no user before the code is right, sends no code
  to staff, superusers or internal accounts, and answers every address the same
  way (page, redirect, resend wait). Codes are hashed in the cache under a keyed
  HMAC of the address and use the 2FA lifetime, attempt, cooldown and IP limits.
  A user with 2FA still passes the second factor.
- Activation goes through `PublicRegistration.activate()`, which claims
  `activated_at` with one conditional update, so `public_user_activated` is sent
  once per user even under repeated or concurrent requests.
- Bulk password-change enforcement is an admin-panel command, not a setting. The
  `/sys/admin/force-password-change-all/` POST endpoint is superuser-only,
  requires the acting user's [current password](#when-the-current-password-is-asked-for),
  skips all superusers and every account without a password (Google and Apple sign-in
  has none to change), and reuses the existing `Profile.preferences["force_password_change"]` marker enforced by
  `DluxMiddleware`.
- Default public-registration scope/group assignment is owned by the Scopes and
  Groups managers, not by System Settings. Scope default changes are superuser
  POSTs; Group preset default changes require `dlux.manage_groups` plus the
  normal preset-management scope gate. Activation applies live `auth.Group`
  memberships after verification/approval and never uses the admin-created-user
  first-login password-change checkbox.

## Google And Apple Sign-In Boundary

[Sign in with Google and Apple](social-signin.md) is an OpenID Connect client for
public users:

- The start is a CSRF-protected POST. State and nonce are 32 random bytes; Google
  also gets a PKCE S256 verifier. All three live in the server-side session.
- The callback compares the state in constant time and spends it before anything
  else, so a replay finds none. Flows expire after ten minutes. Apple's cross-site
  POST is held under the state's digest (first answer wins) and claimed once by the
  same-site GET.
- The code exchange and the signing keys go through the Composer relay from the task
  worker; the client secret is sealed to the agent and the operation returns only
  `id_token`. Codes wait in the cache, never in a task's arguments.
- An `id_token` passes only with an RS256 signature from the provider's published
  key (2048 bits or more), the provider's issuer, our client ID as audience (and
  `azp` with several), unexpired `exp`, a sane `iat` and our nonce. Anything else
  fails closed.
- Email linking reaches only ordinary, active accounts with a provider-verified
  email; staff, superusers, duplicates and Apple relay addresses are never linked by
  email. Two-factor accounts still pass their second factor.
- New accounts enforce the registration switch, throttle, activation mode and
  consent, and get no usable password.
- Client secrets may come from the server's environment (`DLUX_GOOGLE_*`, `DLUX_APPLE_*`). They reach
  `web` and `worker` only, are used only where System Settings stores no valid value,
  and are never stored, shown, logged or exported. A bad value in use switches that
  sign-in off. A staff account with the Access & Security step can therefore replace
  a server-set value by typing one; the page names the variable it replaces.

## When The Current Password Is Asked For

An open browser is not proof of who sits at it, so sensitive actions ask for the current
password. Somebody who typed it correctly in the last ten minutes, on the sign-in page or
at one of these questions, is not asked again in that session. The window that asks "are
you sure" opens all the same.

| Action | Password |
| --- | --- |
| Signing out another device, disconnecting your own Google or Apple account, or somebody else's as a superuser | Once in ten minutes |
| Updates, image updates and rollbacks, stack operations, the OCR switch, forcing password changes | Once in ten minutes |
| Changing the email settings, **Forgot password?** or a stored Google or Apple secret, wherever it is done | Once in ten minutes, and without a window in between |
| [Allowing an app](client-apps.md#the-approval-page) to sign in, showing the QR code that links a device | Not within ten minutes of a full sign-in of any kind, otherwise once in ten minutes |
| Signing out a linked device, unlinking an app | Once in ten minutes |
| Linking an app in Links, giving it another ability, changing its ID | Every time |
| Restoring a backup, running a data reset | Every time |
| Changing your own password or email address | Every time |
| Connecting a Google or Apple account | Every time |
| Turning a two-factor method off, new backup codes, trusting this browser | Every time |

- The ten minutes run from the last time it was typed; leaving it out does not make them
  longer. They belong to one session and one account, and end at sign-out.
- A sign-in with Google, Apple or an emailed code does not start them: at an open browser
  it can finish without anybody typing anything. An account without a password
  [confirms another way](#rate-limiting--session-controls).
- They never stand in for the second factor: where an action asks for a two-factor code,
  it asks every time. Only allowing an app or a device skips it, right after a full sign-in
  ([App Sign-in Boundary](#app-sign-in-boundary)).
- A password that is sent is always checked, within the ten minutes too. After five wrong
  ones an account is refused for 15 minutes, or until its next sign-in with the password.
  All the questions share that count, which is apart from the sign-in's own lock. Each
  wrong one writes a `PERMISSION_DENIED` audit row.
- For the settings in the table the check follows the value and not the page: the settings
  window, **Apply email settings**, the trash icon of a secret, a settings import and its
  undo all ask (`dlux/forms/settings_password.py`). Of the email settings it covers what a
  [test email](settings/email.md#email-delivery) verifies: delivery path, provider
  settings source, host, port, TLS/SSL, certificate check, credentials and sender. The
  other settings, first-launch setup and a preview do not ask, and neither do management
  commands.
- `require_current_password()` asks every time unless a view passes `allow_recent=True`.
  Pass it only where the action can be undone and opens no lasting way in, and only for a
  view that its page calls from a script: a plain form post has not passed the "are you
  sure" window, so it always needs the password.
- The `dlux_password_typed` cookie (ten minutes, readable by scripts, value `1`) only
  tells the page that it may leave the field out. The mark that counts is in the session,
  and a page that guessed wrong shows the field with the server's answer.

## App Sign-in Boundary

[A linked app](client-apps.md) gets a token to act for one person on one device:

**The way in**

- Approval is a CSRF-protected POST by a signed-in person on a page that refuses to be
  framed, and it is asked every time. The request is checked again on the POST, and an
  ability added while the page was open brings the page back.
- An open session is not enough to approve: the person signed in to that same session
  within the last ten minutes, or types the password (and a two-factor code), as for
  connecting a Google or Apple account. Every full sign-in counts, one with an emailed
  code or at Google or Apple too; a trusted browser that skipped the second factor does
  not, and is asked for the code. A [password typed lately](#when-the-current-password-is-asked-for)
  is not asked for again, a code always is.
- A return address is the app's own scheme or `/signin` on `127.0.0.1` or `[::1]`, and
  follows from the app ID. An unknown app or address never gets a link back.
- PKCE `S256` is required, and every answer names the site (`iss`). A code lives five
  minutes and is spent by its first use, right or wrong; a second use ends the sign-in it
  bought.
- Codes and tokens are 32 random bytes, stored as SHA-256 digests. The log and reports
  leave them out.
- An app ID is a public name. The site cannot prove which program uses it, and the
  approval page says so.

**A device linked by QR code**

- The secret is only in the picture, behind the `#` of an address, so no server log holds
  it. It works once, for two minutes, and of two devices that send it at the same moment
  one wins.
- The scanning app gets a code that buys nothing yet, and a number. The person types that
  number in the browser session that showed the code; no other session of the same person
  can answer it. The page shows nothing the device said about itself, only the app's name
  from Links.
- No such code is made without https, except with `DEBUG`: others on the network could read
  what the app sends for it. The page then shows the site's address and no secret.
- An onlooker who scans first has the number instead of the owner, who then cannot finish
  and is told to press **Not mine**.
- **What remains:** somebody who talks a person into showing the code and typing a number
  read out to them, on the telephone for example. No number stops that. Both pages say
  that nobody from the site will ever ask for either, what the app may do is shown, and
  the person is told of the new sign-in.

**What a token is worth**

- It is accepted only on views marked with `client_api`; every other route answers `403`.
  The mark names an [ability](client-apps.md#abilities) and checks it for browsers and
  apps; a subclass does not inherit it.
- The request's user is not a superuser and holds only the permissions that both the
  person and the app's abilities have. That object cannot be saved, and a copy of it is
  the same.
- Notifications about records the app cannot read (permission, scope and row filters) are
  left out, and it cannot put away or mark as read a security notice.
- What an app changes is logged with the app's name and the device.
- The request has no session. CSRF checks are skipped only for a valid token, and a
  token together with a session cookie is refused.
- Wrong codes are limited per address and app, wrong tokens per address. A valid one is
  never held back by them.

**The end**

- A new password, a new role (staff or superuser), a restore or a code used twice lock
  every device concerned; codes still waiting end. Each sign-in carries a digest of the
  stored password hash, so a password written past Django's signals ends it too.
- Signing out a device on purpose, switching off its account or unlinking its app deletes
  the row and tells the app to erase its copy. The digest of such a token is kept for good,
  also through a restore, so a device that comes back after months still erases.
- That order reaches a device only when the app asks. A device that stays offline keeps
  its copy: encrypting it is the app's work.
- Only a superuser links an app or gives it abilities. A person signs out their own
  devices; those of others take a superuser, or `auth.change_user` for an account the
  caller may manage. All of it is a CSRF-protected POST that asks first, and is logged.

## Optional SSO Extensions

SSO is optional and must remain additive. The provider plugin and client SDK do
not change core `dlux` runtime imports, URLs, middleware, or login behavior
unless the host project explicitly installs and mounts them.

Cross-platform OIDC compatibility is a first-priority SSO requirement. The
provider contract must be usable by non-Django clients through standard OIDC
discovery, Authorization Code flow, JWKS validation, standard identity claims,
and portable role claims.

Provider packages must:

- fail closed when a client policy, redirect URI, user membership, or role is
  missing or inactive;
- issue portable per-client roles only: `admin`, `staff`, or `user`;
- avoid exporting project-generated Django permissions to connected clients;
- use exact redirect URI registration and HTTPS outside explicitly allowed local
  development callbacks;
- keep token/session revocation and audit trails backend-enforced.

Client packages must:

- link local users by stable `(issuer, subject)` identity, not mutable email;
- auto-create users only when the provider grants an allowed role;
- never map provider `admin` to Django `is_superuser`;
- set `is_staff` only when the host project explicitly maps roles to staff
  access.
