# Table Sorting

Every table that DjangoLux draws has one default order, and it holds after each search,
filter and change of page. The administrator can choose it for each model; without a
choice the project's code decides, and without that the record added last comes first.

A project needs no code for any of this.

## Which order counts

The first of these that names something usable:

1. a click on a header (`?sort=`);
2. the administrator's setting, `tables_config.columns["app.model"].sorting`;
3. the table's code: the `order_by=` argument, else `Meta.order_by`;
4. the rows as the view gives them: `order_by()`, else the model's `Meta.ordering`, also
   where the view counts something with `annotate()`;
5. last added first: the highest number of the primary key. A model with another kind of
   key, such as a UUID, goes by its first `auto_now_add` field, newest first.

**A click goes before the default order, not in place of it.** Sorted by type, the records
of one type still come newest first. A second table of the same model on a page is clicked
apart when the two have a `prefix`.

**A search with three words or more has two groups**, the records with every word and those that
miss one, each in the default order. A click sorts them together
([Searching A List](search.md#records-that-miss-one-word)).

**Equal records keep their place.** The primary key is added at the end, in the direction
of the last key, so that no record shows on two pages or on none.

**Empty values come last**, in both directions and for every source. Empty means no value,
and in a text field that may be blank also the blank text. An order in code that says
where they go is respected, which is how a project keeps them on top:

```python
Record.objects.order_by(F("date").desc(nulls_first=True))
```

## The headers

- An arrow up or down marks each column in the order, and the pair of arrows a column that
  can be sorted. The column that the rows go by first has the bolder arrow and `aria-sort`.
  When they go by a field without a shown column first, no header has these two.
- **Up, down, back.** One press on a header sorts up, the next down, the third goes back to
  the default order. The column that the default order begins with goes to its other
  direction and back, and from a click on another column it goes back at once. A column with
  `initial_sort_descending=True` starts with down.
- The `title` of the link, read out as its description, says what the next press does. The
  way back is the same link without `sort` in its address, so it works by finger and by
  keyboard.
- Each press starts at page 1 and keeps the filters. A search, a filter, a tab, Clear, a page
  and another number of rows keep the sorting, also for tables with a `prefix` or an
  `order_by_field` of their own.

## The setting

An administrator chooses it in the **Tables and data** step of System Settings, in the popover of the
table's name ([how it works](settings/tables.md#default-sorting)). It is stored by model:

```json
{"columns": {"documents.record": {"sorting": ["-date", "number", "department__name"]}}}
```

- Up to five names (`MAX_ORDER_KEYS`), the most important first, `-` for descending. All
  tables of the model follow.
- A name is a column of the table first, with the column's own `order_by` and
  `order_<name>()`, so that the default and a click on its header never differ. Otherwise
  it is a field of the model, also one that no column shows, or a path to a linked record.
- Each key is checked by itself when a table is drawn. One that cannot be used is skipped,
  the others stay, and the log names it once: a name that is gone, a value worked out in
  Python, a path that leads to many records.
- A column that the administrator or the person hides still counts.
- A stored name is never thrown away because it is unknown.

### What the step offers

`order_choices()` in `dlux/utils/order_words.py` works it out for each table that the step
finds, with the rules of a drawn table and without reading a record:

- the columns that can be sorted, then the other fields of the model. A linked record that no
  column shows is offered by its name (`department__name`) when its own model has no order
  by a name. A path that is already stored is offered too;
- the words for the two directions, by the kind of value: newest first, A to Z, highest
  first, yes first. Choices sort by what is stored, so the words name the label that really
  comes first ("Closed first"). A label is the header of the column, else the label of the
  field, in the reader's language;
- the order of `Meta.order_by`, which the first change starts from. An order written in a view
  cannot be seen here. When tables of one model declare different orders, none is shown.

A field that nobody may see is not offered. One that needs a permission is offered with a
note, and is skipped for each reader without it.

## Declaring an order

`Meta.order_by` of django-tables2, where a name may also be a field without a column:

```python
class RecordTable(DluxTable):
    class Meta(DluxTable.Meta):
        model = Record
        fields = ("number", "title", "date")
        order_by = ("-date", "-number")
```

A table whose order must not be changed in the setting, such as cards that people put in
order by hand or a ranked search, says `dlux_default_order = False` in its `Meta`. Clicks
on its headers still work. A table with `orderable = False` is treated the same way, and so
is a view that orders its rows and switches the pages off (`get_table_pagination()` returns
`False`), as one does that draws the rows as cards. A table without the footer
(`dlux_show_footer=False`) follows the setting.

A header is a link only where the click can work. A column that is worked out in Python is
no link unless the table has an `order_<name>()` for it:

```python
def order_total(self, rows, is_descending):
    rows = rows.annotate(total=F("price") * F("amount"))
    return rows.order_by("-total" if is_descending else "total"), True
```

What the method adds to the rows is kept, and the default order follows it.

## Downloads

A download that takes its records from the table holds them in the order on screen, the
clicked header included. That is so for `table.data` in a view that cuts the page itself:

```python
table = RecordTable(filterset.qs, request=request)
if "downloadzip" in request.GET:
    page = Paginator(list(table.data), request.GET.get("per_page", 20)).page(request.GET.get("page", 1))
```

The table shows as many rows as the person chose once, while such a view reads `per_page`
from the address. So a [ribbon](ribbon.md) button that leads back to its own list carries the
page size in force, and the file holds the records of the page. A size counts as the
person's choice for other lists only when a page is drawn with it, so no download changes it.

Most lists need no code for this: see [List Downloads](list-downloads.md). A view that decides
itself what to send can hand over the table:

```python
from dlux.fetcher import fetch_excel, fetch_file
from dlux.utils import shown_rows

fetch_excel(request, table)     # every record that the filters left, in the order on screen
fetch_file(request, table)      # the files of this page
shown_rows(table)               # the records of this page, as a list
shown_rows(table, "all")        # every record that the filters left, a queryset where there is one
```

- `scope="page"` or `scope="all"` changes what `fetch_excel()` and `fetch_file()` take.
- The records that [miss one word of a search](search.md#records-that-miss-one-word) are on the
  page, and so in `"page"`. `"all"` leaves them out; `table.data` holds them.
- The table is the one built for the request that asks for the file: `self.get_table()` or
  `context["table"]` in a class view. A table built without the request knows no page, and
  `shown_rows()` says so instead of giving every record.
- The address of the download carries what the list's address says: `sort`, `page`,
  `per_page` and the filters. Without `sort` the file follows the default order.
- Records that come from the filter or the model and not from the table keep the order of
  their own query. "Export entries" in the reports goes by the primary key.

## Hidden fields

An order tells the sequence of what it goes by, also where the value itself is not shown.
So each key is checked for the person looking:

| | Setting | `Meta.order_by` | `order_by=`, view, model |
|---|---|---|---|
| Reads a field that [`dlux_field_permissions`](developer-guide.md#fields-that-need-a-permission) hides from the person, also through a linked record, a calculation or a subquery | skipped | skipped | skipped |
| Goes by a column that this one table was built without (`exclude=`), under any name of its field (`owner`, `owner_id`, `owner__pk`) | skipped | skipped | used |
| Has a secret in its name (password, token, salt and the like), or is a file, a picture, JSON or binary data | skipped, unless it is a shown column with a sortable header | used | used |
| Is the scope, the person who created or changed the record, or a deletion or extra audit column | skipped, with the same exception | used | used |

- An address can only name columns of the table.
- `created_at` and `updated_at` may be chosen for everybody. They tell the sequence of
  entry and nothing else.
- A column that the code hides, with `visible=False` or `table.columns.hide()`, sorts
  nothing: the setting and an address skip it, also when it is hidden after the table was
  built, for example in `before_render()`. `table.columns.show()` brings it back. A shown
  column may still name a hidden one in `order_by=`, and the code may sort by any column.
- A column that the administrator or the person put away can still be sorted by.
- `table.exclude`, or `visible` changed by hand on a finished table, comes too late for the
  order. A field that matters belongs in `dlux_field_permissions`.
- On a public page an order by a field that is not shown tells every visitor the sequence
  of that field.
- Raw SQL that does not name the field, and a list that the view has sorted itself, cannot
  be checked, on screen or in a file.

## Special rows

| Rows | What happens |
|---|---|
| A Python list | The setting, the table's code and clicks sort it, empty values last. What is equal keeps the place it has in the list, and without a key the list stays as it is. Values that cannot be compared go by their text. |
| `values()`, groups, `union()`, `distinct("field")`, `extra(order_by=…)` | Only shown columns sort them, without a last key and without a rule for empty values: a primary key would split the groups. `distinct("field")` takes no setting, and only the headers of its own fields sort it, because the database wants those first. |
| A slice (`[:200]`) | Never sorted again; its headers are no links. |
| Rows that the view has already read | Left alone while no setting, table class or click asks for an order, so what the view put on them stays. |
| A linked record | Named as text (`"department"`), it goes by the order of its own model; as `F("department")` by its key. |

Tables with a template of their own or `dlux_table = False` keep what django-tables2 does.

## Large tables

Up to some ten thousand records nothing needs to be done. Beyond that an index that
begins like the order lets the database read one page instead of sorting every record.
PostgreSQL sorts the few records that are equal in it by the rest, such as the default
order behind a clicked column; SQLite needs the whole order in the index.

```python
class Meta:
    indexes = [
        # "weight" and "-weight", a field that is never empty.
        Index("weight", "id", name="record_weight"),
        # "-date", where the date may be empty. PostgreSQL only.
        Index(F("date").desc(nulls_last=True), F("id").desc(), name="record_newest"),
        # "title", a text that may be blank.
        Index(NullIf("title", Value("")), "id", name="record_title"),
        # "-title". PostgreSQL only.
        Index(NullIf("title", Value("")).desc(nulls_last=True), F("id").desc(), name="record_title_down"),
    ]
```

PostgreSQL does not use an index on the field alone for a descending order with empty
values last, nor an ascending one read backwards, which has them first. SQLite refuses
`nulls_last` in an index and needs none: there `fields=["-date", "-id"]` serves the same
order, and `record_title` both directions. A field that cannot be empty (`null=False`, and `blank=False` for text) is
sorted as it is, so its ordinary index still helps.
