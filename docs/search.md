# Searching A List

The search box of a list takes several words in one go. A record is found when it holds all
of them, in any order and in any of the fields that the project searches: `lease 2025` finds
the lease of 2025 although no field holds the two side by side.

![A list of books searched for an author and a word of the title: the book with every word, then the heading Missing one word and another book of the author](images/search-words.webp)

A project needs no code for this. It works in every FilterSet whose text search is called
`keyword`, `q` or `search`.

- For people: [The words](#the-words), [Records that miss one word](#records-that-miss-one-word),
  [Words or exact text](#words-or-exact-text), [What was found is marked](#what-was-found-is-marked),
  [The search at the top of the page](#the-search-at-the-top-of-the-page), [Limits](#limits).
- For a developer: [How it works](#how-it-works), [Choosing for a project](#choosing-for-a-project),
  [Links that the search at the top follows](#links-that-the-search-at-the-top-follows),
  [Rows that a project draws itself](#rows-that-a-project-draws-itself),
  [A view that reads its search text itself](#a-view-that-reads-its-search-text-itself).

## The words

- Words are parted by spaces. Punctuation at their edges goes, and a word that is typed twice
  counts once, also in another Arabic spelling (`إجازة`, `اجازه`).
- **Quotes keep words together**: `"north harbour" lease` looks for the two side by side and for
  `lease` anywhere. All kinds of quotes work, « » included.
- **A word with the Arabic article finds the word without it** when two words or more are typed:
  `القرار المباني` finds «قرار تنظيم مباني». It holds for ال, وال, بال and لل, when at least three
  letters are left, and not between quotes.
- What the whole text finds is always among the results, so a search with words never finds less
  than the exact text.
- One word alone is searched as it was typed.

## Records that miss one word

From three words on, a table shows the records with every word first, and after them, under the
heading **Missing one word**, those that hold all but one. Each says which word it misses
("without: bridge"), in the first column that has a heading in words, so not under a box, a picture
or a button.

- Both groups are one list: the pages run through them, and a page that begins inside the second
  group begins with the heading.
- The [default order](table-sorting.md) holds inside each group. A pressed header sorts all the
  records together. The heading goes then, and the missing word stays.
- In [downloads](list-downloads.md#the-button) the filtered results hold the first group only.
- A single letter, «ال» and «و» have to be found, but do not count towards the three and are never
  the missing word. A digit counts.

## Words or exact text

A quiet button after the search field says how the list is searched: **Words**, or **Exact text**, which
looks for the text as it was typed, side by side and in one field. Pressing it changes to the other
and searches again, if there is a text in the box. Without one nothing is loaded; only the address and
the links of the page take the new choice. Where there is little room the button is an icon. On a phone
the [ribbon](ribbon.md#on-a-phone) shows it inside the field, once the field has the focus or a text.

- **It is remembered for each person** and holds for every list and for the
  [search at the top of the page](#the-search-at-the-top-of-the-page), until they press it again
  (`search_match` in `Profile.preferences`).
- **The address says it too**: `dlux_match=words` or `dlux_match=exact`, anything else is ignored. The
  search form always sends it, and sorting, paging, tabs, the number of rows and Clear keep it. So a
  copied link searches the same way for everybody, and opening one changes nobody's choice.
- What counts is the address, else the choice of the person, else
  [what the project starts with](#choosing-for-a-project).
- It is no filter: it does not light up Clear, and the button of the
  [ribbon on a phone](ribbon.md#on-a-phone) does not count it.

Under the search a line says how many records were found: "16 with all the words, 63 missing one
word." It is there for two words or more, and when a [limit](#limits) was applied. The numbers are those
of the table with the FilterSet's rows. There are none without a table, with the rows spread over several
tables, and where a row is not one record.

For the exact text of two words or more the line says "Searched for the exact text." A table that then
finds nothing offers **Search for the words**, which is remembered like a press on the button.

The button and the line belong to the [ribbon](ribbon.md). `setup_filter_helper()` gives the button to a
plain filter bar. A list with a search form of its own has none, and follows the address and the
choice of the person all the same.

## What was found is marked

The words that a search found have a tinted background in the rows of the table, in every spelling
that the search accepts, and the exact text or a single word too. The word that a record misses is not
marked in it, even where a column that the search does not read shows it. A single letter, «ال» and «و» are not
marked beside other words.

The browser paints the marks over the text (CSS Custom Highlight API). The markup of the page stays as
it is, and a screen reader says nothing of them; a browser without that feature shows none. A word that
was found in the [text of a file](ocr.md) or in a field without a column has no mark. The colour is the
theme's accent, and a project changes it with `::highlight(dlux-search)`. On a badge or a button, which
may have that colour itself, the words are underlined (`::highlight(dlux-search-filled)`). With High
Contrast on, ink and ground change places.

## The search at the top of the page

![The search at the top finds a book by its author and year, and names a second one without the year](images/global-search.webp)

[Global search](ui-integration.md#global-search) takes several words by the same rules, spellings and
limits, among pages, settings and records. `log activity` finds the activity log.

- **The same button** stands in the last line of the drop-down, with the same remembered choice. A
  change there is taken over by the list on the page, unless that list shows a search.
- **Missing one word** is the last group, for pages and records together. It takes the places that
  full matches leave.
- **A step of System Settings** is found by the names of its settings too, in the language of the
  page: `password length` and «طول كلمة المرور» find Access & Security.
- A number is compared with the whole-number fields of a record too, and with its own number.
- What the whole text finds comes first, in all kinds of records, then what else holds every word.
- **The names of linked records count**: a book of the category History is found by `history`, by a word
  of its title and one of the category's name together, and by the exact text of the name too. What a
  record holds itself comes before what a link finds. [Which links it follows](#links-that-the-search-at-the-top-follows).

A list searches what its project chose, which may be more: a link of a link, or a long text of a linked
record. Such a word can be missing here although the list finds it.

## Limits

| Limit | What happens past it |
|---|---|
| 10 different words | The first ten count, and what the whole text finds. |
| 64 characters in one word | The exact text is searched. Between quotes a text may be longer. |
| 255 characters in all, also for the exact text | The first 255 count. |

## How it works

`dlux/utils/word_search.py` asks the FilterSet's own search filter once for each word and once for
the whole text, with the rows that the filter was given. So the project's rules hold for every
word: its fields, a number that is compared with a record's number, a year, the
[Arabic spellings](developer-guide.md#tables-and-filter-pages) and the [text of files](ocr.md), which has
an [index](text-search-index.md) of its own; with it the rare words are asked first. What a
filter hides from a person is not found, and a word that stands only in a hidden field counts as
missing.

A field with a text in the site's [other languages](second-labels.md#search) is found by each of them, whatever fields the
project's filter names. `list_text_q()` in `dlux/utils/arabic.py` adds what
`register_model_text_search(builder, in_lists=True)` gave it. Such a builder is called as `builder(model, term, fields)`: `fields` are
those the list itself searches, and all that may answer to a person who may not view the records.

For a linked record the filter decides: each condition that asks for a part of the typed text, or of one of its words, in a field
of one, such as `reader__name__icontains`, gets "or the field holds it in another language" beside it (`dlux/linked_texts.py`).
Not reached are `=` and `in`, `exclude()`, annotations, and a query inside the condition.
What the filter asks besides, such as `number=1` or `reader__name__startswith='North'`, holds for every record that is found, by
its own texts too: also beside a query or an `Exists()` that asks for the text, in each part of an `|`, and in an `exclude()`. A filter
that gives the text another form before it asks, such as one without dashes, finds a record by its own second texts only where it
asks nothing else. A restriction that always holds belongs in the queryset of the view. Who finds what goes by
[the rules of the search at the top](#links-that-the-search-at-the-top-follows), at every link of the way. Code without
a request, such as a command, finds nothing that way. From the other end of a link, as `volumes__title` in a
list of publishers, whoever may view the volumes finds them.

The rows of the view get one more condition, "the record is one of these". `filterset.qs` holds the
records with all the words, and `count()`, `filter()`, `annotate()`, `distinct()` and
`select_related()` work on it as on any other queryset.

Only a table takes in the records that miss a word, when it is built. Its pages and its total count
them, `table.data` holds them, and each record in it has `dlux_near`: 0 with every word, 1 without
one. `filterset.qs` never holds them, so totals, sums and tab counts made from it are of full
matches. For every record that a search found, in the order on screen, take
[`shown_rows(table, "all")`](table-sorting.md#downloads), not `table.data`. A list view with
`paginate_by` counts full matches too, and still answers for every page of its table.

The line and the marks belong to a table whose rows carry that condition. Another table of the same
records on the page has none. Rows that are a plain list or a `union()` cannot say it: they are marked
when no other table of the model is on the page.

A table shows full matches only when its rows are not single records or are cut: `values()`, a
slice, `union()`, `distinct()` by a field, a plain list. The same holds for rows that the view read
before it built the table, and for rows ordered with `extra(order_by=...)`.

A search stays with the exact text when the project's filter does more than leave records out:
when it sorts, slices, joins with `union()`, adds or changes an annotation, or makes the rows distinct by a field. The
same holds for a filter with `exclude=True`, and for a FilterSet with a `filter_queryset()` of its
own that does not call `super()`.

`filterset.dlux_search` says how the FilterSet searched: `match` (`words` or `exact`), `words` (those
that were asked one by one), `limit` (`words`, `word` or `text` for the limit that was applied, in
the order of the table above, else empty) and `text` (what was searched).

## Choosing for a project

| Where | Value | Meaning |
|---|---|---|
| `dlux_search_words` on a FilterSet | `False` | The project's own search, untouched: no words, no limits, no button, no marks. |
| | `"exact"` | Starts with the exact text; a person can choose words. |
| | `True` | Starts with words, whatever the project's setting says. |
| `DLUX_SEARCH_WORDS` in the settings file | the same values, `True` | The start for every FilterSet that says nothing itself, and for the search at the top of the page. |

```python
class SerialFilter(django_filters.FilterSet):
    dlux_search_words = False  # The text is one code, spaces included.
    keyword = django_filters.CharFilter(method="filter_keyword")
```

## Links that the search at the top follows

One step from a record, by its foreign keys, one-to-one fields and many-to-many fields without a
`through` model of their own. In the linked record the short text fields are read (`CharField`), not the
codes of `choices`, not what nobody types (`editable=False`, as the checksum of a file), not long texts
and not the text of files.

Nobody learns through a search what the pages do not show:

| Case | What the search does |
|---|---|
| The link is [hidden from the person](developer-guide.md#fields-that-need-a-permission) | It is not followed. |
| A field of the linked record is hidden, or its name suggests a secret | It is not read. |
| The person may not read the linked record: another scope, deleted, left out by the project's [row filter](developer-guide.md#rows-that-belong-to-one-user) | It does not count. |
| The person may not view the linked model | Only the name of the record counts, as `__str__` gives it, because the page of every record that is linked to it shows that name. A publisher's phone number finds nothing for them. |
| A user or a `Profile` | Only the user name, the first and the last name are read, never the e-mail address or the phone. The rules above hold too: whoever does not manage users finds only what is linked to themselves. |
| `created_by`, `updated_by`, `deleted_by`, `scope` and what `DLUX_AUDIT_COLUMNS` names | Not followed: they say who keeps a record and where, not what it is about, and most people do not see them. |
| Groups, permissions, content types, and models that the activity log leaves out | Not followed. |
| The field has a text in another [language of the site](second-labels.md) | It counts as the field does, by each rule above. For whoever may not view the linked model it counts where the pages show it as the name of the record in one of the languages. |
| Records of DjangoLux itself | Their links are followed only where the setting names them, so a person is found once and not as a profile too. |

A word that is held back this way counts as missing, as in a record that does not hold it.

A shown name is made by `__str__`, which no database can search. So for whoever may not view the linked
model, the database first finds the records by the fields, then up to 200 of each model are compared with
the names they show. Only where so many hold the text in a field that is not shown can one behind them be
left out; it is never given a missing word that it holds. The names are read without the long fields and
together with the records that they link to; a `__str__` that asks for more costs a query for each name.

`DLUX_SEARCH_DATA_LINKS` in the settings file changes what is followed:

```python
DLUX_SEARCH_DATA_LINKS = False  # No links at all.

DLUX_SEARCH_DATA_LINKS = {
    "library.book": ["category", "publisher__name"],  # These, and of the publisher only the name.
    "library.note": [],                               # None. Other models keep the default.
}
```

A path is a link, or a link and one text field of the linked model, which may be a long text or one that
nobody types too. It only chooses: the table above holds for every path.

The texts of a table are compared once for a search, whatever the number of words: for its own records and
for all models that link to it. A text of one word or with capital letters is compared once more as it was
typed. A table whose records are not searched themselves is read only while there is room for more results.
Where many records hold one of the words, a look at the first of them comes before that: if one holds the
whole text, the search takes the first with the whole text and reads on only while there is room.
Where more than 5,000 records hold one of the words, their texts are asked again for each question, and the
database looks from each record to the one it is linked to instead. A word of one or two letters counts as
one of these. For the table's own records the number is 500 where the key is not a whole number, such as a
UUID, and a table with a key of several fields is always asked again. With a very large table, name the
few fields that matter, or leave the link out.

## Rows that a project draws itself

A template that goes through `table.paginated_rows`, as one with cards does, gets the records in
the right order. One tag adds the heading and the missing word:

```django
{% load dlux_tags %}
{% for row in table.paginated_rows %}
    {% dlux_search_group table row as near %}
    {% if near.heading %}<h2 class="dlux-search-group">{{ near.heading }}</h2>{% endif %}
    <article>
        {{ row.record }}
        {{ near.note }}
    </article>
{% endfor %}
```

`near.heading` is empty but for the first record of the group on the page, `near.missing` is the word
alone and `near.note` the ready line with it. `{% dlux_search_group table row %}` without a name draws
heading and note in one place.

## A view that reads its search text itself

An autocomplete, a public catalogue or a view that reads `request.GET["q"]` by hand has no
FilterSet, and stays as it is. `search_by_words()` gives it the same search:

```python
from dlux.utils import arabic_search_q, search_by_words


def search(rows, text):
    return rows.filter(arabic_search_q(text, ["title", "number"], model=rows.model))


records = search_by_words(Record.objects.all(), request.GET.get("q"), search, request)
```

`search(rows, text)` is the view's own condition; it is asked for each word and for the whole text.
The answer holds the records with all the words, by the same rules and limits. An empty text gives
the rows back. With `request`, `dlux_match` in the address and the choice of the person count; leave
it out where the exact text is never wanted.
