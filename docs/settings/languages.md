# Languages

Which languages the site speaks, which one it starts in, and every word of its interface.
Step 2 of [System Settings](../system-configuration.md).

![The Languages step of System Settings](../images/settings-languages.webp)

| Setting | Default | What it does |
|---|---|---|
| **Allow User Language Override** `allow_user_language_override` | on | People choose their own language in Preferences, in the titlebar when [its switcher](titlebar.md) is on, and with the language buttons on the sign-in, sign-up and policy pages. Off, all of these disappear and everyone gets the default language. |
| **Available Languages** `languages` | English, Arabic | The languages of the site, in the [language table](#the-language-table). |
| **Default Language** `default_language` | English | The language of everyone, visitors included, who has not chosen another one. It is the round button on a language's row. |
| **Interface Translations** `translations_override` | none | The texts you changed, in the [translation table](#the-translation-table). |

## The language table

The first row adds a language:

- **Language Code**: the short code of two or three letters, such as `fr`. Leave out a region: a language added as `pt-br` falls back to the default language.
- **Display Name**: the name people see, in that language.
- **Direction**: `LTR` for left to right, `RTL` for right to left. The whole interface mirrors itself for `RTL`.
- **Flag**: an optional emoji shown beside the name.
- **Add**: puts it in the table. When translation files hold texts in a language that is not in the table, its code appears as a button below. Click it to add the language, then set its name and direction in the table.

A DjangoLux text that a language lacks shows in the default language, and in English where that lacks it too. So a language without texts can be the default at once and be translated piece by piece.

Each language in the table can be renamed, given another direction or flag, made the default, or removed with the bin. English and Arabic come with DjangoLux and cannot be removed.

## The translation table

Every text of the interface, one row for each key and one column for each language.

- **Part**: the texts come in parts. Those of your own project are first, one part for each app that has texts; then one for each component of DjangoLux, such as *Sign-in*, *Sidebar* or *Email*; *All parts* is last. A text you changed stays in its part.
- **Search Translations** looks in the keys and in the texts of every part, and each row then names its part. Choose a part to narrow what was found.
- **Filter**: *All*, *Missing* (a language has no text for the key), or *Overrides* (changed here). It looks in every part too.
- Type into a cell to change a text for this site. The mark under a cell says where the text comes from. Only changed texts are stored; clear one to go back to the original. A DjangoLux update keeps your changes and brings new texts beside them.

See [Translations](../translation-guide.md) for the texts of your own project.
