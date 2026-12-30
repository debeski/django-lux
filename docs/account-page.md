# The Account Page

Everything a person can see and change about their own account, at one address:
`/accounts/profile/`, the **Account** tab of [the Options tabs](options-tabs.md).

| Section | Address | What it holds |
|---|---|---|
| **Profile** | `/accounts/profile/` | Name, [signature](user-menu.md#the-signature), picture, contact details, staff tier, how complete the account is; the person's own report and **Edit** |
| **Security** | `/accounts/profile/?section=security` | The password, two-factor methods and backup codes, [connected Google and Apple accounts](social-signin.md#connected-accounts) |
| **Devices** | `/accounts/profile/?section=devices` | The browsers the person is signed in with, trusting this one and signing out others; [linked devices](client-apps.md#linked-devices) |

- The server reads and draws only the section that is open. An unknown section shows Profile.
- Whatever begins in a section ends there: a changed password, a two-factor method, a
  connected account, a trusted or signed-out browser, a linked device, and the page on which
  an account without a password [confirms that it is you](social-signin.md#connected-accounts).
  A confirmation that is cancelled or refused leads back there too. A security notice leads
  to Security, a notice about an app or its devices to Devices.
- The password form is posted to `/accounts/profile/`, with or without a section, as
  `old_password`, `new_password1` and `new_password2`. A refused one shows Security with its
  window open.
- How complete the account is counts the name, email, phone and picture, and two-factor sign-in
  where the site offers a method.
- An account without a password reads that in Security, and has no **Change Password**
  button in either section.
- While a new password is due, `/accounts/profile/` is the only open page, at every section
  address. It shows the password alone, without the sections and without the Options tabs.
- Devices is there while the site shows the list of browsers, has a linked app, or the
  person may link one.

What a person did, when they signed in and what needs their attention stands on
[the Overview](overview-page.md).

[Profile Page](settings/profile-page.md) in System Settings decides which parts show. Its
preview shows the Overview and the three sections below each other, because a preview takes no
clicks.

## On a phone

Below 768 pixels the page has its own layout (`dlux/users/css/account_phone.css`):

- The sections are three equal choices above the page. Each block has one frame, and the entries in it
  a line between them.
- **Profile:** the picture stands beside the name, then each fact is one line, its value at the end.
  A value that does not fit beside its name goes under it.
- Buttons stand at the inline end with a short word: **Report**, **Edit**, **Password**, **Change**,
  **Disable**, **New codes**, **Trust**, **Sign out**, **Link**. The browser's technical name under a
  signed-in device is left out.
- **Edit** opens the form over the whole screen, with the low [file field](file-field.md#on-a-phone)
  for the picture and its buttons pinned at the bottom.
- With Large Text a button goes under its words, and each section is as wide as its word.

A person's details and the forms of an account in User Management look the same.

## For developers

`profile_address(section='')` in `dlux.links`, and `{% profile_address 'security' %}` from
`dlux_tags`, give the address of a section. `reverse('user_profile')` is the bare address.
`user_profile` in `dlux/views/profile.py` adds the context of the open section only; each
section has its template, `dlux/users/_account_profile.html`, `_account_security.html` and
`_account_devices.html`.

A card of a project on these pages keeps its look.
