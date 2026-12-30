# Profile Page

What people see about themselves on their [Account page](../account-page.md) and
[Overview](../overview-page.md), and their first minute on the site.
Step 15 of [System Settings](../system-configuration.md).

![The Profile Page step of System Settings](../images/settings-profile-page.webp)

Every value is stored in `profile_config`.

## Profile page

| Setting | Default | What it does |
|---|---|---|
| **Show profile completion widget** `show_completion_widget` | on | A bar that shows how much of the account is set up: name, email, phone, picture, and two-factor sign-in where the site offers it. |
| **Show the list of browsers** `show_session_device_cards` | on | People see where they are signed in and can sign other browsers out. Linked devices of an app are shown either way. |
| **Show activity feed** `show_activity_feed` | on | The person's own recent actions on the Overview. The totals above them stay. |
| **Security nudges** `security_nudges` | Subtle | What the Overview says about the safety of the person's own account: two-factor sign-in that is off, missing backup codes, no email address, each only where the site offers it. *Off* hides these; *Subtle* and *Persistent* show the same. |

## Initial User Setup (first login)

| Setting | Default | What it does |
|---|---|---|
| **Show the first-login setup modal** `onboarding_enabled` | on | A short window at the first sign-in in which people choose their preferences. They can skip it. Superusers do not get it, and a required password change comes first. |
| **Preferences the modal offers** `onboarding_options` | all | *Theme*, *Language* and *Font*, each with its own switch, greyed out while the window is off. What people may not change is not offered. When people may set [their own landing page](home-and-public-pages.md), the window asks for that too. |
