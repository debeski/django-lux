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
    program on the same computer. Answer that request with a short page that says the
    person can close it and go back to the app.

  The builds for several systems can share one app ID, and with it one entry in Links.
  Take another ID for an app that should be given other abilities.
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

- For an address typed without `https://` or `http://`, try `https`. If only `http`
  answers, say that others on the same network can read along, and go on when the person
  agrees. [Such a site](client-apps.md#a-site-without-https) is supported, and phone
  systems allow plain `http` only when the app's own settings do.
- For this one request follow a redirect, from `www.shop.example` to `shop.example` for
  example, but never from `https` to `http`. Follow none with a POST or a token.
- `issuer` must be the address that answered in the end; if it is not, stop. Show it to
  the person and remember it with the sign-in.

The addresses below are relative to `dlux_root`, because a project may mount DjangoLux
anywhere. The document is public: it answers with and without a token.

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
   rest take only the scheme, name and port, and do step 1 with it. A code without `link`
   holds the address and no more: go on in the browser, as above.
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

The same request to `accounts/apps/link/` sent again gets the same answer, so a lost
answer costs nothing. `403 app_not_linked` and `403 app_off` do not use the code up. `400 invalid_grant` means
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
since somebody else has the code too. So send one of these requests at a time and switch
off a library's own retries. If the answer is lost, start again at step 2 with the same
device ID.

Send `Authorization: Bearer <token>` with each request, and no cookies. An address that
the site shows to visitors, such as a public price list, is asked without the token: with
one it answers `403 forbidden`, unless the project has marked it for apps.

An app built around a web page (Electron, Tauri, Capacitor) calls the site from its native
part. The proxy refuses a `fetch()` from the app's own page.

## 4. Who Is Signed In

`GET sys/api/account/`:

```json
{"link_id": "6f1c…", "user_id": "b81e…", "username": "sara", "full_name": "Sara Ali", "language": "ar",
 "site_name": "Shop", "abilities": ["shop.stock_read"], "expires_at": "2027-03-25T10:00:00Z",
 "device": {"name": "iPhone", "model": "iPhone 16", "system": "iOS 19", "app_version": "2.1"}}
```

`link_id` stands for this device on this site, and `user_id` for the account, also after it
gets another name or the site is restored. Remember both beside the copy, and compare them
[after every sign-in](#rules-that-keep-peoples-data-safe).

`expires_at` is the day the sign-in ends if the app is not used, in UTC and without parts
of a second. It moves on with use, so show it and never decide by it.

Ask it at every start and after a `403 not_given` or `403 forbidden`. Hide what is not in
`abilities`; the site refuses it in any case. When an ability is gone, erase what the app
fetched for it. Work not sent yet stays and is shown to the person, as in rule 8 below.

After an update of the app or of the device, post `device_model`, `device_system` and
`app_version` to `sys/api/device/`. The name belongs to the person.

## 5. Notifications

| Request | Does |
| --- | --- |
| `GET sys/api/notifications/?limit=20` | The newest, 20 or up to 50, in `items`, and `unread_count`. There are no older pages |
| `POST sys/api/notifications/<id>/read/` | Marks one as read. `<id>` is the item's `id`, not its `state_id` |
| `POST sys/api/notifications/read-all/` | Marks all as read, except security notices |

- Of an item use `id`, `title`, `message`, `level`, `category`, `created_at`, `read` and
  `target_url`. The others may change. `target_url` is a page of the site for the browser,
  not an address for the app: a path from the root of the site, or empty.
- A notice with `category` `security`, such as the one about each new sign-in, can be read
  only on the site. It stays in `unread_count` until then, so do not promise a zero.
- `"enabled": false` means that the site uses no notifications.

## 6. Sign Out

First send what is not sent yet. What cannot be sent will be lost: say so, and go on only
after Yes. Then post `token` to `accounts/apps/revoke/` and erase the copy. The answer is
always `{}`.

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
| `413`, with or without JSON | the file is too large: never sends the same one again. A request without a file may have 2.5 MB and gets `400 request_failed` above that, so send much unsent work in several |
| `request_failed`, with the status 405, 416, 422, 500 or another | shows an error; the status says what was wrong with the request |
| `429 slow_down` | waits as long as `Retry-After` says |
| `500 not_an_app_answer` | shows an error, never a success |
| `503 temporarily_unavailable` | tries later |

A project's own addresses can refuse with words of their own in `error`.

### Rules That Keep People's Data Safe

1. **Only this JSON counts.** A 401, 403 or 503 without it comes from a proxy or an update
   page and changes nothing. No answer at all changes nothing either: say that the site
   cannot be reached, and keep the sign-in and everything not sent yet.
2. Never decide by the device's clock that a sign-in is over.
3. Ignore a 401 for a token that is no longer the current one.
4. After every sign-in ask `sys/api/account/` first, and compare it with what the copy was
   made with:
   - **Another `user_id`:** the copy and the unsent work are somebody else's. Never show
     or send them. Keep them locked for that person, or say that they will be lost and
     erase them.
   - **The same `user_id`, another `link_id`:** the site was restored from a backup, or the
     device was linked anew. Fetch a fresh copy, and ask the person before sending
     anything.
   - **Both the same:** go on. Whether unsent work or the fresh copy comes first is up to
     the project's API.
5. When the site has another address, the person enters it and signs in there, with the
   same device ID. The token never goes to an address it did not come from. The same
   `user_id` shows that it is the same site; go on with rule 4.
6. Keep the device ID and the token together, in the system's key store, and out of phone
   backups.
7. When another person wants to sign in on the device, sign the first one out before. If
   that sign-in is locked, rule 4 says what happens to its copy.
8. Give every piece of unsent work a random number and send it along, so that the project
   can tell a repeat from a second sale. Work that is refused for good is not sent again:
   keep it and show it to the person.

App stores ask for a way to delete the account (the project's own page), a test site and a
test account.

An `Authorization` header with any other token is left to the project's own code:
DjangoLux acts only on tokens that start with `dluxt_`.
