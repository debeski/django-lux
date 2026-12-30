# List Downloads

A list that DjangoLux draws can give its records as an Excel file and the files of its
records as a ZIP. Nothing is offered until an administrator switches it on for a kind of
record, or the project's table says what it starts with. A project writes no view, address,
button or Excel code for it.

- For an administrator: [Switching it on](#switching-it-on), [The button](#the-button).
- For a developer: [Starting values](#starting-values-in-the-table),
  [Dropping a project's own download code](#dropping-a-projects-own-download-code),
  [How it works](#how-it-works).

## Switching it on

System Settings, step **Tables and data**: press the name of a table. The part **Downloads** of
what opens has a switch for each choice below, the file fields that a download holds, the columns
of the Excel file and the names of the files. [Each control is explained there](settings/tables.md#downloads).

Fields are chosen as tiles. Pressing one gives it the next number, pressing it again takes it out
and moves the later ones up. So the numbers are the order of the Excel columns, and of what stands
in a file's name. The file fields of a download have a tick in place of the number, because their
order means nothing. Nothing counts before the step is saved.

It works in the first setup too. A site without records shows the fields of the name in brackets in
place of a real example.

## The button

One **Download** button stands in the [ribbon](ribbon.md#buttons-that-a-table-brings), beside the buttons of the
project; on a phone its files are entries behind the ribbon's three dots. Without a ribbon it stands in the footer of the table. It opens a menu with what is
on; where that is one thing, the button does it at once.

| Choice | Name in the setting | What it gives |
|---|---|---|
| Excel of this page | `excel_page` | The records on screen, in their order. |
| Excel of the filtered results | `excel_filtered` | All records that the search, the filters and the tab left, over all pages. |
| Files of this page | `files_page` | The files of the records on screen, of all file fields or of [those chosen](#which-files). |

- **Filtered results** are in the menu only while the list is narrowed: a filter of its
  FilterSet leaves records out, or a tab of the ribbon other than the one it opens with does.
  A choice such as "All" does not count. Tabs and searches that a project reads from the
  address by hand, without a FilterSet or a `lookup` on the ribbon tab, are not recognized.
- **A [search with several words](search.md#records-that-miss-one-word)** may show records that
  miss one word. Excel of the filtered results holds those with every word only, and only they
  count in the menu; without one the entry is not there. The downloads of this page hold what the
  page shows, and the Excel file says in a last column, **Missing word**, which one a record misses.
- **1,000 records** are the most one file holds. Above that the entry is grey and says how
  many there are. The server applies the same rules, so no address gives more.
- A file is there only for whoever is signed in and has the `view` permission of the model.
  Files of this page needs a chosen file field that the person may see.
- A list in a window has no button, because it has no address of its own.
- Two tables on a page have a button each, with the name of what they list.

Each download is in the activity log, with its name and the number of records or files.

## How it works

The download is the list's own address with `dlux_download` added.
`DluxMiddleware` takes that word off the address and lets the view answer as it does for the
page, so every check of the view has run, whatever kind of view it is. The file then goes out
in place of the page. A view that answers with a redirect, an error or a file of its own
keeps that answer. Where a download cannot be given, the list opens with the reason.

A project's own download buttons and addresses (`?downloadexcel=1`) are not touched and work
beside it.

The page is drawn as always, and only a table that stands in it gives a file. A list that the
template shows to some people only, or on another tab, gives nothing to the others, whatever
address they write. A column that `before_render()` hides is not in the file. Cookies that the
view sets are set with the download too.

## Starting values in the table

```python
class ContractTable(DluxTable):
    class Meta(DluxTable.Meta):
        model = Contract
        dlux_downloads = ("excel_page", "excel_filtered", "files_page")
        dlux_download_columns = ("number", "date", "department", "keywords")   # optional
        dlux_download_files = ("pdf_file", "attachment")   # optional
```

They hold until an administrator saves something else for the model, "nothing" included.
A project that has buttons of its own can name them here, take its code out and keep its
buttons after the update. `dlux_download_files` names file fields of the model; without it the
download holds all of them. Where the tables of a model differ in one of the three, the settings say so
at that one; a choice there counts for all of them.

## Dropping a project's own download code

One list at a time, so that both buttons can be compared before the old one goes.

1. **Name what the list offers today** in the `Meta` of its table, with the columns in the order
   that people know, so that the buttons are there right after the update:

   ```python
   dlux_downloads = ("excel_page", "files_page")
   dlux_download_columns = ("number", "date", "category", "department__name")
   dlux_download_files = ("pdf_file",)   # where the old ZIP left a file field out
   ```

2. **Compare.** Open the list with a filter, take the file from the project's button and from
   **Download**, and look at the records, the columns and the values. A cell that the project
   words itself keeps its wording when the table has `render_<column>()` or `value_<column>()`.
3. **Check who may do it.** The Download button asks for the `view` permission of the model. A
   list that asks for another permission before a download keeps its own button. Files follow
   the rules of the [document file](document-files.md), so a check for each file belongs there,
   as `can_access`.
4. **Choose the names** in the step Tables and data, where the old ones were built by hand.
5. **Take out** the button, the branch of the view that answers it (`?downloadexcel=1`,
   `?downloadzip=1`), the code that cuts the page, the Excel writer, the ZIP code, and the tests
   of all that. The rest of the view stays.

What stays with the project:

- a filter that the view reads from the address by hand. **Filtered results** come only with a
  FilterSet or a ribbon tab; the page can be downloaded in any case;
- a file of more than 1,000 records, or of the whole list;
- a file that only a view of the project may give out;
- a download from anywhere else than a list: [`fetch_file()` and `fetch_excel()`](#in-code).
  Their files take the same names.

## The setting

`tables_config` holds it by model, in the export and import of settings too:

```json
{
  "downloads": {
    "documents.contract": {"offer": ["excel_page", "files_page"], "columns": ["number", "date"], "files": ["pdf_file"]}
  },
  "file_names": {
    "documents.contract": {"prefix": "model", "text": "", "fields": ["number", "date"]}
  }
}
```

- `offer` empty means nothing at all, also where the table declares downloads. Without
  `offer` the table decides.
- `columns` go into the Excel file in this order. Empty means the columns on screen, also where
  the table declares some. Without `columns` the table decides, else it is the columns on screen.
- `files` are the file fields whose files are given, in no order. Without `files` the table
  decides, else it is all of them. Empty means none, and so does anything that is no name or list.
- `file_names` is [the rule for names](#file-names).

`SystemSettings.tables_kept` holds a copy of the two. It brings them back on a site that was put
back to an earlier release for a while, which drops the keys it does not know from
`tables_config`.

`table_column_catalog()` gives a settings page what may be chosen for each table
(`downloads`), and `GET /sys/api/settings/tables/file-name/?model=…&rule=…` what the files of
a real record would be called by a rule that is not saved yet (superusers only). It takes the
newest record with a file that the person may read, by the scope, the project's row filters and
the `view` check of its document file. Files in fields that are hidden from them do not count,
and where that check refuses the fifty newest, no name comes back.

## The Excel file

- The headings are those of the table in the reader's language, with the administrator's own
  texts, and the first row stays in view. In a language that is written from the right the
  sheet is too.
- Dates and numbers are dates and numbers, a choice is its label, a linked record its name,
  yes and no are words. A number of more than fifteen digits is text, because Excel would
  round it. Text never becomes a formula.
- A cell that the project draws itself, with `render_<column>()`, `value_<column>()` or a
  column class of its own, holds the text of what is drawn, without markup.
- A column without a heading, a checkbox column and one with `exclude_from_export=True` are
  left out.
- A chosen column may be a field that the table does not show, also one of a linked record
  (`department__name`). These stay out:
  - what the project hid or excluded for this reader, also when the field goes by another
    column's name (`Column(accessor="weight")`) or is reached through a hidden linked record;
  - a field that another table class of the model shows and this one does not, unless this
    table names it in `dlux_download_columns`: a project may have one table for its staff and
    one for everybody. The settings say which chosen fields this concerns;
  - another field of a linked record whose column the project draws itself, unless the table
    names it;
  - a field with a secret in its name, and one that
    [`dlux_field_permissions`](developer-guide.md#fields-that-need-a-permission) hides from the
    reader.
- Where a column shows the chosen field under another name, the file has that column, as the
  project draws it.

Linked records are read together, not one query a row.

## The files

- Every file field of each record, or [those chosen](#which-files), except the kept
  [original of a picture](ui-integration.md#keeping-the-original).
- A [document file](document-files.md) follows its own rules for each record: scope,
  `queryset`, `can_access` for `download`, and `public`. Another file of such a record
  follows the `view` check of the document.
- Any other file has to be one that `/media/` gives to this person. One that it refuses
  (`DLUX_APP_ONLY_MEDIA`, a file that belongs to a closed document or lies in a folder of
  document files, a backup), and one in a storage of its own, is left out: only a view of the
  project knows who may have it.
- A file field whose column the project hides or excludes for this reader is not given and not
  counted, unless another column shows it. One that simply has no column is given, and so is one that an
  administrator or the person put away, or that has `exclude_from_export=True`. A field that the table
  excludes for everybody is given where `dlux_download_files` names it.
- One file is sent as itself, more than one as a ZIP. The ZIP is sent while it is made and
  takes no memory for the files.
- What is missing on the disk or not open to the person is counted, and named in the text
  file **Files left out** inside the ZIP.
- One download takes at most 1 GB. Above that the list says so.

### Which files

Where a record has two or more file fields, the settings say which of them the download holds.

- Until somebody chooses, it holds all, also a file field that a later version of the project adds.
  A saved choice that leaves a field out stays as it is: a new field is not in the download until it
  is pressed. With all of them pressed nothing is stored, so new fields are in it again; only where
  the project names its file fields is that stored too.
- A chosen field that the project no longer has is skipped. Where none is left there are no files to
  give, never all of them.
- The choice only narrows. Who may see a field, and who may open a file, is decided as above.
- A file that the choice leaves out is not counted as missing.
- It concerns the Download button alone. A file is opened and downloaded from its record as before,
  and `fetch_file()` gives what the project's code asks for.

The app sends a ZIP itself, so a slow connection holds one of its threads meanwhile; a single
file goes [through the proxy](deployment-configuration.md#downloads-sent-by-the-proxy).

## File names

One rule for each model names a file wherever DjangoLux gives it to somebody or shows it:

| Place | What goes by the rule |
|---|---|
| Download button, the project's calls of `fetch_file()` | the file, alone or in a ZIP |
| [Document file](document-files.md) | its viewer, `source/` and `download/`, and the [earlier files](document-files.md#4-file-history) in its history, which say that they are earlier ones |
| Record window | **Download** saves the file under this name. A PDF or a picture has a button beside it that opens it. Where the project's storage gives an address outside `MEDIA_URL`, the button opens that address, and the project's view names the file |
| A form | the file card, and a plain file field that already holds a file |
| A list with a column for a file field | the cell, on screen and in the Excel file. A column class or a `render_<column>()` of the project keeps its own text |
| [Export Entries](operations.md#general-reports) | the cell of a file field |

Three places keep the stored name, because it is what finds the file on the server: the activity log, the hidden
columns of `fetch_excel()` without `columns`, and `entries.xlsx` inside the reports' archive ZIP.

The file on the server keeps its stored name, and its address stays the same. So a file that somebody
opens at its `/media/` address and saves from there has the stored name. A project's own view that sends
a file is described under [Serving stored files](document-files.md#serving-stored-files).

- `prefix`: `none`, `model` ("Contract"), `type` (the label of the file field, "Attachment"),
  `both`, or `custom` with a `text`.
- `fields`: up to six fields of the record, in this order. Dates are written `2026-12-20`, a
  linked record by its name.

`{"prefix": "model", "fields": ["number", "date"]}` gives `Contract_112_2026-12-20.pdf`.

Without a rule the name is the standard one: the prefix `both`, then the number and the date of the
record, `Contract_Attachment_112_2026-12-20.pdf`. The settings show the prefix and these two fields as
chosen, and the first change there makes a rule of them.

- **The number** is the first of `number`, `code`, `serial`, `reference` and `ref` that the model has as a
  field or a property, else the key. Where it is empty or kept from the reader, the next of them that says
  something stands in its place, else the record's key, so that two records can be told apart. That
  holds in a chosen rule too.
- **The date** is the field `date`, else the first date field, else the time the record was made.
  Without a value it is left out: `Contract_Attachment_112.pdf`.

These hold for every name:

- The second file of a record adds its type: `Contract_112_Attachment.pdf`. Two records that
  would share a name in one ZIP get the type too, then a number.
- A name works on every system: no path, no control characters, at most 200 bytes. What is too long
  is shortened in the prefix first, and the fields stay whole as long as they fit. Arabic
  stays as it is. The ending is that of the file.
- A field that the reader may not see is left out of the name, and out of the name in the
  activity log for everybody. So two people may get one file under two names.
- A document file that the project names itself (`register_document_file(file_name=…)`) keeps its stored
  name on the pages of its record until an administrator chooses a rule for the model. A reader from whom
  [a field that needs a permission](developer-guide.md#fields-that-need-a-permission) is hidden, in this model or
  in any other, gets the standard name, because the project's own may hold it, also from a linked record.
  So does a file whose stored name is only random letters. Lists, their ZIP, Export Entries and `fetch_file()`
  always go by the rule.
- A file from a list says nothing in its name that the list keeps from the reader, by the rules
  for [chosen columns](#the-excel-file). Where the project draws the cell itself, the value is in
  the name only when it can be read in the cell.

```python
from dlux.utils.file_names import FileNames, file_name, shown_name

file_name(contract, "pdf_file", request.user)   # one file
shown_name(contract.pdf_file, request.user)     # as the pages of the record show it
names = FileNames(request.user)               # several, no two alike
names.give(contract, "attachment")
```

## In code

`fetch_excel()` and `fetch_file()` are for a view of the project that decides itself what to
send ([Downloads](table-sorting.md#downloads)). `fetch_excel()` takes the columns and their
headings, and then writes values as above:

```python
fetch_excel(request, table, columns=("number", "date", "category__name"), headers={"number": "No."})
```
