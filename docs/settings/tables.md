# Tables and data

How lists look, which columns they show, what they give as a file, what the files are called and
which fields have a text in the site's other languages.
Step 11 of [System Settings](../system-configuration.md).

![The Tables and data step of System Settings](../images/settings-tables.webp)

| Setting | Default | What it does |
|---|---|---|
| **Table accent edges** `table_accent_edges` | off | A line in the theme's colour around tables. |
| **Sticky table headers** `sticky_table_headers` | on | The header stays in view while a long table scrolls, on phones too, under the [ribbon's tools](../ribbon.md#while-the-page-scrolls). In a window, or in a box of a project that scrolls or cuts, it stays at the top of that box. |
| **Resizable table columns** `resizable_table_columns` | on | People drag the edge of a header to change a column's width. |
| **Zebra striping** `zebra_striping` | on | Every second row is slightly shaded. |
| **Show audit fields** `show_audit_fields` | off | Adds who created and changed a record, and when, to tables and detail views. Only people with the *view audit fields* permission see them. |
| **Show soft-deleted entries** `show_soft_deleted` | off | Lists deleted records that can still be brought back. Superusers only. |
| **Default Table Density** `default_table_density` | Balanced | *Dense*, *Balanced* or *Roomy* rows. Each person can change it in Preferences. |
| **Table row actions** `row_actions_style` | Context menu | How a row's menu opens. *Context menu*: right-click, or a long press on a phone. *Actions column*: a button with three dots at the end of the row. *Both*. |

## The column builder

One card for each kind of record, stored in `tables_config`, for lists of class views and function views alike. **Show system items** adds DjangoLux's own tables. Drag the headers into order, or use the arrows. Select a header to change it:

- **Header text** in each language, and an **icon**.
- **Shown**: off removes the column, and so does **Remove column**. At least one column stays. A removed header stays in the strip, pale, to be selected and brought back.
- **Default sorting**: a direction, such as *Newest first*, sorts the table by this column before all others; *Not used* takes it out. A column that is in the sorting already keeps its place. Greyed out for a column that cannot be sorted.
- **Restore** brings back the column's own text, icon and visibility. Its place in the strip and the sorting stay.

Select a table's title for the whole table:

- **Allow personal column layouts** (on by default) lets people arrange the columns for themselves within your limits.
- **Default sorting** and **Downloads**: see below.
- **Text in the other languages** names the fields that have one. **Change** leads to them in [the list below the tables](#text-in-the-other-languages).
- **Use table defaults** forgets every change, the arrangement, the sorting, the downloads and the file names included. The choices for texts in the other languages stay.

## Default sorting

What the rows are sorted by until somebody presses a header. It opens with the table's title, or with the small icon beside it, which is filled when a sorting is chosen.

- **Set by the project** means that nothing is chosen here. When the table's code names an order, it is written beside it.
- **One press for a date**: when the table shows a date, a button such as **+ Date, newest first** puts it first.
- **Add a field…** offers the columns and the other fields of the record, also ones that no column shows. Each comes after the ones before it: the second field decides only where the first is equal. At most five.
- Drag a field by its handle, with the mouse or a finger, or use the arrow keys, Home and End on the handle. Choose the direction beside its name and take it out with ✕.
- **Use the project's sorting** forgets the list and nothing else.

A note stands under a field where there is something to know:

| Note | Meaning |
|---|---|
| Not everyone may see this field | For whoever may not see it the field is skipped, so its order tells them nothing. |
| No effect | A field above it is different in every record, so this one is never asked. |
| Sorted as text, not as a number | The number is kept as text: 100 comes before 99. |
| Not available | The field is gone from the project, or its column is hidden and it may only be used while that shows. It is skipped and stays in the list until you take it out. |

Where the project fixes the sorting of a table, the popover says so and offers nothing. The settings log and the review of an [imported file](../system-configuration.md) name a changed sorting in words, one line for each table. Where two tables have one name, the app stands behind it. [Table Sorting](../table-sorting.md) has the rules behind it.

## Downloads

What the **Download** button of the table's lists gives, for all lists of this kind of record. It opens with the table's title, below the sorting. Nothing is offered until one of the three is switched on. [List Downloads](../list-downloads.md) has the rules behind it.

![The popover of a table's name, with its downloads and the tiles for the file names](../images/table-downloads.webp)

| Setting | Default | What it does |
|---|---|---|
| **Excel of this page** `excel_page` | off | The records on screen as an Excel file. |
| **Excel of the filtered results** `excel_filtered` | off | All records that a search, a filter or a tab left, at most 1,000. In a search with several words those with every word. The button offers it only while one of them leaves records out. |
| **Files of this page** `files_page` | off | The files of the records on screen, several as one ZIP. Only for records with a file field. |
| **Files in the download** `files` | all file fields | Which file fields the download holds. There while **Files of this page** is on and the records have two or more file fields. |
| **Excel columns** `columns` | the columns on screen | Which columns the Excel file has, and in what order. There while one of the Excel files is on. |
| **File names** `file_names` | the standard name | What the files are called, in every download, on the pages of the record and in lists. [All places](../list-downloads.md#file-names). The files on the server keep their names. Only for records with a file field. |

**Files in the download** has a tile with a tick for each file field, without a number, because their order means nothing. All are pressed at first. Press one to leave its files out. The last one stays: to give no files, switch **Files of this page** off. The choice is for the Download button alone; a file is opened and downloaded from its record as before. A list whose column of files the project hides from a reader leaves those files out for them. While all are pressed, a file field that the project adds later is in the download too; [otherwise it stays out until you press it](../list-downloads.md#which-files).

**Excel columns** and **File names** show in one line what holds. Press the line to change it; one is open at a time.

- **Tiles** there get a number in the order you press them. Press a tile again to take it out, and the later ones move up. With the keyboard: Tab to a tile, then Space or Enter. A screen reader says the number with the name.
- **Other fields** shows those that the table has no column for.
- **Use the columns on screen** takes all tiles out.

In **File names** stand also:

| Setting | Default | What it does |
|---|---|---|
| **Include a prefix** `prefix` | on, both | What the name begins with: the *type of record* ("Contract"), the *kind of file* (the label of the file field, "Attachment"), *both*, or a *custom text*. |
| **Text of the prefix** `text` | empty | The custom text, up to 60 characters. |
| **Fields** `fields` | number and date | Up to six fields, in the order pressed. |
| **Example** | | The names that the files of the newest record would get. Without a record that has a file, the fields stand in brackets. |

**Use the standard name** goes back to the name that DjangoLux makes without a choice: type of record, kind of file, number and date. That is what is pressed at the beginning. A record without a number has its key there, and one without a date has none.

A note says so where a chosen field is gone from the project, or where not everyone may see it: for them it is left out of the file and of the name. It also says where the project has several tables for the records and not every one shows the field: the lists that do not show it leave it out too.

Where the project's table offers downloads by itself, the switches show them with the note *Set by the project*, until you choose something else. Switching everything off counts too. **Use the project's downloads** goes back. Where the project's tables for these records differ, a note stands at the switches, the file fields or the columns that differ, and nothing is pressed there: each list gives its own until you choose, and then all give the same.

The settings log and the review of an imported file name a change in words.

## Text in the other languages

One list below the tables holds every short field that can have a second text in each other language of the site, also those of records without a table. It is there on
a site with two languages or more. [Second Labels](../second-labels.md) has the rules behind it.

**For the whole site** stands above the list. Fields that say *As the site* follow it at once:

| Setting | Default | What it does |
|---|---|---|
| **Main language** `second_label_site.main` | the default language | The language that stands [on top in every form](../second-labels.md#the-main-language). *As typed*: whatever somebody types. Before it changes, the step says how many records would be marked as without a text in it; **Save Changes** waits for the answer. The line below says what the choice means. |
| **How** `second_label_site.mode` | Suggest | **By hand**: only an empty field for the second text. **Suggest** offers a text [while somebody types](../second-labels.md#the-pill), and a person accepts it. **Automatic** [adds a known text](../second-labels.md#automatic) when a record is saved, without asking. |

**Tick, then choose.** A tick changes nothing by itself. While something is ticked, a bar at the lower edge changes all of it together, and the ticks stay for the next change. On a phone the menus stand behind **Change**:

| In the bar | What it does |
|---|---|
| **Turn on**, **Turn off** | On follows the whole site. Off keeps the texts, and they show again when the field is turned on. |
| **Main language**, **How** | A choice of their own, or *As the site* again. |
| **Word lists** | Which [lists of the project](../second-labels.md#word-lists) the texts come from. There where the project has some. |
| **Same as the site** | Gives up both choices of their own. On a phone *As the site* in the two menus does it. |
| **As the project** | Back to what the project's code says. There where it says something. |

- **Tick names and titles** ticks [the fields that hold one](../second-labels.md#the-setting) by their name in the code. The box beside the name of a table ticks its fields that show.
- **Show** and the search choose which fields the list shows; ticks stay, and the bar says how many are not shown. The step opens with what is turned on, or with names and titles while nothing is.
- A line says how a field is set, such as *As the site · Suggest · Arabic*, then the numbers of texts: by people, automatic, and out of date because the original has changed since.
- **Look at the records** says [which language they are in](../second-labels.md#a-look-at-the-records), for the ticked fields or else for those that show. Where nearly all are in another one, a button takes it as the main language of the field. The step looks by itself when a field is turned on.
- **Records** opens what there is to do about the records of a field: count and show those without a text in the main language, **Fill records that are there** and **Take automatic texts away**. The last two show the numbers first, and filling waits until the settings are saved.
- A field that a parent table holds stands once, under the parent, which says where else it is. **People** come first, with the [first name, the last name and the signature](../second-labels.md#people-and-scopes); the names cannot be on Automatic. While scopes are on, the name of a scope is next.
- *Set by the project* means that the project's code chose, and nobody here did. A field that the project does not allow is not listed. One that was on and cannot be any more stays with the reason, to be turned off.
- With the keyboard: Tab and Space tick, the bar comes after the list, and Escape clears the ticks.

**The site's own words** stand at the end while a field is on Suggest or Automatic: up to 1,000 lines with one word in each language, [asked before every word list](../second-labels.md#the-sites-own-words). **Add a line** puts a new one at the top, Enter leads to the next box, and lines copied from a spreadsheet can be pasted. A frequent text that no list knows, shown by **Fill records that are there**, can be given its answer right there and joins them.

The settings log and the review of an imported file name a change in words.

The eye beside **Tables and data** shows the settings on a sample list. [Table Columns](../table-columns.md) has the details.
