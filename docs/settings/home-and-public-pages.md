# Home & Public Pages

Where people land after signing in, and what visitors see without an account.
Step 12 of [System Settings](../system-configuration.md).

![The Home & Public Pages step of System Settings](../images/settings-home-and-public-pages.webp)

## Home page

| Setting | Default | What it does |
|---|---|---|
| **Global Home URL** `home_url` | the profile page | Where people land after signing in and where the Home button goes. An address of this site or the name of a page. |
| **Choose From Discovered Pages** `home_url_discovered` | none | A list of the project's pages that fills in the field above. |
| **Allow users to set their landing page** `allow_user_home_url` | off | Each person can choose another page in Options, and administrators can assign one to a person or a group. |

## Public page

| Setting | Default | What it does |
|---|---|---|
| **Public Page Access** `public_root` | off | Visitors without an account who open `/` are sent to the home page, or to the page chosen below, instead of the sign-in page. Choose a page that opens without an account. A project with its own page at `/` keeps that page either way. Off greys out everything below. |
| **Separate anonymous public page from Home URL** `public_root_split_enabled` | off | Visitors get a page of their own; signed-in people keep the home page. |
| **Anonymous Public Page URL** `public_root_url` | empty | That page. Greyed out until the switch above is on. Empty, the home page is used. |
| **Choose Anonymous Public Page From Discovered Pages** `public_root_url_discovered` | none | A list that fills in the field above. |
| **Public page theme** `public_root_theme` | the system default | The theme visitors see. |
| **Public modal size** `public_root_modal_size` | Standard | *Compact*, *Standard* or *Wide*: how wide a window on a public page opens on a large screen. Phones always show it over the whole screen. |
| **Public page title** `public_root_title` | the system name | The title in the browser tab, up to 120 characters. |
| **Public page meta description** `public_root_meta_description` | empty | The text search engines and link previews show, up to 300 characters. |
| **Show titlebar on public page** `show_titlebar_on_public` | off | Visitors see the titlebar. |
| **Show sidebar on public page** `show_sidebar_on_public` | off | Meant to show the sidebar to visitors. The menu itself is drawn only for signed-in people. |

## How the home page is chosen

`SystemSettings.homepage_config` and `SystemSettings.search_config` are the canonical
homepage and global-search stores. The older flat, titlebar and public-page keys are
compatibility mirrors scheduled for removal in v2.0 (see
[Deprecation Countdown](../deprecation-countdown.md)); new project code uses the
canonical configurations.

**Assigned landing pages.** With the per-user override on, an administrator can also
choose a landing page for a user (Edit User → Landing Page, from the pages that user
can open) or for everyone in a group preset (Groups → Members' Landing Page). The
order is:

1. the user's own Options choice;
2. the user's assignment;
3. the assignment of the user's first active group, by name;
4. the system Home URL.

A home page may be an address or the name of a page. When the project has no page of
that name (an export from another project, or a page that was renamed), the profile
page opens in its place, and the sign-in page for a visitor's public page. The import
review names such a page, and the doctor reports it as `db.home_page`.

An assigned page the user can no longer open is skipped at sign-in. Turning the
override off ignores all of these without clearing them.
