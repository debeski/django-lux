# Linked Apps And Devices

An app on a phone or a computer can work with the site as one of its users. It never
sees the password: the person signs in on the site's own page and allows the app, or
scans a code with it. Two things belong to that, and they are kept apart:

- **Linked apps** are the administrator's. A superuser links an app to the site, once,
  without a code change, and says what it may do.
- **Linked devices** are the person's. Each phone or computer on which somebody is
  signed in to a linked app is a row on their own profile, beside their browsers.

This page is for administrators and for projects that open views to apps. Whoever
builds the app needs the [App Guide](client-app-guide.md).

## What An App May Do

- **Never more than the person.** Permissions, scope, row filters and the account's own
  state are checked on every request, as for a page.
- **Never more than the app was given.** The project declares
  [abilities](#abilities), such as "See the papers", and the administrator ticks the ones
  the app gets. An app starts with none: it sees the account name and the notifications.
- **What Links says now.** An ability ticked later works on linked devices at once, and
  their people are told, in the site and by email. One taken away stops at the next
  request.
- **Never as a superuser.** For an app, a superuser is an ordinary person who has the
  permissions of the app's abilities, bound to their own scope. The approval page says so.
- **Only on views marked for apps.** Pages, the admin panel, System Settings, password
  and two-factor changes and the lists of devices refuse an app with `403`.

A user on the staff tier stays staff for an app: a view that asks only for `is_staff` is
open to it when marked. Ask for a permission instead.

## Linking An App

![The Links window with two linked apps and their devices](images/links.webp)

The usual way starts in the app:

1. Open the app, enter the site's address and sign in as a superuser.
2. The site says that the app is not linked yet. Press **Link this app**.
3. **Links** opens with the app's ID filled in and a mark on every ability the app asks
   for. Nothing is ticked: tick what it should have, give it a name and press **Link**.
4. Go back to the app and sign in again.

Anybody else reads that the administrator has to link the app first. The filled-in form
is kept for ten minutes. An app can also be linked by hand in **Admin panel → Links →
Linked apps → Link an app**.

| Field | Meaning |
| --- | --- |
| App ID | The app's own name, a reversed domain name such as `com.example.cloud`. Its developer gives it to you. It cannot be changed while a device is linked |
| Name | People see it when they allow the app and in their list of devices |
| What the app may do | The abilities the project declares. A mark shows the ones that change data |
| Days without use | After that the person signs in again, 90 by default and 365 at most. Everybody signs in again once a year |
| People can use this app | Switching it off pauses the app. Devices keep everything and go on when it is switched on again |

Linking an app, giving it another ability and changing its ID ask for the current
password every time. Taking an ability away, renaming and switching off do not. An account
without a password, which signs in with Google, Apple or emailed codes, cannot do what
asks for one; it can still unlink an app and sign devices out.

**Unlink** signs out every device of the app, and what the app stored on them is erased,
work not sent yet included. Use the switch to pause an app.

One site can have several apps, such as one for the staff and one for customers, each with
its own abilities and number of days. One app can also serve both: everybody gets only
what works for their account.

The site cannot check that an app is what it says it is: an app ID is a public name, not
a secret. Link an app only when you have just opened it yourself.

## Linked Devices

A person's [Account page](account-page.md) lists them under **Devices → Linked devices**, with the
app, its version, the device, since when it is linked and when it was last used. The
person can give a device another name and sign it out.

An administrator reaches the same rows in two places:

- **Links → Linked apps → Linked devices** of an app, with **Sign out everyone**;
- the person's record under **Users**. A superuser can sign out a device there, and so
  can whoever has `auth.change_user` and may manage that account, so that a manager can
  act when a phone is lost.

Signing out a device ends its token at once. The app erases what it stored as soon as
the device is online. A browser on the same phone may still be signed in: it is in the
list of browsers.

One person can have 20 devices in one app; after that the one used longest ago goes.

### Linking A Device By QR Code

**Link a device** under Devices on the profile shows a QR code. The person scans it with the app,
reads a number in the app and types it on the page where the code is. No address and no
password are typed on the phone.

- The button is there when a linked app is switched on, and always for a superuser.
- The code works once, for two minutes. It asks who is there like the
  [approval page](#the-approval-page).
- Only the app shows the number. If somebody else scanned the code, the person's own app
  has no number, and the page says to press **Not mine**.
- The code needs https, except with `DEBUG`. Without it the page shows a code that holds
  only [the site's address](#a-site-without-https).
- The phone's own camera cannot link anything: it opens a page that says to scan from
  inside the app.

This way opens no browser session on the phone. It suits a site that allows one browser
session per person, although the approval page does not end the one at the desk either.

### The Approval Page

It names the app, the account and everything the app can do for this person now, and
every sign-in asks again. An open browser session is not enough: unless they signed in to
it within the last ten minutes, the person types their password, and a two-factor code if
they use one. A sign-in in a trusted browser, which skips that code, does not count, and a
password [typed lately](security-dsrp-1.md#when-the-current-password-is-asked-for) leaves
only the code to ask for. An account without a password confirms with an emailed code or
at Google or Apple first.

**Use another account** ends the browser session and comes back to the same question. A
browser session that was begun only to allow an app ends with the answer, and does not
count for **Prevent multiple active sessions**. If the person opens another page with it
first, it is an ordinary one. If the app cannot be let in (it is not linked, it is
switched off, or its address is wrong), that session ends too, except for a superuser who
can link the app now.

Each new sign-in is told to the person in the site and by email.

### A Site Without Https

A shop's own computer often has no domain and answers at a plain `http` address, inside
its own network only. Linking, allowing an app and using it work there as well, with these
differences:

- **Others on the same network can read along**, the password and the app's token
  included, as they can when a browser signs in there. Use it on a network you trust, and
  https wherever you can.
- **The site has to know every address people open.** Put them all in `ALLOWED_HOSTS` in
  `.secrets/.env` and start the site again. Leave `BASE_URL` at `http://localhost` if the
  computer itself opens the site there: with a private address in it, browsers can sign in
  at that one address only.
- **Link a device** shows the site's address as a picture. The app reads it, and the
  person signs in with the phone's browser.
- Open that page with the address the phones use. At `localhost` it shows no picture,
  because only the computer itself can open that address.
- When the computer gets another address, put it in `ALLOWED_HOSTS` first. Then everybody
  enters it in the app and signs in again; the device stays the same row. A fixed address,
  set in the router, saves all of this.
- None of this needs the internet, if the person confirms with a password or an
  authenticator app. An emailed code and a sign-in with Google or Apple do need it.

### A Program Around The Site's Own Pages

A window that shows the site's pages, on a till for example, is a browser and not a linked
app. The person signs in on the usual page, the window has a browser session and no token,
and it is listed under the browsers. **Prevent multiple active sessions** counts it, and
does not count a linked phone of the same person beside it. Google and Apple may refuse to
sign in inside such a window.

## When A Sign-in Ends

An app is told which of two things happened, because it acts on them:

| What happens | On the device |
| --- | --- |
| Signed out by the person or an administrator, everyone signed out, the app unlinked, the account switched off or deleted, users or linked apps cleared with [Reset data](operations.md) | The app **erases** its copy, work not sent yet included |
| A new password, however it was changed, or password sign-in turned off; the account becomes staff or a superuser; too long without use; one year over; any restore of a backup | The app **locks** its copy and keeps unsent work until the person signs in again |
| The app is switched off | Nothing: it goes on when it is switched on again |

The device list says **Must sign in again** or **App switched off for now**.

Switching an account off signs its devices out for good, since this is mostly somebody
who has left. The user form says so beside the switch.

These do not end it:

- **A permission or an ability taken away.** It stops at the next request. An app
  that follows the [App Guide](client-app-guide.md#4-who-is-signed-in) then erases what it
  stored for it; to be sure, sign the device out.
- **Signing out of the browser**, or ending browser sessions on the profile.
- **Prevent multiple active sessions.** That setting is about browser sessions.

A release before 1.20 knows no linked devices. A password changed while the site was
rolled back to one still ends them after the next update. A new role given in that time
does not: sign out the devices of those people yourself.

What a backup holds of them is in
[Data Backups](backups.md#linked-devices).

Linking, a change to an app's abilities, approvals and sign-outs are in the audit log.
Unlinking, signing everyone out and switching an account off say how many devices it was.

## Abilities

The administrator never sees permission names to choose from. The project says once, in
words, what an app can be given. Each Django app of the project may have a file
`app_abilities.py`:

```python
from dlux.client_api import Ability

ABILITIES = [
    Ability("stock_read", permissions=["shop.view_product"]),
    Ability("stock_count", permissions=["shop.add_count", "shop.change_count"], writes=True),
    Ability("own_book", permissions=[]),
]
```

- The full name has the Django app in front: `shop.stock_read`. **A released name never
  changes**: linked apps have it stored.
- `permissions` is always written. `[]` is for something every account may do.
- `writes=True` says that it changes data.
- The text is `ability_shop_stock_read` in the app's
  [`translations.py`](translation-guide.md), in every language of the site. Write a
  phrase with a verb, "See your files": people read it when they allow the app.
- An ability works for a person who has **every** permission in it. Somebody who may add and
  change but not delete has none of an ability that names all three: declare a smaller one
  beside it.
- An ability that a later release does not declare any more gives nothing. It stays on the
  app, in case it comes back, until the administrator unticks it.

`manage.py check` reports a file that cannot be read (`dlux.E301`), a view that names an
unknown ability (`dlux.E302`) and an ability without a text (`dlux.W303`).

## Marking A View

```python
from dlux.client_api import client_api


@client_api(needs="shop.stock_read")
def products(request):
    return JsonResponse({"products": [...]})


@client_api(needs=("shop.stock_read", "shop.stock_count"))
def counts(request): ...


@client_api(needs=client_api.SIGNED_IN)
def opening_hours(request): ...
```

**The mark is the check**, for apps and for browsers alike: somebody is signed in who has
every permission of the ability, and an app must have been given it as well. Without a
sign-in a browser that opens the address goes to the sign-in page; an app and a page's own
script get `401 invalid_token`. So never mark a view that visitors use: an app asks it
without its token. A view needs
no `login_required` or `permission_required` beside it. Rows are still the view's
business: scope and row filters work as on a page, in an `async` view and in a streamed
answer too ([Developer Guide](developer-guide.md#working-with-scopedmodel)).

- A `GET`, `HEAD` or `OPTIONS` takes the abilities that only read, or the writing ones if
  the view names no other. Any other method takes those that write. A view marked with a
  reading ability alone refuses a `POST`; `reads=True` lets a search use one.
- `SIGNED_IN` is for every linked app and every account.
- `client_api.may(request, "shop.stock_count")` answers inside a view, for a browser and
  an app, when one address holds several things.
- `client_api` goes on top, so that it marks the view the route calls. It also takes a
  class-based view, and leaves that class's subclasses closed: each is marked by itself,
  and its own mark is the one that counts. In a URL list, `client_api(view, needs=…)`
  opens that route only; around a view that has a mark already, both are asked.
- `request.user` is the person, limited to the permissions of the app's abilities. Saving
  that object is refused, because it carries less than the account has; change other rows
  as usual. Do not load the user again by its key (`User.objects.get(pk=request.user.pk)`):
  that one is not limited.
- `request.dlux_client` is the sign-in (`.app`, `.device`); it is missing for a browser.
- `request.session` is empty and is never stored.

**Answer with JSON or a file.** A redirect or a page would look like a success to an app,
so it gets `500 not_an_app_answer` instead and the log names the address. An empty answer,
such as `204`, is fine. A stored HTML file is an answer when it is sent as a file, with
`Content-Disposition` or `X-Accel-Redirect`. Refuse with the two fields DjangoLux uses,
`error` for the app and `error_description` for the person.

These DjangoLux routes are open to every linked app:

| Route | Does |
| --- | --- |
| `/sys/api/account/` | Who is signed in, on which device, and what works for them now |
| `/sys/api/device/` | The app reports its version after an update |
| `/sys/api/notifications/`, `…/read/`, `read-all/` | Reads notifications and marks them as read |

The notification routes give an app less than the person sees:

- A notification about a record comes only while the app can read that record: the
  permission, the scope and the project's row filters count, and one about a deleted
  record stays on the site. It carries no `metadata.details`, the old and new values of a
  change.
- A notification about no record reaches every linked app of the person, also one without
  an ability. Leave other people's names and numbers out of its text.
- An app cannot dismiss or clear notifications, and it cannot mark a security notice as
  read (`403`): that one waits for the person, on the site.

### Rows That Belong To A Device

A project may point at `dlux.LinkedDevice` from rows that mean nothing without the
device, such as a push address or a sync position:

```python
class PushAddress(models.Model):
    dlux_logged = False

    device = models.ForeignKey("dlux.LinkedDevice", on_delete=models.CASCADE)
    address = models.CharField(max_length=500)
```

- The key is required and `CASCADE`, so that the row goes with the device. A system check
  (`dlux.E304`) refuses every other kind, also on rows that hang on such a row.
- **A sale or a count keeps the device's name as text.** `CASCADE` would delete it when
  the device is signed out.
- Before anything is sent to a device, ask `LinkedDevice.objects.signed_in()` for the
  devices whose sign-in works at this moment. A device that must sign in again keeps its
  row, and nothing may be sent to it; nor to one whose person has to set a new password
  first.
- There is no signal for the end of a sign-in: a row that is gone has ended.

What an app saves is in the activity log like a save on a page, with the app and the device
by name (`via_app` and `via_app_device` in the details; the sign-out of one device has `app` and
`device`, an approval only `app`). Those names stay in the log when the device or the account is gone. Mark a
table that an app writes at every sync with `dlux_logged = False`
([Developer Guide](developer-guide.md#rows-that-belong-to-one-user)).

## Limits

A web page on another domain cannot use this: the generated proxy refuses its calls, and
DjangoLux sends no cross-origin headers.

The security rules behind the flow are in [DSRP-1](security-dsrp-1.md#app-sign-in-boundary).
