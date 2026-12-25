# App Guide

What an app has to do to work with a DjangoLux site as one of its users. The site's side,
and what an administrator does, is in [Linked Apps And Devices](client-apps.md).

It is the OAuth 2.0 authorization code grant with PKCE, for an app that keeps no secret
(RFC 6749, RFC 7636, RFC 8252, RFC 9207), so AppAuth and similar libraries work. One build
of an app works with every site it is linked to.

## What The App Brings

- **An app ID**: a reversed domain name in small letters, digits, dots and hyphens, 100
  characters at most, such as `com.example.cloud`. It is the same on every site and is
  sent as `client_id`.
- **A return address** that follows from it. Exactly these are allowed:
  - `com.example.cloud:/signin`, the app's own scheme;
  - `http://127.0.0.1:<port>/signin` or `http://[::1]:<port>/signin`, any port, for a
    program on the same computer.
- **A device ID**: 8 to 64 printable characters without spaces, made at random at the
  first start and kept on that device. With the same one, signing in again continues the
  same linked device. Without one, every sign-in is a new device.
- **The site's address**, which the person enters or scans.

## 1. Find The Site

`GET /.well-known/oauth-authorization-server`, at the root of the address:

```json
{"issuer": "https://shop.example",
 "authorization_endpoint": "https://shop.example/staff/accounts/apps/authorize/",
 "token_endpoint": "https://shop.example/staff/accounts/apps/token/",
 "revocation_endpoint": "https://shop.example/staff/accounts/apps/revoke/",
 "response_types_supported": ["code"],
 "grant_types_supported": ["authorization_code"],
 "code_challenge_methods_supported": ["S256"],
 "token_endpoint_auth_methods_supported": ["none"],
 "revocation_endpoint_auth_methods_supported": ["none"],
 "authorization_response_iss_parameter_supported": true,
 "dlux_root": "https://shop.example/staff/"}
```

`issuer` must be the address the document was read from; if it is not, stop. Remember it
with the sign-in. The addresses below are relative to `dlux_root`, because a project may
mount DjangoLux anywhere. The document is public: it answers with and without a token.

## 2. Sign In

Open this in the system browser, never in a web view of the app's own:

```text
accounts/apps/authorize/?response_type=code&client_id=com.example.cloud
    &redirect_uri=com.example.cloud:/signin&code_challenge=…&code_challenge_method=S256
    &state=…&scope=shop.stock_read shop.stock_count
```

- `code_challenge` is the base64url SHA-256 of a random `code_verifier` of 43 to 128
  characters.
- `scope` lists the abilities the app would like. It decides nothing: the app gets what
  the administrator ticked. The list helps when the app is linked for the first time.
  Unknown names are ignored.
- Keep the whole address under 2048 characters: a longer one is lost while the person
  signs in.

The page returns to the app with `code`, `state` and `iss`, or with `error`, `state` and
`iss` (`access_denied`, `invalid_request`, `unsupported_response_type`). **Drop every
answer whose `state` is not yours or whose `iss` is missing or is not the remembered
`issuer`.** So use a library's two calls, `authorize` and then `token`, and not one that
does both without showing you the answer in between.

An app that is not linked or is switched off, or a return address that is not the app's,
ends on a page of the site and never leads back. So let the person cancel the sign-in in
the app.

### Or Scan A Code

A person who is signed in to the site can show a QR code on their profile. Offer **Scan a
code** beside the field for the address. The code is an address of the site with a secret
behind the `#`:

```text
https://shop.example/staff/accounts/apps/link/#link=…
```

1. Read the part behind `#` as form fields and ignore the ones you do not know. From the
   rest take only the scheme, name and port, and do step 1 with it.
2. Post `link`, `client_id`, `code_challenge` and `code_challenge_method=S256` to
   `accounts/apps/link/`:

   ```json
   {"code": "9f2c…", "number": "47", "expires_in": 300, "interval": 3,
    "site_name": "Shop", "username": "sara", "full_name": "Sara Ali"}
   ```

3. Ask "Continue as Sara Ali (sara) on shop.example?" and show the name of the host from
   the code, not only the name the site gives itself. **Only after Yes, show the number.**
   The person types it on the other screen.
4. Do step 3 with this `code`, every `interval` seconds. While the person has not answered
   the answer is `400 authorization_pending`.

The same request sent again gets the same answer, so a lost answer costs nothing.
`403 app_not_linked` and `403 app_off` do not use the code up. `400 invalid_grant` means
that the code is over, refused or taken by another device: offer to scan a new one.

## 3. Get The Token

A form post to `accounts/apps/token/`, within five minutes: `grant_type=authorization_code`,
`code`, `client_id`, `redirect_uri` (the same as before; for a scanned code it is not
needed), `code_verifier`, and what the person should see in the list of devices:
`device_id`, `device_name`, `device_model`, `device_system`, `app_version`.

```json
{"access_token": "dluxt_…", "token_type": "Bearer", "scope": "shop.stock_read"}
```

`scope` lists what works for this person now, and is left out when nothing does. There is
no `expires_in` and no refresh token: a token lasts while it is used.

A code works once, right or wrong. If it arrives a second time, the sign-in it bought ends,
since somebody else has the code too.

Send `Authorization: Bearer <token>` with each request, and no cookies.

## 4. Who Is Signed In

`GET sys/api/account/`:

```json
{"link_id": "6f1c…", "username": "sara", "full_name": "Sara Ali", "language": "ar",
 "site_name": "Shop", "abilities": ["shop.stock_read"], "expires_at": "2027-03-25T10:00:00Z",
 "device": {"name": "iPhone", "model": "iPhone 16", "system": "iOS 19", "app_version": "2.1"}}
```

`expires_at` is the day the sign-in ends if the app is not used, in UTC and without parts
of a second. It moves on with use, so show it and never decide by it.

Ask it at every start and after a `403 not_given`. Hide what is not in `abilities`; the
site refuses it in any case.

After an update of the app or of the device, post `device_model`, `device_system` and
`app_version` to `sys/api/device/`. The name belongs to the person.

## 5. Sign Out

Post `token` to `accounts/apps/revoke/`, then erase the copy. The answer is always `{}`.

## What The App Does With A Refusal

Every refusal is JSON, `{"error": …, "error_description": …}`. The description is in the
person's language where the person is known.

| Answer | The app |
| --- | --- |
| `401 signed_out` | **erases** its copy |
| `401 invalid_token`, also when no token was sent | **locks** its copy, keeps work not sent yet and asks for a sign-in |
| `403 app_off` | keeps everything and tries later |
| `403 not_given`, with `ability` | says which ability the administrator can tick |
| `403 forbidden` | this person may not do that, or the address is not for apps |
| `403 password_change_required` | sends the person to the site |
| `403 app_too_old` | asks for an update of the app. Reserved: DjangoLux never sends it by itself |
| `400 invalid_request`, `400 invalid_grant` and other OAuth codes | starts the sign-in again |
| `404 not_found` | that record or address is not there, or is not this person's to see |
| `request_failed`, with the status 405, 413, 416, 422, 500 or another | shows an error; the status says what was wrong with the request |
| `429 slow_down` | waits as long as `Retry-After` says |
| `500 not_an_app_answer` | shows an error, never a success |
| `503 temporarily_unavailable` | tries later |

Rules that keep people's data safe:

1. **Only this JSON counts.** A 401, 403 or 503 without it comes from a proxy or an update
   page and changes nothing.
2. Never decide by the device's clock that a sign-in is over.
3. Ignore a 401 for a token that is no longer the current one.
4. After `invalid_token` and a new sign-in, fetch a fresh copy before sending unsent work.
   Send it by itself only if `link_id` is the same as before; otherwise ask the person,
   because the site was restored from a backup or the device was linked anew.
5. Keep the device ID and the token together, in the system's key store, and out of phone
   backups.
6. When another person signs in on the device, sign the first one out before.

App stores ask for a way to delete the account (the project's own page), a test site and a
test account.

An `Authorization` header with any other token is left to the project's own code:
DjangoLux acts only on tokens that start with `dluxt_`.
