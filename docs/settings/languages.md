# Languages

Which languages the site speaks, which one it starts in, and every word of its interface.
Step 2 of [System Settings](../system-configuration.md).

![The Languages step of System Settings](../images/settings-languages.webp)

| Setting | Default | What it does |
|---|---|---|
| **Allow User Language Override** `allow_user_language_override` | on | People choose their own language in Options, and in the titlebar when [its switcher](titlebar.md) is on. Off, everyone gets the default language. |
| **Available Languages** `languages` | English, Arabic | The table of languages, described below. |
| **Default Language** `default_language` | English | The language of visitors and of people who have not chosen one. It is the round button on a language's row. |
| **Interface Translations** `translations_override` | none | The table of texts, described below. |

## The language table

The first row adds a language:

- **Language Code**: the short code, such as `fr`.
- **Display Name**: the name people see, in that language.
- **Direction**: `LTR` for left to right, `RTL` for right to left. The whole interface mirrors itself for `RTL`.
- **Flag**: an optional emoji shown beside the name.
- **Add**: puts it in the table. When translation files hold texts in a language that is not in the table, it is suggested here; add it to offer it to people.

Each language in the table can be renamed, given another direction or flag, made the default, or removed with the bin. English and Arabic come with DjangoLux and cannot be removed.

## The translation table

Every text of the interface, one row for each key and one column for each language.

- **All parts**, or a tab for each part: DjangoLux's own texts, your project's texts, and overrides typed here.
- **Search Translations** looks in the keys and in the texts.
- **Filter**: *All*, *Missing* (a language has no text for the key), or *Overrides* (changed here).
- Type into a cell to change a text for this site. The mark under a cell says where the text comes from. Only changed texts are stored; clear one to go back to the original. A DjangoLux update keeps your changes and brings new texts beside them.

See [Translations](../translation-guide.md) for the texts of your own project.
