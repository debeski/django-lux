# App Sign-in

A program other than the browser, such as a phone app or a desktop helper, can work
with the site as one of its users. It never sees the password: it opens the site in
the browser, the person signs in there as always (two-factor, Google and Apple
included) and allows the app, and the app gets a token of its own.

## What an app may do

- **Never more than the person.** Permissions, scope, row filters and the account's
  own state are checked on every request, as for a page.
- **Never more than the app was given.** Each app has a list of permissions. A
  permission counts only when both the person and the app have it. An app starts with
  none.
- **Never as a superuser.** For an app, a superuser is an ordinary user with the
  permissions on the app's list. Rows of every scope need `dlux.manage_scopes` there.
- **Only on views marked for apps.** Pages, the admin panel, System Settings, password
  and two-factor changes and the list of app sign-ins refuse a token with `403`.
- **Read, or read and write.** The person's approval names one of the two. A read-only
  sign-in may send only `GET`, `HEAD` and `OPTIONS`, unless a view says otherwise.

A user on the staff tier stays staff for an app: a view that asks only for
`is_staff` is open to it when marked. Ask for a permission instead.

## Registering an app

A superuser registers it in **Admin panel → Links → Apps → Add app**. The app's
developer gives you the return address and needs the client ID the list shows.

| Field | Meaning |
| --- | --- |
| Name | Shown to the person on the approval page |
| Return addresses | Where the approval may return to, one per line, compared exactly |
| Access | Read, or read and write: the most the app may ask for |
| A sign-in lasts | How many days, 90 by default |
| People can sign in to this app | Switching it off ends all its sign-ins |
| What the app may do | The permissions the app may use, none by default |

The client ID is made by DjangoLux. It is public, not a secret, and never changes.
A permission a user cannot be given (`auth.view_user` for example) is not offered; one
that code gave the app stays on it.

A return address is one of:

- `https://…`;
- the app's own scheme, a reversed domain name (`com.example.field:/signin`);
- `http://127.0.0.1/…` or `http://[::1]/…` for a program on the same computer. Its
  port may differ each time; the rest may not.

Everything else is refused: other `http` addresses, `localhost`, one-word schemes, a
fragment, a user name in the address.

There is no client secret, since an app on somebody's phone cannot keep one. PKCE
takes its place.

A project that ships its own app can register it in code instead:

```python
from django.contrib.auth.models import Permission
from dlux.models import ClientApp

app = ClientApp(name="Field app", redirect_uris=["com.example.field:/signin"], access="write")
app.full_clean()
app.save()
app.permissions.set(Permission.objects.filter(codename="view_invoice"))
```

## Seeing and ending sign-ins

- **A superuser** sees every app sign-in in **Links → App sign-ins**: the person, the
  app and its device name, read or write, since when, last use and end date. Choose a
  person's name, or the number beside an app, to see only theirs, and end one or all of
  them.
- **Everybody** sees their own under **App sign-ins** on the profile and can end them.
  The card shows only when there is one.

An ended sign-in stops at the app's next request. Tokens are never shown, and none is
issued by hand: each one comes from its person's approval.

## Signing in

The flow is the OAuth 2.0 authorization code grant with PKCE, so ordinary client
libraries work.

1. The app makes a random `code_verifier` (43 to 128 characters) and opens this in
   the system browser, never in a web view of its own:

   ```text
   /accounts/apps/authorize/?response_type=code&client_id=…&redirect_uri=…
       &code_challenge=…&code_challenge_method=S256&state=…&scope=read
   ```

   `code_challenge` is the base64url SHA-256 of the verifier; only `S256` is
   accepted. `scope` is `read` (the default) or `write`.
2. The person signs in if needed and sees the app's name, what it may do and how long
   for. The page asks every time.
3. The page returns to the app's address with `code` and `state`, or with `error`
   (`access_denied`, `invalid_request`, `invalid_scope`, `unsupported_response_type`).
   An unknown app or return address ends on an error page and never leads back.
4. Within five minutes the app sends a form post to `/accounts/apps/token/`:
   `grant_type=authorization_code`, `code`, `client_id`, the same `redirect_uri`,
   `code_verifier` and, if it likes, a `device_name` to tell sign-ins apart. The
   answer has `access_token`, `token_type`, `expires_in` and `scope`.
5. It sends `Authorization: Bearer <token>` with each request and no cookies.
6. To sign out it posts `token` to `/accounts/apps/revoke/`. The answer is always
   `{}`.

A code works once, right or wrong. If it arrives a second time, the sign-in it bought
ends, since somebody else has the code too.

There is no refresh token: when a sign-in ends, the app asks again.

## Marking a view

```python
from dlux.client_api import client_api


@client_api
@login_required
@permission_required("billing.view_invoice", raise_exception=True)
def invoices(request):
    return JsonResponse({"invoices": [...]})
```

- `client_api` goes on top, so that it marks the view the route calls. It also takes a
  class-based view.
- By default a `GET` needs read access and other methods write access.
  `@client_api(access="read")` lets a read-only app post too, for a search for
  example; `access="write"` always asks for write access.
- The mark opens the view to apps and nothing more. Keep the permission checks.
- `request.user` is the person, limited as described above. Saving that object is
  refused, because it carries less than the account has; change other rows as usual.
- `request.dlux_client` is the sign-in (`.app`, `.token`); it is missing for a browser.
- `request.session` is empty and is never stored.

These DjangoLux routes are marked:

| Route | Access |
| --- | --- |
| `/sys/api/account/` | read |
| `/sys/api/last-entry/…`, `/sys/api/details/…` | read |
| `/sys/api/notifications/` | read |
| `/sys/api/notifications/…/read/`, `…/dismiss/`, `read-all/`, `clear-all/` | write |

`/sys/api/account/` tells the app who is signed in: `username`, `full_name`,
`permissions`, `access` and `expires_at`.

## Refusals

An app always gets JSON, `{"error": …, "error_description": …}`, never a page or a
redirect to the sign-in form. The description is in the person's language where the
person is known.

| Status | `error` | Reason |
| --- | --- | --- |
| `400` | `invalid_request` | The request also has a browser's session cookie |
| `400` | `invalid_grant` and other OAuth codes | The code could not be exchanged |
| `401` | `invalid_token` | Unknown, ended or expired token: sign in again |
| `403` | `forbidden` | The route is not for apps, or a permission is missing |
| `403` | `insufficient_scope` | A read-only sign-in tried to write |
| `403` | `password_change_required` | The person must change the password on the site first |
| `429` | `slow_down` | Too many wrong tries; see `Retry-After` |
| `503` | `temporarily_unavailable` | The site is not set up yet |

An `Authorization` header with any other token is left to the project's own code:
DjangoLux acts only on tokens that start with `dluxt_`.

## When a sign-in ends

- the app signs out, or its days are over;
- the person or a superuser ends it;
- the person's password changes, however it was changed;
- the person's account is switched off or deleted;
- the app is switched off or deleted;
- a full backup is restored: like browser sessions, app sign-ins are not in backups;
- the same person signs in to the same app a twenty-first time: the oldest one goes.

Each new sign-in is told to the person in the site and by email. Approvals, sign-outs
and changes to an app's permissions are in the audit log.

## Limits

A web page on another domain cannot use this: the generated proxy refuses its calls,
and DjangoLux sends no cross-origin headers.

The security rules behind the flow are in
[DSRP-1](security-dsrp-1.md#app-sign-in-boundary).
