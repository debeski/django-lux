# The Overview Page

`/accounts/overview/` is the first of [the Options tabs](options-tabs.md): what a person should
know at a glance, and the settings and actions they [pinned](pins.md). Everybody who is signed in
has one, and each person sees only their own.

| Part | What it shows |
|---|---|
| **Needs attention** | What is missing or waiting, each line a link to where it is done. Without anything it says so. |
| **Pinned** | The person's [pins](pins.md), in their order. Without any it says how to pin. |
| **Sign-ins** | When this browser signed in, and the latest other sign-in to the account, with browser, system and IP address. |
| **Site health** | The state of the database, cache, task server, email and external API, with the reason where one is not online. |
| **Totals** | The person's actions, additions, edits and downloads. |
| **Recent Activity**, **System Interactions** | Their latest five pieces of work, and the latest five of everything else, such as sign-ins. |

## What needs attention

| Line | Shown to |
|---|---|
| Two-factor sign-in is off | people without it, where the site offers a method |
| No backup codes | people with two-factor sign-in and no codes left |
| No email address | people without one, where the site can send mail |
| A DjangoLux or application update is ready | superusers |
| Registrations wait for approval | superusers |

**Security nudges** in [Profile Page](settings/profile-page.md) hides the first three. A new
password that is due needs no line: until it is set, every page leads to the form for it.

## Who sees what

- **Site health** is there for whoever sees System Info in the admin panel: superusers, and
  staff without a scope who hold `dlux.manage_scopes`. For others the services are not even asked.
- The latest other sign-in comes from the activity log. With the logging of sign-ins off, the
  line says that none is on record. Only the entry of this very sign-in is left out, so another one
  shows even if it came within the same minute.
- **Show activity feed** in [Profile Page](settings/profile-page.md) hides the two lists of
  activity. The totals stay.

The preview of the Profile Page step shows the Overview without the pins, above the sections of
the [Account page](account-page.md).

## For developers

`account_overview` in `dlux/views/overview.py` draws `dlux/users/overview.html`. A project's pages
link to it with `{% url 'account_overview' %}`, and it can be put in the sidebar and the navbar
like any page.
