# Second Labels

A name, a title or another short field can have its text in the site's other languages too.
The record keeps its original; the other texts stand beside it in a table of DjangoLux
(`dlux_secondlabel`). A project adds no column, no migration and no code, and it works for
every model, a [`ScopedModel`](developer-guide.md) or not.

## Getting started

1. Open System Settings, step **Tables and data**, and go to **Text in the other languages** below the tables. The site needs two languages or more.
2. Look at the line **For the whole site**: the [main language](#the-main-language), the one that names are meant to be in, and *How*:

| Choice | For whom | What people notice |
|---|---|---|
| **By hand** | Names and wording that nobody but a person should write | An empty field for the second text, below the input. |
| **Suggest** | Most fields | A text is offered while they type: check, pencil or x. |
| **Automatic** | Everyday labels such as states, units and kinds | Nothing. A known text is there after the save. |

3. Press **Tick names and titles**, then **Turn on**. The fields follow the line for the whole site, now and when it changes. There is nothing to decide for each of them.
4. Where a field needs something else, tick it and choose in the bar below the list. A line such as *97% of the records are in English* with **Use English**
   says that another [main language fits it better](#a-look-at-the-records).
5. Save. Somebody who reads the site in the other language sees the second texts at once, in lists, windows and Excel files.
6. For fields on **Automatic** open the step again, then **Records** at the field, and press [**Fill records that are there**](#automatic). It names the
   frequent texts that no list knows; type them there and they join [the site's own words](#the-sites-own-words).

## Which fields can have one

A plain `CharField` that people edit, of at most 1,000 characters, unique ones included: the
second text may repeat, and the project's rules look at the original only.

| Never | Why |
|---|---|
| `TextField`, or a longer `CharField` | Only short texts take part. |
| Choices, numbers, dates, files, links, primary keys, fields that nobody edits | They are no text that people type. DjangoLux translates choices already. |
| Any other class, such as `EmailField`, `URLField`, `SlugField` or a project's own | It may hold an address or a text that the project locks. |
| A name with `password`, `token`, `secret` and the like, and what [`register_sealed_field()`](deployment-configuration.md) names | It holds a secret. |
| Models with `dlux_log_values = False` | Their values are private. The project can allow a field in code. |
| `translated_fields` of `TranslationMixin` and their language columns | The project translates them itself. |
| DjangoLux's own models and the user name, but for [the names and the signature of people and the name of a scope](#people-and-scopes) | They are none of the project's texts. |

An original without a letter, such as `4471` or `12-05-2026`, gets no second text.
`dlux.second_labels.why_not(model, field)` answers for one field.

## In the project's code

A model may give a start or a ban. A ban beats the settings, and a child class cannot lift it.

```python
class Office(models.Model):
    dlux_second_labels = {'name': 'suggest', 'town': {'mode': 'site', 'main': 'ar'}, 'code': False}
```

The entry of an administrator takes the place of the one in the code, as a whole.

## The setting

An administrator chooses in System Settings, step **Tables and data**, under
[**Text in the other languages**](settings/tables.md#text-in-the-other-languages): for the whole site, and for ticked fields that need something else.

`tables_config` holds it by model and field, with the export, the import and the undo of settings:

```json
{"second_label_site": {"mode": "suggest", "main": "ar"},
 "second_labels": {"offices.office": {"name": {"mode": "site"}, "alias": {"mode": "hand", "main": "typed"}, "code": {"mode": "off"},
                                      "town": {"mode": "suggest", "lists": ["towns"]}}}}
```

- `mode` is `off`, `hand` (by hand), `suggest` or `auto` (automatic). The mode alone may stand as
  a word: `{"name": "suggest"}`.
- `mode` may also be `site`: the field follows `second_label_site`, what is chosen for the whole site, such as `{"mode": "suggest", "main": "ar"}`.
- `main` is [the main language](#the-main-language) of the field, a language or `typed`. Without it that is the one of the whole site.
- `lists` names the [word lists](#word-lists) that the field asks. Without it that is the general one, and with `[]` none.
- A field that a parent table holds is set under the parent. The child and its proxies follow.
- `hand`: people write the second text themselves, below the field. `suggest`: a [suggestion](#suggestions) comes while
  somebody types, and a person accepts, edits or dismisses it. `auto`: a known text is [added with the save](#automatic), without asking.
- With `off` nothing is read, offered or written, and the texts stay, as do `main` and `lists`. On again, whatever still
  fits its original shows at once.
- An entry for a field that cannot have a second text has no effect. The step refuses to store a new
  one, and lists one that came with an import or from earlier with the reason.
- `label_words` beside it holds [the site's own words](#the-sites-own-words).
- `with_second_labels(catalog, strings, stored)` in `dlux.utils.second_label_choices` gives the list of the step: every field, by the table that holds it.
- **Tick names and titles** goes by the name of a field in the code: it ends in `name`, `title`, `label`, `subject` or `caption`. Not ticked are technical names
  (`file_name`, `user_name`, `model_name` and the like), names of people (`first_name`, `full_name`), and a field that the project keeps in several languages
  itself (`title_ar`, or `name` beside `name_ar`). `dlux_second_labels` of the model adds one that it turns on, and takes out one with `False` or `off`.

`SystemSettings.tables_kept` keeps a copy for a site that is put back to an earlier release for a while.

## The main language

A field can have a main language: the one that its original is meant to be in, the column that prints, exports and the project's own
pages take. In a form the text in it stands on top and the others below, always in the same place, whichever somebody typed first.

- Nothing of it is chosen: the main language is the default language of the site. `typed` ("As typed") means none: whatever stands on
  top is the original.
- It is written down with the first save of the step **Tables and data** that has a field on, and before another default language of the
  site counts. So a new default language turns no field round. Before the first setup nothing is written, and a default language that the project
  changes in its `DLUX_CONFIG` is not noticed: such a project sets `main` there.
- Where the site has the language no more, the field works as typed.
- **DjangoLux never changes the column.** It stores every original as it comes; the places change in the browser, by a person, before
  the save. Another main language rewrites nothing either.

### How the language of a text is told

By the letters of its words. Those that are the same in every language are left out: with a digit, of one or two letters, or up to five Latin
capitals (60W, HP, VISA).

| The original, with Arabic as the main language | It is | What follows |
|---|---|---|
| مصباح, مصباح 60W, A4 ورق | in it | No text in Arabic is taken beside it. |
| Lamp, HEAD OFFICE, Toyota Corolla | in another language | The Arabic text is **missing** until somebody gives it. |
| HP, A4, 4471, طابعة HP LaserJet Pro, Лампа | not sure | It stands as it is, without a sign. Every language is taken beside it. |

- English and French have the same letters. With English as the main language a French text counts as right.
- A name that is the same in both languages has the button **Same in Arabic** (`=`), which stores it as its Arabic text too.
- A short word in capitals (LAMP) counts as a code.

`told(text, main, languages)` in `dlux.second_labels` has the rule, and `window.DluxSecondLabels.told()` the same one in the browser.

### Beside an original in another language

- Pages show the text in their language, whichever way round the two stand. `missing(user, record, field)` names the main language where its text
  is not there; it is worked out when somebody asks, so it is right after an import, an `update()` and a restore. The window of a record says it below the value.
- A project's own print takes the column. Where it has to be in the main language, `{{ office|main:"name" }}` and
  `in_main(user, office, "name")` give that text, else the original.
- **An original that was typed over in another language is kept** as a text in the main language when a form saves it, and the next form offers it with *was here before*.
  It takes the place of an older text there; the log has that one. Where [Automatic](#automatic) knows the text for the new original, that one is added instead.
  Saves without a form keep nothing; the log has the change.
- A text in the main language beside an original that is in it already is kept and used nowhere: not shown, not found, not counted. After an
  `update()` or another main language the search has that right once the [cleaning](#when-a-record-changes-or-goes) has run, which the worker does soon after such a setting.
- **A list** has a small amber letter of the main language behind such a text, for whoever may change the records: `ع` where the Arabic one is missing. It is on the
  screen only, never in an Excel file, in print, in a title or in what somebody copies.
- A rule of the project that a name is there only once sees the top: "Lamp" passes it although مصباح with the text Lamp is there. The suggestion mostly
  offers مصباح then.

### A look at the records

Which main language fits a field, its records know best. A superuser asks them in the step **Tables and data**; nothing is looked at while the step opens or is saved.

- **When a field is turned on**, and with **Look at the records**, DjangoLux reads the newest and the oldest 1,000 texts of the field:

| What it says | When |
|---|---|
| *97% of the records are in English*, with **Use English** | At least 20 texts tell their language, and 90 of 100 the same one, which is not the main language of the field. The button makes it that. |
| *60% Arabic · 40% English* | Neither. The choice stays: a field with both is where a main language helps most. |
| *Mostly codes or mixed names* | Half of the texts or more tell no language. |
| *Too few records to tell* | Fewer than 20 tell one. Said after the button only, as is a field that is right already. |

  Names of makes (Toyota Corolla) are Latin letters and count as English. Whether **As typed** fits such a field better, only you know.
- **Before the main language changes**, for the whole site or for ticked fields, it says how many records are in another one and how many of them would be marked as
  without a text. The records stay as they are either way. Where none would be marked it does not ask. Nothing is saved while the question is open.
- **Records** at a field counts those without a text in the main language and shows the newest 100, each with a link where the [search at the top](search.md) has one.
  A count stops after five seconds with *More than*.

`POST /sys/api/settings/tables/label-records/` with `do` (`look`, `count` or `show`), one `field` or more (`app.model.field`) and `main` answers
`{"found": {field: …}}`. It takes up to 50 fields and about two seconds; a field that is not in the answer has to be asked for again.

## Which text shows

The language of the page, else the original. Never a third language. A text counts only beside the
original it was written for: when that changes, pages show the original again and the text is kept.
Case, spaces, Arabic vowel marks and the spellings أ/ا, ة/ه and ى/ي make no other original, so
"Visa" to "VISA" keeps its text.

A field that [`dlux_field_permissions`](developer-guide.md#fields-that-need-a-permission) hides from
a person hides its texts from them too.

| Place | What it shows |
|---|---|
| Columns of a `DluxTable`, also of a linked record (`office__name`), and the title that its row menu gives a window | The page's language, with the [amber letter](#beside-an-original-in-another-language) in the record's own fields. A `render_<column>` of the project and a column type that draws by itself keep what they draw. Links around the text stay. |
| A linked record in a column or in a record's window | The text of a field where `str(record)` is exactly that field, else `str(record)`. |
| The window of a record and the details of a section entry | The page's language. The window has the other languages in small letters below it, with *added automatically* where no person wrote the text, and says where the text in the [main language](#the-main-language) is missing. |
| Excel of a list, `fetch_excel()` | What the screen shows. |
| Activity log | Each change by a person as a line of its own, "name (العربية)". |

A page of records costs one query for each model with such a field, whatever its length and whichever
fields the project's query leaves out.

**The original stands everywhere else:** in the project's own HTML, unless it uses the filter below, in a
`__str__` of several parts, drop-downs, filters and columns of many records, tables that are no
`DluxTable`, reports, notices, mails, names of files, autofill and the client API. A list is
**sorted by the original** in every language.

### In a project's own template

```django
{% load dlux_translation %}
{% second_labels offices %}
{% for office in offices %}
  {{ office|second:"name" }} – {{ office.parent|second }}
{% endfor %}
```

`{% second_labels records %}` reads the texts of the whole list with one query, for the loop below it.
`|second:"name"` prints the field in the page's language, else as it is. `|second` without a name
prints the record itself. The filter works without the tag, with one query for each record.
`{{ office|main:"name" }}` prints the field in its [main language](#the-main-language), whatever the page's is. Use the tag above a long list for it too.
`{{ user|person_name }}` prints the [full name of a person](#people-and-scopes), or the user name where there is none.

### People and scopes

- **First and last name** of the user model can be on By hand or Suggest. Automatic is not offered: no word list knows people. A suggestion comes from
  the names of other people that the person may see, from the site's own words and from a word list that somebody chose for the field.
- **A full name shows whole or not at all**: in the page's language where each part has a text there, or is in that language already, else as it
  is. `person_name(user)` puts it together. A project's own `get_full_name()` that writes a name in another way stays as it is.
- It shows in the menu of the user, the profile, the window of a user, the lists of users and of the log, the record history, the versions
  of a PDF, the linked devices and the registrations. Reports, notices, mails and the client API have the original.
- **The signature**, `Profile.tagline`, takes every choice and shows wherever it stands. Everybody gives their own second texts in **Edit Profile**.
- **The name of a scope** takes every choice, and is offered while scopes are on.

The setting has them under `auth.user` (or the project's own user model), `dlux.profile` and `dlux.scope`.

## Search

The search box of a list and the [search at the top](search.md#the-search-at-the-top-of-the-page) find a record by its texts in every language
of the site, with the [spellings](developer-guide.md#tables-and-filter-pages) and the words of [Searching A List](search.md): "lamp كهربائي" finds
a record with one word in each language. A project's filter needs nothing for it, also one that names only the original.

- The row shows the page's language, so the word that was found may not stand in it.
- A text whose original has changed is not found, nor one of a field that is off or hidden from the person. After an
  `update()` that holds from the nightly cleaning on. For records that were changed while their field was off, the worker sees to it soon after
  the field is on again.
- Who may not view the records of a list that is open to them anyway finds a second text only in the fields that the list itself
  searches. A project's own text search goes by the same.
- Every match counts, however many there are.
- **Linked records count too**: an office typed in Arabic finds its people as the English one does, in the lists whose own filter
  searches the name of the office (`office__name`), and at the top. A list follows as many links as the filter does. Who
  finds a record that way goes by [one set of rules](search.md#links-that-the-search-at-the-top-follows) for both.
- With `dlux_search_words = False` the project's own search stays untouched and finds the original only. In code
  `search_by_words()` finds the texts too, those of linked records included. `arabic_search_q(term, fields, model=…)` and
  `dlux.second_labels.search_q(model, term)` find those of the records themselves.
- With 10,000 texts or more, PostgreSQL gets an [index](text-search-index.md) over them. Nobody has to do anything for it.

## In forms

Every `ModelForm` takes the texts, however it is drawn: `{{ form }}`, one field, crispy, a window, a
formset. No layout, template or class changes.

- The input of such a field carries `data-dlux-second-labels`, JSON for the script of [the pill](#the-pill): the `mode`,
  the `model` and the `field`, the `main` language ('' as typed), the `languages` of the site (`name`, their own; `said`, what the page calls them; `dir`), and the `texts` that are there:
  `{"ar": {"stored": true, "text": "…", "by_person": true, "fits": true}}`. `fits` is false where the input is drawn with another
  original than the text's, also in a form that comes back with an error; `of` beside it is then the original that the form
  started with, if the text belongs to that one. `longest` is the most characters of a text. `was` is the original of the record in a form that
  came back, where that is in the main language and the input is not. The rows of a formset are read with one query.
- A text comes back as `<name of the input>--second-<language>`, such as `form-0-name--second-ar`, and is
  sent only where somebody changed it. An empty one takes the text out. The record's `save()` stores it, also after `form.save(commit=False)`.
- `<name of the input>--second-<language>-of` beside it holds the original that the text was given for, where the field
  was changed after it and nobody confirmed the text. It is stored for that original then: kept, and not shown.
- It is refused, as an error of the field, above 1,000 characters and in the language of the original itself. The validators, `clean_<name>()`, the
  `max_length` and the uniqueness of a project's field look at the original only.
- Where the original comes as the text of another language, only the places were changed: the texts in a third language stay right. Not one in a
  language that the new original may be in itself: with "Torch" over مصباح the English and the French text of مصباح are both out of date.
- In a field of DjangoLux (the names and the signature of people, the name of a scope) it may be as long as the original, and is
  cleaned to one plain line, without control characters and marks that turn the direction of text. `write()` and `hand_over()` clean it too.
  Beside an original without a letter it is ignored.
- A form that comes back with an error carries what was sent in place of what is stored, marked `"touched": true`,
  with `"of"` where it was given for an earlier original.
- A second text counts as a change of its field: the field is in `form.changed_data`, and a formset stores the row.

A form that edits a field of another record beside its own names it, `dlux_second_records = {'motto': 'details'}`: the input `motto` belongs to
the record `form.instance.details`. Its text waits there for the `save()` of that record. A view that saves another copy of the record hands them
over with `pass_on(record, other)`.

### The language of the original

With a [main language](#the-main-language) it is that one unless the letters say another, and a text in it is refused only beside an
original that is in it. For a field "as typed" the record does not say what language its original is in. DjangoLux takes a text in every language
of the site and refuses only the one that the original surely is in:

- English, where every letter is a Latin one and no other language of the site but English is written without
  Arabic letters.
- Arabic, where every letter is an Arabic one and no other language of the site uses them.

So a name in both scripts ("طابعة HP LaserJet Pro") takes an English and an Arabic text, and with French among
the languages a Latin name takes one in English and one in French. A language that has a text already is never
refused. `surely_in(text, languages)` in `dlux.second_labels` has the rule, and the script of the pill goes by the same
one while somebody types, so it offers nothing that the server refuses.

### Inputs that take none

**No text is taken**, and the input has no mark, where the field is off or hidden from the person, nobody is
signed in, the site has one language, the input is disabled, read-only, hidden or no plain text input, `Meta` leaves the field out, or the
form has an input of its own for the language (`name_ar`, `name__ar`). A form says no with
`dlux_second_labels = False`, one input with `attrs={"data-dlux-second-labels": "off"}`.

**Not reached:** inputs written by hand in a template, a plain `Form`, and a view that stores
`Model.objects.create(**form.cleaned_data)` in place of `form.save()`.

## The pill

Below the input stands a line that is always kept free, so nothing on the page moves when something appears in it. The input
itself looks as it does without it. In the line a small letter ("ع", "EN") stands only before a text of its own language.

| State | What shows |
|---|---|
| Nothing there | **+ English**, which opens the field for the text. Nothing while the input is empty. |
| By hand | The empty field for the text, with a faint edge. |
| Suggested | The text with a check to accept, a pencil to edit and an x to dismiss. |
| Being edited | An input with a check and an x. **Enter** accepts and does not send the form, **Escape** brings back what was there. |
| Accepted, or stored | The text in small letters, with the pencil when the mouse or the keyboard is there, always on a touch screen. A text of DjangoLux itself says *added automatically*. |
| Accepted, in another language than its field's | The text without a letter, and *This is not English*. It is stored all the same: a name may be right. |
| The original has changed | The text with an amber edge: a check for "still right", the pencil, and an x that removes it. |

With another language than the [main one](#the-main-language) on top:

| State | What shows |
|---|---|
| Nothing known | An empty field with an amber edge, *Arabic text is missing*, and **Same in Arabic** (`=`) for a name that is the same in both. |
| Suggested | As above. The check accepts the text and puts it on top. |
| Known | The text with ⇅, *Put on top*, and the pencil. |
| Typed over | The text that stood on top, with an amber edge and *was here before*: ⇅ puts it back, and what was typed goes below. |

- **Put on top** changes the places: the main text goes into the input and what stood there below. The input sends `input` and `change`, so
  autofill and the project's scripts notice. ⇅ in the pill takes it back until somebody types on.
- A main text that was typed below goes up with **Enter**, with the check, when the focus leaves the field and its pill, or when the form is sent. Not when
  somebody goes back into the input to type on: what stands on top in the end goes below.
- A text that is in the wrong language itself does not go up and is not sent: *This is not Arabic*. In the narrow cell of a table that stands
  in place of the text once the field is left, and a press on it goes on in the text.
- Where English or French may be on top, the page's language counts if it is one of them. Else the pill asks. Without an answer both are sent as they stand.
- Without JavaScript the original is saved as it was typed.

- **Nothing waits and nothing takes the focus.** A suggestion is asked for when typing has stopped for 0.6 seconds. An
  answer that is late, wrong or missing shows nothing, and saving waits for none.
- **Nothing flickers while somebody types.** With a main language the pill waits for the third letter, and what has an amber edge for the end
  of the typing, or for the answer to its question. Arrow Down and leaving the field do not wait.
- **The Back button** of the browser brings the texts back with what was typed on top (`history.state.dluxSecondLabels`).
- **By hand** never asks. **Automatic** shows nothing at a new record; with another language on top the pill comes there too, with the
  answer of a word list or empty.
- **Without an answer it is no answer.** A suggestion that nobody accepted is not stored. What somebody typed is,
  also without the check.
- A dismissed text is not offered again for that field. An old record gets no suggestion until its text is changed; one that
  has a text added automatically gets one then too.
- **Tab** passes the pill. **Arrow Down** in the field goes into it, the arrows move inside, **Arrow Up** or **Escape** leads
  back. A screen reader hears a suggestion once.
- With three languages or more, or a name in two scripts, **+1** leads to the text in the next language.
- On a touch screen the pill is 28 pixels high and each of its buttons has 44 by 44 pixels for a finger.
- An original without a letter has no pill.

It needs nothing from a project. The line goes directly below the input, or below the `.input-group`, `.form-floating` or
flex row around it. A script that writes into such a field sends an `input` event, so that the pill notices:
`field.dispatchEvent(new Event('input', { bubbles: true }))`. A script that builds its own request has to take the hidden
inputs along; `new FormData(form)` does.

## Suggestions

For a field on **Suggest**. The first of these that knows an answer gives it:

1. **The same field of other records**: what people wrote most often for the same original, else the original beside which most of them
   wrote the same text. Only from records that the person may see. It needs the *view* permission for them. The newest 5,000 are looked at.
2. **[The site's own words](#the-sites-own-words)**, then **the word lists** of the field.
3. **The texts of the pages**, DjangoLux's and the project's, with the answer they use most.

- Nothing leaves the server. The typed text is in no log, no address and no error report.
- The person needs the *add* or *change* permission for the records, or the one to manage sections. A field hidden from
  them gets no answer. For a proxy model the rules of its table count.
- With a [main language](#the-main-language) a text in it is suggested only where it does not stand on top.
- Texts of up to 200 characters, 60 questions a minute for each person.
- Each person can switch suggestions off in [Preferences](options-page.md), *Suggest texts in the other language*. The
  switch is there while a field of the site suggests. The second text itself stays.

`POST /sys/api/second-label/` with `model`, `field`, `language` and `text` answers `{"text": "…"}`, empty where there is
nothing to say or the person may not ask.

## Automatic

For a field on **Automatic** DjangoLux adds the text itself, in the save of the record. A new record shows nothing about it; at a
saved one the text stands below the field and says *added automatically*. An edit makes it the person's own.

- **Only what is certain is added**: the whole text is among [the site's own words](#the-sites-own-words) or in the
  [word lists](#word-lists) of the field, and there is one answer for it. With English and French on a site a word may be in
  either; then only what both say counts. Everything else stays without a second text.
- With a [main language](#the-main-language) the lists are asked from it, or from the language that was typed where that is another one: the text in the
  main language is added then, and nobody has to press anything for the pages of DjangoLux. The column stays as it was typed.
- What people wrote for other records and the texts of the pages are not used here. They only suggest, because a person looks at a suggestion first.
- When the original changes, the text is replaced, or removed where nothing is known. When a list changes, a record gets the new
  answer with its next save. A word that is taken out of a list leaves the texts that it gave.
- **A text of a person is never touched**, one that was emptied included.
- It works in every `save()` and `create()`, in imports and scripts too, without a form and with nobody signed in. Fixtures,
  `bulk_create()`, `bulk_update()` and `update()` add nothing.
- Turned to another choice, the texts stay and show.

A superuser reaches the records that are there from the step **Tables and data**, with **Records** at the field:

- **Fill records that are there** says first how many would get a text, how many have one and how many are unknown, with
  examples and the twenty most frequent unknown texts, and how many originals are not in the main language and stay without a text in it. Then it fills them in, with the [task worker](task-runner.md) where one runs. It goes
  through every record, the trash too, and only adds or renews automatic texts. The preview looks at the first 100,000 records.
  Nobody has to stop working meanwhile: a record that is saved at that moment gets the text for its new original.
- **Take automatic texts away** deletes those of the field, after a question with their number. With the field still on Automatic the next save adds them again.

The examples and unknown texts come only from records that the person may see; the numbers count all. A field hidden from
the person is refused. Fill and Take away are each one entry in the activity log. `POST /sys/api/settings/tables/automatic-labels/` with `model`, `field` and `do` (`preview`, `fill` or
`take`) is their address.

## The site's own words

Up to 1,000 words that an administrator keeps in the step **Tables and data**, below the list of fields, where a field is on Suggest or
Automatic. They are asked before every word list, whichever lists the field has chosen. A text that they answer in two ways has no answer.

`tables_config.label_words` holds them as one text: a line with the languages, then a line for each word, parted by tabs as
a spreadsheet copies them. So they go with the export, the import and the undo of settings.

```json
{"label_words": "en\tar\nHead Office\tالمقر الرئيسي\nBranch\tالفرع"}
```

## Word lists

The general list holds about 300 everyday labels in English and Arabic (`dlux/translations/labels.py`). An answer counts
only where the whole text is in the list, whatever its case, spaces, vowel marks and the spellings أ/ا, ة/ه and ى/ي, and where the
list has one answer for it.

A project adds its own words in the `translations.py` of an app, beside `DLUX_STRINGS`:

```python
DLUX_LABELS = [
    ('Head Office', 'المقر الرئيسي'),
    {'en': 'Branch', 'ar': 'الفرع', 'fr': 'Agence'},
]

DLUX_LABEL_LISTS = {
    'towns': {
        'name': {'en': 'Towns', 'ar': 'المدن'},
        'labels': [('Tripoli', 'طرابلس'), ('Benghazi', 'بنغازي')],
    },
}
```

- A pair is English and Arabic. A dictionary holds any languages.
- `DLUX_LABELS` belongs to the general list and comes before DjangoLux's own words.
- `DLUX_LABEL_LISTS` adds lists by subject. A field asks one only where somebody chose it: with more than one list the bar
  of the step **Tables and data** has **Word lists** for the ticked fields, and code can name them,
  `dlux_second_labels = {'town': {'mode': 'suggest', 'lists': ['towns']}}`. The lists are asked in that order.
- A list that cannot be read, or has another shape than these, is left out with a warning in the server's log. The others answer.

## In the activity log

The entry keeps a changed text under the key of its field, so whatever hides the field hides it too:

```json
{"name": {"old": "Lamp", "new": "Lamp", "only_second": true, "second": {"ar": {"old": "", "new": "مصباح"}}}}
```

`old` and `new` are the original. `only_second` is there where the original stayed and only its text changed:
the values do not tell, because a mask makes them look the same. Texts of DjangoLux itself are not
logged one by one. A model with `dlux_log_values = False` shows the mask here too. A notice about the
record tells of its fields only, and none is sent for a second text alone.

## When a record changes or goes

| What happens | The text |
|---|---|
| The original changes, also by `queryset.update()` | Stays, and does not show until somebody writes it anew or the original comes back. |
| It changes places with the original | The other languages stay right. |
| Soft delete, trash, restore | Stays with the record. |
| Delete, by record, queryset or cascade | Goes with it after the commit. A rollback keeps it. |
| Delete by SQL, a changed key | The nightly task `dlux-clean-second-labels` removes it. |
| A copy (`pk = None`) | Starts without texts. |
| The text cannot be stored | The record is saved all the same. The person who gave the text is told, and the log has the error. A fault of Automatic loses no text of a person. |

A text of DjangoLux itself never replaces one of a person, an emptied one included.

[Backups](backups.md) hold the texts with their records, and leave out those of an excluded model.
The table is replaced as a whole by a restore, so texts of records that the backup does not hold are
gone after it. The cleaning runs once more then.

### When a field is renamed

Django renames the content type with a model, so its texts follow. Those of a renamed **field** stay
under the earlier name and show nowhere. Nothing removes them, and the
[doctor](doctor.md) lists them (`db.second_labels`).

## In code

Everything goes through `dlux.second_labels`; nothing else touches the table. A caller hands in
records that the person may see. The fields hidden from them are asked for there.

| Function | What it does |
|---|---|
| `read(user, records, names=None, language=None)` | `{(place, field): text}` for one page of records of one model, with one query for each table that holds one of the fields, and for each 500 records. |
| `stored(user, records, names=None, language=None)` | `{(place, field, language): {'text', 'by_person', 'fits', 'original_language', 'original_digest'}}`: every language, and what does not fit its original any more. |
| `say(user, record, field)` | The field in the page's language, else as it is. |
| `text_of(user, record)` | The same for `str(record)`. |
| `person_name(person, user=None)` | The [full name](#people-and-scopes) of a user in the page's language. |
| `read_ahead(user, records)` | Reads the texts of `records`, of any models, together. `say()` and `text_of()` then ask no more in this request. |
| `missing(user, record, field)` | The [main language](#the-main-language) of the field where its text is missing, else ''. |
| `in_main(user, record, field)` | The field in its main language, else as it is. |
| `search_q(model, term)` | A `Q` for the records with a text for `term` in any language, None without one. |
| `fields_on(model)` | `{field: setting}` for the fields that have second texts now, with what they take from the whole site. `main` is '' where a field works as typed. |
| `hand_over(record, field, language, text, original=None)` | Gives a record a person's text, which its next `save()` stores. |
| `site_words()` | The site's own words, as `label_words` holds them. |
| `write(record, field, language, text, by_person=True, original=None)` | Stores a text for the original that the record has now, or for the `original` it was written for. An empty one of a person takes the text out. |

`bulk_create()`, `bulk_update()` and `update()` send no signal, so they store no text that was handed over and add none by themselves.
