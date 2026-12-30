# What's New

What each version of DjangoLux brought, in plain words. The newest is at the top.

This page leaves out the technical detail. If you need it, for example to change code that uses DjangoLux, read
the [changelog](CHANGELOG.md), which has every change of every version.

**How to read it:** each line, such as 1.20, lists its new features and big changes. Open the part below the list
to see every single version. These words say what a version is:

- **New:** features you did not have before.
- **Improvements:** something that already existed works or looks better.
- **Bug fixes:** something was broken and works again.
- **Security fixes:** a weakness was closed. Update soon.
- **To do:** something you must check or change when you move to that version. When you skip versions, read this
  for each version in between.

## At a glance

| Line | Released | What it is about |
|---|---|---|
| [1.22](#122-in-testing-not-released-yet) | In testing, not released yet | One place for everything that is yours, records in two languages, a better search and lists you can download. |
| [1.21](#121-december-2026) | December 2026 | Better use on phones, and moving between pages without the whole page loading again. |
| [1.20](#120-december-2026) | December 2026 | Linking phone and desktop apps, faster and lighter pages, and tighter control over who sees what. |
| [1.19](#119-december-2026) | December 2026 | Safer stored secrets and sign-ins, connected Google and Apple accounts, and downloads that no longer hold up the site. |
| [1.18](#118-december-2026) | December 2026 | Sign-in with Google, Apple or an emailed code, tidier System Settings and readable themes. |
| [1.17](#117-november-2026) | November 2026 | A fix line that closes security holes and makes updates, backups and outages behave better. |
| [1.16](#116-november-2026) | November 2026 | DjangoLux now runs its own background work, with tighter security, public pages and faster everyday screens. |
| [1.15](#115-october-2026) | October 2026 | Text reading from documents, personal table columns and much tighter protection of stored files. |
| [1.14](#114-october-2026) | October 2026 | Choose and arrange table columns, with more control over backups and services. |
| [1.13](#113-october-2026) | October 2026 | A new Operations panel to check, repair and restart a site from the browser. |
| [1.12](#112-october-2026) | October 2026 | Documents attached to records, with page editing, scanning and history, plus safer deleting and settings saving. |
| [1.11](#111-october-2026) | October 2026 | Much faster and more flexible backups, built-in PDF tools and a clipboard to speed up data entry. |
| [1.10](#110-september-2026) | September 2026 | Weather, landing pages set by administrators, previews of settings before saving, and outside calls made through Composer. |
| [1.9](#19-september-2026) | September 2026 | Updates and upkeep from the browser: a beta option, deployment checks and repairs, and clearer sign-in. |
| [1.8](#18-august-2026) | August 2026 | Composer takes over updates, plus page ribbons, a media library, settings import and many titlebar improvements. |
| [1.7](#17-august-2026) | August 2026 | Email setup with a test message, much better reports and backups, and more dependable updates. |
| [1.6](#16-july-2026) | July 2026 | Safer server setup for new sites, a sample data tool and smoother updates. |
| [1.5](#15-july-2026) | July 2026 | A central control panel connection, a site health check, and more control over tables and records. |
| [1.4](#14-july-2026) | July 2026 | Site-wide search, password reset, automatic sign-out, a more flexible options page and safer updates. |
| [1.3](#13-july-2026) | July 2026 | Permission groups, app updates started from the site, and stronger, configurable sign-in and privacy options. |
| [1.2](#12-june-2026) | June 2026 | Updates from inside the site, safer and more flexible backups, and many new appearance and settings choices. |
| [1.1](#11-june-2026) | June 2026 | Adds notifications, stronger sign-in protection, a clearer activity log and a first-time setup for new users. |
| [1.0](#10-june-2026) | June 2026 | The first release under the DjangoLux name, carrying over everything from django-microsys. |

## 1.22: in testing, not released yet

One place for everything that is yours, records in two languages, a better search and lists you can download.

- **Your own place:** Options now has your overview with pins, your account and your preferences beside each other.
- **Records in two languages:** A name or title can have its other language beside it. The site can suggest it or fill it in.
- **Search with several words:** The words can be in any order, records that miss one come after, and what was found is marked.
- **Downloads of lists:** Save a list as an Excel file, or its files together, with clear file names. An administrator chooses for each table.
- **Tools stay in view:** The search, the buttons and the table header stay on the screen while you scroll.
- **Bottom bar for phones:** The pages you use most are at the bottom of the screen, if the site switches it on.
- **Put things in order by dragging:** Cards, columns, menus and buttons move with the mouse, a finger or the keyboard.
- **Default order for tables:** Each table can start in the order you choose, and the column shows it.

## 1.21: December 2026

Better use on phones, and moving between pages without the whole page loading again.

- **Pages switch without loading:** Options, Reports, users, the activity log, the profile, backups and sections open in place from the menus.
- **Lists update in place:** Tabs, filters, sorting and paging show new rows in place, keeping your spot, and Back and Forward still work.
- **Add to home screen:** A phone can add the site to its home screen with its own name and icon and open it in its own window.
- **Better phone screens:** On phones the whole page scrolls, so browser bars move out of the way, and screen notches no longer cover anything.
- **Clearer operations and updates:** Problems are listed first, repairs say what is still open, and update steps appear in your language.
- **Lighter public pages:** A project can make its public pages load less while the header, menu and footer look the same.
- **Sidebar order by finger:** On a phone you can put the sidebar in your own order by dragging, and it works with the keyboard too.

<details><summary>All 3 versions of 1.21 (2 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.21.2<br>29 December 2026 | Improvements, bug fixes | Moving between pages no longer flashes the menu and the bars, on every site. Phones show smaller text, a list's tools on one line and a shorter table footer. Deleting from a list says why when it is refused. **To do:** If something on a page stops answering, choose Off for page switching in the Components settings. |
| 1.21.1<br>29 December 2026 | Improvements, bug fixes, **security fixes** | Turning email off really stops all mail, old log entries go after the days you set, High Contrast works in dark themes, and notifications use plain words. Sorting no longer tells about hidden columns. **To do:** Before you update, check the days in the Logging settings: older entries are deleted for good. 0 keeps everything. |
| 1.21.0<br>28 December 2026 | New, improvements, bug fixes, **security fixes** | Pages and lists change without loading again, phones show more and can keep the site on the home screen, and long Excel exports are quick again. Sign-in codes and hidden fields are better protected. **To do:** Projects with their own bar fixed to the top of a page need a small change for phones. |

</details>

## 1.20: December 2026

Linking phone and desktop apps, faster and lighter pages, and tighter control over who sees what.

- **Linked apps:** Link phone or desktop apps to your site, choose what each may do, and sign out or manage their devices.
- **Link by QR code:** Scan a code from your profile to link a phone, without typing an address or password on it.
- **Hide single fields:** Projects can show fields such as cost only to people with permission, in pages, searches, exports and history.
- **Saving without reloading:** Saving in a pop-up window refreshes just the list behind it instead of loading the whole page again.
- **Public pages pop-ups and links:** Public pages can open items in a window over the list and show links in the header that fit phones.
- **Cleaner uploaded pictures:** Uploaded logos, backgrounds and similar pictures are stored upright, at a limited size, without hidden details such as where they were taken.
- **Fewer password questions:** After typing your password, actions such as updates and signing out devices do not ask again for ten minutes; restoring a backup always does.
- **Lighter, faster pages:** Sign-in and other pages load fewer files, so they appear sooner on slow connections.

<details><summary>All 4 versions of 1.20 (2 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.20.3<br>26 December 2026 | New, bug fixes, **security fixes** | Fields can be hidden by permission, staff accounts no longer reach more than they should, and rules on who sees which records cover more pages. **To do:** Projects that already hide a field on their own pages must also mark it as restricted, or general views still show it. |
| 1.20.2<br>26 December 2026 | Bug fixes | The Updates window now shows the right result for each update, plus activity log sorting and Excel export fixes. |
| 1.20.1<br>26 December 2026 | Improvements, bug fixes | Google and Apple sign-in fields and the captcha switch are clearer, and the free space check before a restore is corrected. |
| 1.20.0<br>26 December 2026 | New, improvements, bug fixes, **security fixes** | Linked apps and devices, public page pop-ups, lighter pages and clearer updates, with security fixes for data access and old registration links. **To do:** Needs an application image built with DjangoLux 1.17 or later. Projects whose browser security rules still allow unsafe scripts must fix them first. |

</details>

## 1.19: December 2026

Safer stored secrets and sign-ins, connected Google and Apple accounts, and downloads that no longer hold up the site.

- **Separate key for secrets:** A dedicated server key protects stored secrets, so the main site key can change without losing them.
- **Restore from another server:** A backup from another server can be restored by entering that server's key once.
- **Connected Google and Apple:** See, connect and disconnect the Google and Apple accounts that sign you in, from your profile.
- **Captcha on public forms:** Turn on a built-in browser check against bots on public forms, with no puzzle and no outside service.
- **Better downloads:** Large downloads no longer tie up the site, and interrupted backup and report downloads can continue.
- **Optional built-in HTTPS:** The standard setup can now serve the site over HTTPS itself when you switch it on.
- **Stay signed in:** Restarting or emptying the site's temporary memory no longer signs everyone out.
- **Release notes for updates:** The Updates card shows release notes, including for skipped releases and for Composer.

<details><summary>All 5 versions of 1.19 (3 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.19.4<br>24 December 2026 | Improvements, bug fixes, **security fixes** | Protects leftover document files, two-factor sign-in, password changes and picture uploads, and turns scans into PDF pages faster. |
| 1.19.3<br>24 December 2026 | Bug fixes, **security fixes** | Activity log entries and the records they mention now show only to people allowed to see them. **To do:** Projects that customised who sees audit entries in the activity log must move to the new method. |
| 1.19.2<br>24 December 2026 | Bug fixes | Menus saved before 1.19 no longer show links to downloads, the mail test stays valid after settings imports, and some actions in lists work again. **To do:** A project whose menu links to a download on purpose must mark that page to keep the link. |
| 1.19.1<br>23 December 2026 | Bug fixes | The background task service no longer shows as unhealthy on small servers when it is working. |
| 1.19.0<br>23 December 2026 | New, improvements, bug fixes, **security fixes** | A separate key for secrets, connected Google and Apple accounts, captcha and optional HTTPS, plus security fixes for private records, uploads and logged secrets. **To do:** Update Composer to 1.13 and run its repair. Projects that use the old archive form styles or the Babel package must adapt first. |

</details>

## 1.18: December 2026

Sign-in with Google, Apple or an emailed code, tidier System Settings and readable themes.

- **Google and Apple sign-in:** People can sign in, or sign up when public registration is on, with a Google or Apple account. Works from 1.18.4.
- **Sign in by emailed code:** A site can let people sign up and sign in with a 6-digit code sent by email, without any password.
- **Terms and privacy agreement:** Site owners can paste their terms and privacy policy, require agreement at sign-up, and each agreement is recorded.
- **Tidier System Settings:** System Settings are grouped into panels with one row per setting, so there is less scrolling.
- **Readable themes:** Text on the main staff pages and the sign-in page is readable in all 12 themes, including the dark ones.
- **Faster long lists:** Pages with long lists, such as users and the activity log, open faster, most noticeably in Arabic.
- **Sidebar for staff only:** The sidebar can be shown to staff only, while other visitors see pages without it.

<details><summary>All 11 versions of 1.18 (4 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.18.10<br>19 December 2026 | Bug fixes | Saving or deleting certain records in some projects no longer fails with an error. |
| 1.18.9<br>19 December 2026 | Improvements, bug fixes | No more white buttons in dark themes, faster long lists, an honest update check, and other bug fixes. |
| 1.18.8<br>18 December 2026 | Improvements | System Settings are easier to read, with faint lines between options and small choices sharing a line. |
| 1.18.7<br>18 December 2026 | Bug fixes, **security fixes** | Closed menus no longer catch clicks, profile photos no longer keep their location, and other phone and photo fixes. **To do:** A profile photo stored earlier stays as it was until it is uploaded again. |
| 1.18.6<br>17 December 2026 | Bug fixes | Sign-up and password reset appear only when email can be delivered, and buttons stay in place on phones. **To do:** If your mail provider needs no login, send one test email from System Settings after updating. |
| 1.18.5<br>17 December 2026 | Improvements, bug fixes | Switched-off settings keep their values when saved, and System Settings pages are aligned and readable in dark themes. **To do:** Settings already cleared by an earlier save have to be set once more. |
| 1.18.4<br>17 December 2026 | Improvements, bug fixes, **security fixes** | Closes holes that let staff raise their own rights or change account email too easily, and fixes Google and Apple sign-in. **To do:** Update soon and look for administrators you do not know in the user list. If email options are locked again, send a test email and save. |
| 1.18.3<br>16 December 2026 | Improvements, bug fixes, **security fixes** | Main staff pages and sign-in are readable in every theme, settings open with saved values, and typed mail passwords no longer stay in the browser. |
| 1.18.2<br>15 December 2026 | Improvements, bug fixes, **security fixes** | Strengthens the sign-in lock without shutting out the account owner, who is now warned about it, and other fixes. |
| 1.18.1<br>14 December 2026 | New, improvements, bug fixes | Tidier System Settings, a sidebar option for staff only, a password reset that reports its result, and other bug fixes. **To do:** Weather now works only through Composer and is hidden without that support, so update Composer to 1.12.4. |
| 1.18.0<br>10 December 2026 | New | Arrived: sign-in by emailed code, recorded agreement to terms and privacy policy, and Google and Apple sign-in, which works from 1.18.4. **To do:** Needs Python 3.12 or later (rebuild older images first), Celery background tasks are no longer supported, and Google or Apple sign-in needs Composer 1.12.4. |

</details>

## 1.17: November 2026

A fix line that closes security holes and makes updates, backups and outages behave better.

- **Stronger browser protection:** New sites block injected scripts and styles in the browser, and existing sites can now adopt the same strict rules.
- **Update limits:** Whoever runs a site can now allow all updates, only quick built-in updates, or none.
- **Safer new projects:** New sites get no default admin password and a random database password.
- **Update warnings shown:** After a full application update, you can now see any warnings reported while it was installed.

<details><summary>All 5 versions of 1.17 (1 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.17.4<br>9 December 2026 | Bug fixes | A failed update now says why, the update window's heading matches what happened, and new projects pass their own tests. |
| 1.17.3<br>7 December 2026 | Bug fixes | Applying email settings from the Options window works again, and Options no longer flashes after loading. |
| 1.17.2<br>7 December 2026 | Bug fixes | System Settings can be saved again despite a hidden invalid value, and the email sender can include a display name. |
| 1.17.1<br>3 December 2026 | Improvements, bug fixes | Public pages load their fonts again, faded labels are easier to read, updates your setup cannot run are no longer offered, and other bug fixes. |
| 1.17.0<br>28 November 2026 | New, improvements, bug fixes, **security fixes** | Closes security holes in sign-in, user management, uploaded files and more, handles outages cleanly, and adds update limits. **To do:** Sites need Django 5.2 and Composer 1.11 or later, and existing ones must run Composer's check and repair to protect uploaded files. |

</details>

## 1.16: November 2026

DjangoLux now runs its own background work, with tighter security, public pages and faster everyday screens.

- **Own background worker:** Backups, restores, text reading and scheduled jobs now run through DjangoLux's own worker, with no separate task tool needed.
- **Lighter public pages:** Sites can offer simple, locked-down pages to the public and limit how often anonymous visitors can submit their forms.
- **Long jobs in background:** Exporting entries and resetting data show progress while they run, and emails are sent without making you wait.
- **Website scanning permission:** A website can scan through ScanLink only after you allow it once on your computer.
- **Clearer email setup:** The email settings show what is in use, and a failed send says where it failed and how to fix it.
- **Back inside pop-ups:** Views opened inside a pop-up window stack, and Back returns to the previous one instead of closing it.
- **Updates from private storage:** Sites whose application is kept in a private registry can get update notices and update from inside the app.

<details><summary>All 7 versions of 1.16 (5 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.16.6<br>25 November 2026 | Bug fixes | Screens refresh properly after updates, pop-ups opened by a link appear, and confirming your password no longer signs you out. |
| 1.16.5<br>24 November 2026 | Improvements, bug fixes, **security fixes** | Emails and long jobs run in the background, pages load less, and notification emails no longer show other recipients' addresses. **To do:** Projects whose own scripts use DjangoLux parts, such as the date picker, must load those scripts later (deferred). |
| 1.16.4<br>24 November 2026 | Improvements, bug fixes | Pages are much smaller to load, especially in Arabic, choice cards fill their row, and text reading options stay greyed out until switched on. |
| 1.16.3<br>23 November 2026 | New, improvements, bug fixes, **security fixes** | Safer new installations, updates from private registries, a working Skip on first sign-in, readable dark themes and other bug fixes. **To do:** Existing projects must copy the new web server and image protections by hand and rebuild; private registry updates need Composer 1.10.3. |
| 1.16.2<br>19 November 2026 | Improvements, bug fixes, **security fixes** | Outgoing mail now verifies the provider's identity, email settings and failure messages are clearer, and new installations start update services correctly. **To do:** Rebuild the application on 1.16.2 and run Composer 1.10.2's stack repair; private or self-signed mail certificates must be trusted, or the check switched off. |
| 1.16.1<br>17 November 2026 | Bug fixes, **security fixes** | Sites can name their trusted front server so visitors cannot fake their address, and public form limits count correctly. **To do:** To get the address protection, run the stack repair with Composer 1.10.1 or later and name your front server in the settings. |
| 1.16.0<br>16 November 2026 | New, improvements, bug fixes, **security fixes** | DjangoLux's own background worker and public pages arrived, with security holes closed in pages, pop-ups, spreadsheet exports, scanning and backup restore. **To do:** Rebuild the application on 1.16 instead of updating in place, run the stack repair with Composer 1.10 or later, restart; move project tasks off Celery. |

</details>

## 1.15: October 2026

Text reading from documents, personal table columns and much tighter protection of stored files.

- **Text from documents:** DjangoLux reads the text in scanned documents, so you can view it and find documents by what they say.
- **Your own table columns:** Each person can reorder and hide table columns for themselves, within what the administrator allows.
- **Easier scanner setup:** ScanLink sets up its secure connection on Windows automatically and guides you when the browser needs permission.
- **Public documents:** A project can let visitors open chosen documents without signing in.

<details><summary>All 5 versions of 1.15 (2 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.15.5<br>8 November 2026 | Bug fixes, **security fixes** | Backups and replaced document files stay private, unused-image clean-up keeps images still in use, and updates restart the site reliably. **To do:** Move any backups kept in a public folder, and rebuild the application to get the restart fix. |
| 1.15.4<br>6 November 2026 | New, improvements, bug fixes | Reports work for every period and have search suggestions, documents can be made public, saving PDFs works again, plus other fixes. |
| 1.15.3<br>31 October 2026 | **Security fixes** | Urgent: closes a hole that let people without signing in download stored files. Every site should update now. **To do:** Update now, then run the stack repair with Composer 1.9.2 or later; a hand-edited web server setup must be changed by hand. |
| 1.15.2<br>30 October 2026 | Improvements, bug fixes | Saving from the unsaved-changes prompt no longer creates duplicates, column hiding uses an eye icon, and PDFs download only once. |
| 1.15.1<br>27 October 2026 | New, improvements, bug fixes | Text reading from documents, personal table columns and easier scanner setup arrived, and saving settings no longer loses the system name. **To do:** Needs Composer 1.9 or later; coming from 1.14 or older, rebuild the application on 1.15.1 instead of updating in place. |

</details>

## 1.14: October 2026

Choose and arrange table columns, with more control over backups and services.

- **Table column builder:** Administrators can choose, order and rename table columns, add icons and set the default sorting.
- **Start and stop services:** Superusers can start and stop helper services from the Operations panel, confirming with their password.
- **Choose backup parent:** When making an incremental backup, you can choose which earlier backup it builds on, or leave it automatic.
- **Order page buttons:** Administrators can drag the navigation buttons on pages into the order they want.

<details><summary>All 2 versions of 1.14</summary>

| Version | What it is | In short |
|---|---|---|
| 1.14.1<br>26 October 2026 | New | Each person can reorder and hide table columns for themselves, within what the administrator allows. |
| 1.14.0<br>24 October 2026 | New, improvements, bug fixes | Arrived: a table column builder, choosing which earlier backup a new one builds on, section search, and starting and stopping services. **To do:** Needs Composer 1.8.0 or later. |

</details>

## 1.13: October 2026

A new Operations panel to check, repair and restart a site from the browser.

- **Operations panel:** Superusers can check the installation, apply repairs, restart services and read logs from the Options page.
- **Backup history tables:** Backup and restore history is split into pages, with actions on each row and a confirmation before deleting.
- **Built-in maintenance page:** The page shown while a site is down now comes with Composer, and a project can still use its own.

<details><summary>All 3 versions of 1.13</summary>

| Version | What it is | In short |
|---|---|---|
| 1.13.2<br>23 October 2026 | Improvements, bug fixes | Backup history is split into pages, its row buttons move into a menu, and the backup page fits beside the open sidebar. |
| 1.13.1<br>23 October 2026 | Bug fixes | Logo and font uploads work again during first setup, the always-open search box no longer shows an extra icon, and other bug fixes. |
| 1.13.0<br>23 October 2026 | New, improvements, bug fixes | Arrived: the Operations panel and a maintenance page provided by Composer, plus PDF viewer zoom and fullscreen fixes. **To do:** Update Composer to 1.7.0 for the panel, and for the maintenance page run its repair, then recreate the web and background services. |

</details>

## 1.12: October 2026

Documents attached to records, with page editing, scanning and history, plus safer deleting and settings saving.

- **Documents on records:** Once a project turns it on for a record type, people with permission can view, upload, scan, download and edit the record's document.
- **Better page editor:** Turn images into PDF pages without losing quality, rotate pages, fit them to A4 and reorder them.
- **Document history:** Replaced documents are kept, and the history shows who changed each one.
- **Safer deleting:** Deleting many records at once now hides them instead of erasing them, and users with past activity are never erased.

<details><summary>All 4 versions of 1.12</summary>

| Version | What it is | In short |
|---|---|---|
| 1.12.3<br>21 October 2026 | Improvements | Behind-the-scenes cleanup of how themes and pages are built, with no change to how they look. |
| 1.12.2<br>21 October 2026 | Improvements, bug fixes | Two people saving different settings no longer overwrite each other, and the review of imported settings is grouped by settings page, with other fixes. |
| 1.12.1<br>21 October 2026 | Bug fixes | Saving or importing settings no longer wipes values you did not change, including the saved mail password, and other bug fixes. |
| 1.12.0<br>18 October 2026 | New, improvements, bug fixes | Documents on records with page editing, scanning and history, plus safer deleting of records and users. **To do:** Developers whose project relies on bulk delete erasing records must change it, because those records are now only hidden. |

</details>

## 1.11: October 2026

Much faster and more flexible backups, built-in PDF tools and a clipboard to speed up data entry.

- **Incremental backups:** Back up only what changed since the last backup, and restore the whole chain in one go.
- **Faster, clearer backups:** Backups run much faster, can be cancelled, show progress and time left, and only one runs at a time.
- **Backup choices:** Choose how a backup is locked (server key, passphrase or none) and whether system data is included.
- **PDF tools:** Sites that turn them on can view PDF files, edit their pages and keep their history.
- **Entry clipboard:** When switched on, save pieces of text while filling forms and insert them again with one click.
- **User reports for managers:** People allowed to view reports can open a user's activity report for the records they are allowed to see.
- **Hide unused permissions:** Projects can hide permissions for switched-off features without removing them from people who already have them.

<details><summary>All 2 versions of 1.11</summary>

| Version | What it is | In short |
|---|---|---|
| 1.11.1<br>13 October 2026 | Improvements, bug fixes | PDF settings moved into System Settings, pop-up forms get the entry helpers, and pop-up titles follow your language. |
| 1.11.0<br>12 October 2026 | New, improvements, bug fixes | Incremental backups, PDF tools and the entry clipboard arrive, and updates once again back up first. **To do:** Upgrading from 1.10 requires rebuilding the project image. |

</details>

## 1.10: September 2026

Weather, landing pages set by administrators, previews of settings before saving, and outside calls made through Composer.

- **Weather:** Show current weather for up to ten places in the top bar, user menu, a floating bubble or a dashboard card.
- **Safer internet access:** The site can use outside services without the app itself having internet access; Composer makes those calls.
- **Assigned landing pages:** Administrators can choose which page a user or group lands on after signing in.
- **Project settings in one place:** A project's own settings can be grouped into one tile and filled in during first-time setup.
- **Preview settings before saving:** See changed system settings on real pages of the site, including the sign-in and home pages, before saving them.

<details><summary>All 4 versions of 1.10 (1 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.10.3<br>12 October 2026 | New | Sites that turn them on get PDF tools: view PDF files, edit their pages and keep their history. **To do:** Needs the application image rebuilt. |
| 1.10.2<br>9 October 2026 | Improvements, bug fixes | Updates and rollbacks started from the browser take a backup first again, and stop if that backup fails. |
| 1.10.1<br>1 October 2026 | Improvements, bug fixes | The updates card refreshes by itself, shows correct status and can re-check the application image on its own. |
| 1.10.0<br>30 September 2026 | New, improvements, bug fixes, **security fixes** | Adds weather, assigned landing pages, settings previews and outside calls through Composer; in new projects the update helper reaches only its own folder. **To do:** Run Composer 1.6.0 or later and its repair. Projects must replace the removed search filter and archive file parts first. |

</details>

## 1.9: September 2026

Updates and upkeep from the browser: a beta option, deployment checks and repairs, and clearer sign-in.

- **Deployment check and repair:** Administrators can check the server setup from the browser, preview suggested repairs and apply them with their password.
- **Opt into beta releases:** Administrators can choose to receive beta releases and set how often the site checks for updates.
- **Updates in one card:** Site, image, server check, helper agent and backup share one card, and the Composer agent can be updated there.
- **Show password button:** Every password field has an eye button to show what you typed.

<details><summary>All 5 versions of 1.9</summary>

| Version | What it is | In short |
|---|---|---|
| 1.9.4<br>25 September 2026 | New | Whoever installs a site can skip loading its prepared settings file and use the setup wizard instead. **To do:** Requires Composer 1.5.3 or later. |
| 1.9.3<br>24 September 2026 | New, improvements, bug fixes | Updates and server checks share one card, password fields can be revealed, and the sign-in page explains when the browser cannot keep you signed in. **To do:** The server check, repairs and Composer agent update on the card need Composer 1.5.2 or later; everything else works with 1.4.1. |
| 1.9.2<br>23 September 2026 | New | Suggested server repairs can now be previewed and applied from the browser. **To do:** Previewing and applying repairs needs Composer 1.5.1 or later. |
| 1.9.1<br>23 September 2026 | New | Administrators can run a check of the server setup from the Options page. **To do:** The server check needs Composer 1.5.0 or later; everything else works with 1.4.1. |
| 1.9.0<br>23 September 2026 | New, improvements, bug fixes | Administrators can opt into beta releases and set how often updates are checked, and pop-up forms no longer lose switch values on save. **To do:** Requires Composer 1.4.1 or later; update Composer first. |

</details>

## 1.8: August 2026

Composer takes over updates, plus page ribbons, a media library, settings import and many titlebar improvements.

- **Updates through Composer:** Approved updates and rollbacks are now carried out by the separate Composer tool, from outside the running site.
- **Page ribbons:** Lists can show a configurable band with the page title, filters, actions and tabs, adjusted from System Settings.
- **Image and font library:** Superusers can upload, reuse and clean up images and fonts in one place, and phones can take pictures directly.
- **Import settings:** Load a settings file, review every change before applying it, and undo the import with one click.
- **Homepage and search settings:** Choose the home page and control global search from their own settings steps.
- **Permanent data reset:** Data reset can now delete records for good, including the recycle bin, after you type a confirmation word.
- **Titlebar actions:** Group titlebar buttons behind one arrow and drag them into the order you want.
- **Optional scanning:** Document scanning can be switched on per site, with scanner installers offered for download and version checks.

<details><summary>All 14 versions of 1.8 (1 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.8.13<br>7 September 2026 | Bug fixes | The record history and deleted-record switches can be turned off again, and a plain save no longer reopens the form. **To do:** Projects with their own "save and add more" button must make it send a value. |
| 1.8.12<br>6 September 2026 | Bug fixes, **security fixes** | Live sites now refuse a placeholder secret key, right-click View and Edit open again, and tooltips stop jumping, plus other bug fixes. **To do:** A live site with a missing or placeholder secret key will not start until a real one is set. |
| 1.8.11<br>5 September 2026 | Bug fixes | Updates installed through Composer now bring their new styles and scripts, so pages no longer look broken afterwards. |
| 1.8.10<br>5 September 2026 | Improvements, bug fixes | The rollback button returns, installed updates stop being offered, and all titlebar buttons can be reordered, plus other fixes. **To do:** Installing this version from the site needs Composer 1.3.11 or newer. |
| 1.8.9<br>5 September 2026 | Bug fixes | The update button works again, and finished updates and rollbacks are now reported correctly. **To do:** Sites on 1.8.0 to 1.8.8 cannot install this version with the update button; update from the server this one time. |
| 1.8.8<br>4 September 2026 | New, bug fixes | Titlebar buttons can be grouped under the bar and dragged into order, and the Composer version needed for updates is corrected. **To do:** Installing updates from the site needs Composer 1.3.10 or newer. |
| 1.8.7<br>4 September 2026 | Bug fixes | The ribbon builder no longer opens empty, and other content loaded into pop-up windows now works properly. |
| 1.8.6<br>4 September 2026 | Bug fixes | The updates card is no longer wrongly disabled, shows current versions, and explains when the background worker has stopped responding. |
| 1.8.5<br>3 September 2026 | Improvements, bug fixes | Signing out works on sites served under a sub-address, projects can choose the sign-out page, and detail windows can show extra values. |
| 1.8.4<br>3 September 2026 | New, improvements | Added instant image and font uploads on any form, clean-up of unused files, camera capture and permanent data reset. |
| 1.8.3<br>2 September 2026 | New, improvements | Easier menu and ribbon builders, editable ribbon buttons, a clearer sections screen and better phone layouts. |
| 1.8.2<br>29 August 2026 | New, improvements, bug fixes | Added page ribbons, name search for linked records, image and font management, faster lists and active session control. **To do:** Installing this version from the site needs Composer 1.3.10 or newer. |
| 1.8.1<br>19 August 2026 | Improvements, bug fixes | Importing settings now drops menu links to pages that no longer exist, and the documentation was reorganised and updated. |
| 1.8.0<br>18 August 2026 | New, improvements, bug fixes | Composer now runs updates, with settings import, a media library, homepage and search settings, optional scanning and many fixes. **To do:** Site updates now need the Composer service running, scanning must be switched on again, and custom code using removed paths needs updating. |

</details>

## 1.7: August 2026

Email setup with a test message, much better reports and backups, and more dependable updates.

- **Email setup step:** Set up outgoing email in its own step and send a test before mail-based options can be switched on.
- **Better reports:** Build reports for more periods, print them with charts, and download the actual records as an Excel file.
- **Sturdier backups:** Backups show live progress, retry by themselves after a failure, and can be retried with a button.
- **Recovery from failed updates:** A failed or outdated update now falls back to the installed version instead of leaving the site in maintenance.
- **Custom themes and fonts:** Projects can add their own colour themes and fonts, and people can pick them.
- **Sidebar unread counts:** Sidebar entries show how many unread notifications each person has.
- **Sign out other devices:** When changing your password you can also sign out your other devices.

<details><summary>All 2 versions of 1.7</summary>

| Version | What it is | In short |
|---|---|---|
| 1.7.1<br>6 August 2026 | Improvements, bug fixes | Restoring a backup now shows progress and reports the result, large upload errors are clearer, and deployments fail less often. **To do:** Existing sites need Composer 1.3.5 or newer and should run its check with the fix option, so setup runs only once per start. |
| 1.7.0<br>6 August 2026 | New, improvements, bug fixes | Added email setup with testing, printable reports, sturdier backups, custom themes and fonts, and more dependable updates. **To do:** Updating the site image from the screen needs Composer 1.3.2 or newer. |

</details>

## 1.6: July 2026

Safer server setup for new sites, a sample data tool and smoother updates.

- **Safer server setup:** Only one dedicated part of the site's server setup is now allowed to change the running services.
- **Sample data:** Developers can fill a project with realistic sample records, previewing what will be created first.
- **No separate admin site:** New projects no longer include Django's own admin pages, since DjangoLux's screens cover that work.

<details><summary>All 2 versions of 1.6</summary>

| Version | What it is | In short |
|---|---|---|
| 1.6.1<br>29 July 2026 | Bug fixes | An update still installs if a newer version appears meanwhile, and older projects can update again. |
| 1.6.0<br>29 July 2026 | New, improvements | Added a tighter server setup and a sample data tool, and new projects no longer include Django's admin pages. **To do:** Existing sites get the tighter server setup by running Composer's check with its fix option. |

</details>

## 1.5: July 2026

A central control panel connection, a site health check, and more control over tables and records.

- **Control panel connection:** Connect a site to a central control panel by pasting its address and a one-time code.
- **Site health check:** A health check reports setup, security and database problems and can fix the safe ones.
- **Table action menu:** Choose whether row actions open by right-click, from a three-dot column, or both.
- **Record history and deleted items:** Permitted users can see who created and changed records, and superadmins can review deleted ones.
- **Arabic spelling search:** Projects can offer search that finds Arabic words despite common spelling differences.
- **Release setup for new projects:** New projects come with an automatic release process, and you choose their image and code repository names.

<details><summary>All 11 versions of 1.5</summary>

| Version | What it is | In short |
|---|---|---|
| 1.5.10<br>27 July 2026 | New, improvements, bug fixes | Added a row action column, record history and deleted-item views, a Layout settings step and cleaner pop-up windows, plus other fixes. **To do:** The built-in default time zone is now UTC instead of two hours ahead of it, so sites relying on it must set their own. |
| 1.5.9<br>26 July 2026 | New, improvements, bug fixes | Added a site health check, and fixed broken styling after updates and update progress that froze during the backup, plus other fixes. **To do:** Existing sites get the styling fix only after rebuilding their image, and can delete the old separate database backup and database admin services. |
| 1.5.8<br>25 July 2026 | New | New projects come with an automatic release process and ask for their image and repository names. |
| 1.5.7<br>24 July 2026 | Bug fixes | The updates card now shows the application version for more projects. |
| 1.5.6<br>24 July 2026 | Improvements, bug fixes | Connecting to the control panel now shows success and error messages, and its screen has a clearer design and place. |
| 1.5.5<br>24 July 2026 | Bug fixes | Connecting a site to the control panel now works. |
| 1.5.4<br>24 July 2026 | Improvements | The update review window now shows which DjangoLux version a new application image includes. |
| 1.5.3<br>24 July 2026 | Improvements, bug fixes | Projects can read their version from their release file, and the maintenance page is repaired for older setups. |
| 1.5.2<br>24 July 2026 | Bug fixes | A prepared setup file is now applied reliably when a site starts for the first time. |
| 1.5.1<br>23 July 2026 | New | Added a screen for connecting a site to the central control panel without editing files; connecting from it works from version 1.5.5. |
| 1.5.0<br>23 July 2026 | New, bug fixes | Added the link to a central control panel, and updates can no longer run on top of each other. **To do:** Existing sites must move to the new Composer agent service, which Composer 1.2 handles. |

</details>

## 1.4: July 2026

Site-wide search, password reset, automatic sign-out, a more flexible options page and safer updates.

- **Global search:** A search box in the top bar finds pages, settings and actions, and optionally your records.
- **Forgotten password reset:** Users can reset a forgotten password by email, once an admin turns it on and email is set up.
- **Automatic sign-out:** Admins can sign users out after inactivity, with a warning first, or when the browser closes.
- **Options page layouts:** Admins can show the options page as cards, tabs or a compact list.
- **Bulk admin actions:** A superuser can make all regular users choose a new password and, from 1.4.2, clear all data of chosen record types.
- **Project cards and settings:** Projects built on DjangoLux can add their own cards and settings to the options page.
- **Skip an update:** Admins can skip a version they do not want, so it is not offered again.
- **Resizable table columns:** Users can drag table columns to the width they want, and the widths are remembered.

<details><summary>All 16 versions of 1.4</summary>

| Version | What it is | In short |
|---|---|---|
| 1.4.15<br>23 July 2026 | New, improvements | Adds a language switch button in the top bar and a choice of starting page for the breadcrumb trail. |
| 1.4.14<br>22 July 2026 | Bug fixes | Fixes system names not saving in branding and makes background update checks reliable, plus other bug fixes. |
| 1.4.13<br>22 July 2026 | Improvements, bug fixes | Improves how new projects are built and updated, and fixes overlapping text in the updates panel. |
| 1.4.12<br>18 July 2026 | New | The app update window can show the project's own release notes. |
| 1.4.11<br>18 July 2026 | Improvements, bug fixes | Rejected file uploads now show why, and files that are too large can be flagged before sending. |
| 1.4.10<br>18 July 2026 | New, bug fixes | Table columns can now be resized, and narrowed columns no longer spill into their neighbours. |
| 1.4.9<br>18 July 2026 | Improvements, bug fixes | Fixes a failed app update leaving the site stuck in maintenance, adds a re-check button, and other update improvements. |
| 1.4.8<br>17 July 2026 | New, bug fixes | Update versions can be skipped, retries of failed ones ask first, and a stuck maintenance screen is fixed. |
| 1.4.7<br>15 July 2026 | Improvements, bug fixes | The updates panel shows the version on offer, and important notices no longer disappear by themselves. |
| 1.4.6<br>12 July 2026 | Bug fixes | Saving a project's settings window now closes it instead of opening it again. |
| 1.4.5<br>12 July 2026 | Improvements, bug fixes | Easier menu editors with a name for each language, and fixes for sites installed under a sub-address. |
| 1.4.4<br>11 July 2026 | New, bug fixes | Fixes the chosen theme resetting when settings are saved, and adds project settings and an options page shortcut. |
| 1.4.3<br>10 July 2026 | New, improvements, bug fixes | Projects can add options cards, task status is checked on request, and duplicate Save buttons are fixed. |
| 1.4.2<br>10 July 2026 | New | Adds password reset by email, a lockout countdown and a data reset tool. |
| 1.4.1<br>9 July 2026 | New, improvements, bug fixes | Adds options page layouts, forced password changes and sign-up defaults, and makes settings open much faster. |
| 1.4.0<br>9 July 2026 | New, bug fixes | Adds global search and automatic sign-out, and the whole site now follows your chosen language. |

</details>

## 1.3: July 2026

Permission groups, app updates started from the site, and stronger, configurable sign-in and privacy options.

- **Permission groups:** Admins can bundle permissions into named groups, assign them to users, and see who added whom and when.
- **App updates from the site:** A superuser can start a full app update from the site, with a backup first and live progress.
- **Configurable sign-in security:** Admins can set when repeated failed sign-ins lock someone out, and the minimum strong password length.
- **Privacy notice and consent:** Sites can show a privacy notice on sign-in and sign-up, and require new users to accept the terms.

<details><summary>All 7 versions of 1.3</summary>

| Version | What it is | In short |
|---|---|---|
| 1.3.6<br>7 July 2026 | New, improvements, bug fixes | Adds privacy consent, sign-in lockout and password length settings, and fixes pages looking unstyled after updates. |
| 1.3.5<br>5 July 2026 | Improvements | The updates panel is more compact and easier to read, with clear status icons. |
| 1.3.4<br>5 July 2026 | Improvements | The updates panel now also shows the application version, update status and when it was last checked. |
| 1.3.3<br>5 July 2026 | Improvements, bug fixes | App updates keep showing live progress while the site restarts, then return you to your page. |
| 1.3.2<br>4 July 2026 | Improvements | An app update is now offered whenever a newer version of your application has been published. |
| 1.3.1<br>4 July 2026 | New | Full app updates can be started from the site, and the update window shows short release highlights. **To do:** Full app updates only work when Composer's separate update service runs alongside the site. |
| 1.3.0<br>4 July 2026 | New, improvements, bug fixes | Adds permission groups and a live status for background tasks, and fixes hard-to-read text in dark themes. |

</details>

## 1.2: June 2026

Updates from inside the site, safer and more flexible backups, and many new appearance and settings choices.

- **Built-in updates:** An administrator can update DjangoLux from the Options page, with checks, a safety backup, progress shown and a way to roll back.
- **Scheduled backups:** Backups can now run on a schedule, with old ones removed automatically by age or number.
- **Full or quick backup:** Choose a full backup with uploaded files or a quick one with data only, and follow its progress on screen.
- **Display and layout choices:** Set form spacing, pop-up window size, fixed table headers and striped rows; each user can pick their own spacing and pop-up size.
- **Public page settings:** Choose the theme, page title and description visitors see, and whether the top bar and sidebar appear.
- **Page footer:** Every page can show a footer with your own text and link, or you can turn it off.
- **Email setup help:** Pick a known email provider, send a test message, and alert chosen people when sending fails.
- **Delete permission for staff:** Staff can now be given permission to delete specific kinds of records, instead of only the top administrator.

<details><summary>All 15 versions of 1.2 (3 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.2.14<br>30 June 2026 | Improvements, bug fixes | Admin tools are gathered in one panel, administrators are told after an update, and pop-up window size choices and duplicate landing pages are fixed. |
| 1.2.13<br>29 June 2026 | New, improvements, bug fixes | New layout choices, public page settings and a switch for the sign-up bot trap, plus a fix for settings steps that showed blank. |
| 1.2.12<br>26 June 2026 | New, improvements, bug fixes | The footer can be turned off or given a link, buttons show a spinner while working, and the footer no longer covers the sidebar. |
| 1.2.11<br>26 June 2026 | New, improvements, bug fixes, **security fixes** | Adds a page footer and delete permissions for staff, improves the backup file viewer, and closes a gap in who could see Delete. |
| 1.2.10<br>24 June 2026 | New, improvements, bug fixes | Choose a quick or full backup, including before updates, which is now much faster by default. Skipping first-time user setup no longer loops. |
| 1.2.9<br>24 June 2026 | Improvements, bug fixes, **security fixes** | Backups show live progress and send notifications, user reports match the chosen time period, and newly created projects block public access to backup files. **To do:** Existing projects must add the new rule that blocks public access to the backup folder to their own web server settings. |
| 1.2.8<br>24 June 2026 | Bug fixes | Fixes an error on the section management page. |
| 1.2.7<br>24 June 2026 | Bug fixes | Fixes updates failing and leaving the site stuck in maintenance mode. **To do:** Sites on 1.2.4 to 1.2.6 must rebuild and redeploy once to get this version. |
| 1.2.6<br>24 June 2026 | Bug fixes | Replaces the withdrawn 1.2.5 and fixes its database problem with backups during updates. **To do:** Sites that already installed 1.2.5 must run a one-time database correction. |
| 1.2.5<br>24 June 2026 | New, bug fixes | Adds scheduled backups with automatic cleanup; this version was later withdrawn and replaced by 1.2.6. |
| 1.2.4<br>23 June 2026 | Improvements, bug fixes | Fixes built-in updates that always failed, shows update progress, and stops browsers offering to save the confirmation password. **To do:** Sites on 1.2.2 or 1.2.3 must rebuild and redeploy once to get this version. |
| 1.2.3<br>23 June 2026 | New | Adds email provider presets, a test email button and alerts when sending fails. |
| 1.2.2<br>23 June 2026 | New, improvements, bug fixes, **security fixes** | Adds updates from inside the site with recovery when they are interrupted, and keeps passwords and keys out of update logs. **To do:** Existing projects must run a one-time setup command and rebuild once before they can update from inside the site. |
| 1.2.1<br>22 June 2026 | Bug fixes | Fixes choosing English at first-time setup, and places the setup page header correctly in both writing directions. |
| 1.2.0<br>21 June 2026 | New, improvements, bug fixes | Choose the setup language before first-time setup, with permission descriptions added and fixes to the setup page and top bar styles. |

</details>

## 1.1: June 2026

Adds notifications, stronger sign-in protection, a clearer activity log and a first-time setup for new users.

- **Notifications:** People get on-screen and title bar notifications about changes, with email delivery as an option and settings to control them.
- **Sign-in protection:** Accounts lock after repeated wrong passwords, unfinished two-step sign-ins expire, and automatic sign-out after inactivity can be enabled.
- **Stronger passwords:** Administrators can require strong passwords, with a live checklist, and make new users change their password at first sign-in.
- **Activity log categories:** The activity log separates user, system and security events, and administrators choose what gets recorded and how long it is kept.
- **Profile and first sign-in:** New users pick theme, language and fonts at first sign-in, and users can choose which page opens after signing in.
- **Title bar layout:** User menu items can be shown as a dropdown or as separate buttons in the title bar, in an order you choose.

<details><summary>The one version of 1.1 (1 with security fixes)</summary>

| Version | What it is | In short |
|---|---|---|
| 1.1.0<br>20 June 2026 | New, improvements, bug fixes, **security fixes** | Notifications, sign-in protection, activity log categories and first-time user setup arrive, with fixes for dark themes and unexpected sign-outs. **To do:** Sites already converted from django-microsys must run the provided repair step if some of their database tables are missing. |

</details>

## 1.0: June 2026

The first release under the DjangoLux name, carrying over everything from django-microsys.

- **DjangoLux first release:** Setup wizard, user and security management, staff permission levels, two-step sign-in, activity log, reports and encrypted full backup.
- **Move from django-microsys:** An existing django-microsys site can be converted to DjangoLux without losing data.

<details><summary>All 4 versions of 1.0</summary>

| Version | What it is | In short |
|---|---|---|
| 1.0.3<br>13 June 2026 | Bug fixes | Fixes clipped letters in the title bar and hides the sidebar spacing option when the sidebar is turned off. |
| 1.0.2<br>12 June 2026 | Bug fixes | Fixes step navigation in the first-time setup wizard, untranslated right-click menus and other leftovers from the rename. **To do:** Projects with their own pages, styles or scripts that use the old internal names must switch to the new ones. |
| 1.0.1<br>12 June 2026 | Improvements, bug fixes | Adds the new DjangoLux logo and fixes the packaging of the single sign-on add-ons. |
| 1.0.0<br>12 June 2026 | New | First release under the DjangoLux name, with a way to move existing django-microsys sites across. **To do:** Sites moving from django-microsys must first be on its version 2.4.1, then run the provided conversion step and switch their project to the new names. |

</details>
