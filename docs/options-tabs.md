# The Options Tabs

A person's own pages stand side by side under one strip of tabs. Each tab is a page at an
address of its own, so it can be linked, bookmarked and put in a menu.

| Tab | Address | Shown to |
|---|---|---|
| [**Overview**](overview-page.md) | `/accounts/overview/` | everybody who is signed in |
| [**Account**](account-page.md) | `/accounts/profile/` | everybody who is signed in |
| [**Preferences**](options-page.md) | `/sys/options/` | everybody who is signed in |
| **User Management** | `/sys/users/` | whoever may open the user directory: superusers, staff without a scope, and staff of a scope with `auth.view_user` or `dlux.manage_staff` |
| **Reports** | `/sys/reports/` | superusers, and staff with `dlux.view_reports` |
| **Activity Log** | `/sys/logs/` | superusers, and people with `dlux.view_activitylog` |

- A tab shows only when its page opens for the person. The strip asks the same permission as
  the menus and the page; it gives nothing, and each page checks for itself.
- A page that refuses the person has no strip, and neither has the profile while
  a new password is due and everything else is closed.
- The gear of [the user menu](user-menu.md) opens the Overview, and the strip leads on from there.
- Menus, the navbar trail and the global search call each page by the name of its tab.
- The strip scrolls away with the page. On a phone it is one row that slides sideways, with
  the open tab in view, and a page or ribbon title that says the same as the open tab is
  left out below it. Screen readers and printed pages keep the title.
- For a screen reader it is a navigation named after Options, with the open page marked as the
  current one.
- The tabs switch [in place](developer-guide.md#in-place-navigation) where the site allows it.

The pages: [Overview](overview-page.md) with [the person's pins](pins.md),
[Account](account-page.md), [Preferences](options-page.md) in its three styles.

## For developers

`dlux/account_tabs.py` lists the tabs by URL name, with the permission tokens and icons of
`SYSTEM_ROUTE_META` (`dlux/discovery/meta.py`). `dlux/base.html` draws the strip above the
`content` block of these pages, with `dlux/users/_account_tabs.html`. A project's own page
never gets it.
