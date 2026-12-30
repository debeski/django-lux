# The Search Index Of File Texts

The [text that OCR read](ocr.md) from the files of a site is searched with every list, with the search
at the top of the page and with every other search that passes `model` to `arabic_search_q()`. Reading
some thousand texts for each search takes a second or more. On PostgreSQL the worker keeps an index that
says which texts can hold a word, and a search reads only these.

Nobody has to switch it on and a project needs no code. It serves every model with a
[document file](document-files.md), and a search finds the same with it and without it.

- For operators: [What it brings](#what-it-brings), [When it is there](#when-it-is-there),
  [What it needs](#what-it-needs), [Backups and restores](#backups-and-restores).
- For developers: [How it works](#how-it-works), [Texts in other languages](#texts-in-other-languages),
  [Ordinary fields](#ordinary-fields).

## What it brings

A list page over 15,000 records with a text of 300 to 1,000 Arabic words each, the whole answer:

| Search | Without the index | With it |
|---|---|---|
| One rare word | 0.5 s | 0.06 s |
| One word in a tenth of the texts | 0.5 s | 0.2 s |
| One word in nearly every text, such as «في» or «رقم» | 0.45 s | 0.45 s |
| Three rare words | 1.1 s | 0.13 s |
| One rare word and four that nearly every text holds | 1.3 s | 0.95 s |
| Three words that nearly every text holds | 1.0 s | 1.05 s |

A word that stands in more than half of the texts, and one of two letters, need all texts. Asking the
index in vain takes about 15 ms.

## When it is there

The task `dlux.tasks.file_text_index` looks every 15 minutes. It builds the index when texts of files are
searched (**Include extracted text in search**) and there are 2,000 of them or more; fewer are read in no
time. Building takes about 40 seconds for 15,000 texts and 7 minutes for 150,000. The site stays in use meanwhile, new texts are
stored, and a search reads all texts until the index is ready. Only a migration of this table waits.

The task also replaces an index whose building was broken off, and one that another version of DjangoLux
made with other rules. Two workers never build at once.

`manage.py dlux_doctor` says how it stands (`services.file_text_index`): in place, being built, to be
built, not needed, or not possible.

## What it needs

- **PostgreSQL with the extension `pg_trgm`**, which the official Debian images have, and the right to
  create it: the user of the database owns it, or has `CREATE` on it. The user of a generated stack has
  that right. An administrator can also run `CREATE EXTENSION pg_trgm;` once.
- **A language setting that knows Arabic letters** (`LC_CTYPE`): `en_US.utf8` and `C.UTF-8` do, `C` does not.
- **Room**: about as much as the texts take themselves, 45 MB for 15,000. Storing a text takes about
  10 ms longer, in the worker.

Where one of these is missing the worker writes one line to its log and asks again after a day. The
search goes on without the index. The same holds for other databases.

A database that moves to an image without `pg_trgm` cannot store texts while the index is there. The
worker takes the index away then, at the first text that cannot be stored or at its next look.

## Backups and restores

- A DjangoLux [backup](backups.md) holds no index and does not grow. A restore of the texts takes the
  index away first, inside its transaction, because filling it row by row would take minutes. The worker
  builds it again. A build that is under way is broken off. While another connection reads the table, as
  `pg_dump` does, the restore waits ten seconds for it, then keeps the index and takes longer.
- `pg_dump` carries the extension and the index. On a server without the extension the rows come in and
  the index is missing.
- There is no migration for it, so an older version of DjangoLux works on the same database.

## How it works

`files` in `dlux/text_index.py` is a partial GIN index over the trigrams (`show_trgm`) of each finished,
current text as `normalize_arabic()` writes it, so all [spellings](developer-guide.md#tables-and-filter-pages) of a
letter are one. A text that lacks a trigram of the word does not hold the word. The others are read with
the same pattern as without the index, so the answer never depends on it.

- **Every term is asked in one question**, `texts_holding()`, which reads no text. A term without three
  letters or digits in a row gives no answer there, nor does one whose letters change their number or
  kind between upper and lower case, such as `ß` and `ı`. All texts are read for these.
- **Several words**: the rare ones are read first. A record with every word, or with all but one,
  holds at least one of any two, so the common words are read only in the records that the rare ones
  leave possible. That holds for the texts of the listed records; those of linked records are read in full.
  The search at the top does the same, and a record that holds a rare word only through a link stays possible.
  A filter that uses what it found in a query of its own, such as one that looks for the newest of it,
  gets complete answers: it is asked again. Where the first words are in half of the
  texts or more, everything is read in one go.
- **An error stays outside the page**: the question has a savepoint, and all texts are read instead. The
  same happens after two seconds without an answer.
- **PostgreSQL counts the table anew after a build** (`ANALYZE`). With older counts it could take
  another index and make the trigrams of every text for each search.

A text search of your own can take part in the order of the words:
`register_model_text_search(builder, to_read)` in `dlux.utils.arabic`, where `to_read(model, term)` gives
the share of its texts, 0 to 1, that it has to read for the term, or None.

## Texts in other languages

The [second labels](second-labels.md) of a site have an index of the same kind (`labels` in `dlux/text_index.py`), made by the
same task from 10,000 texts on, with the same needs, whether or not texts of files are searched. `manage.py dlux_doctor`
says how it stands (`services.second_label_index`).

A search asks it once for all words, and reads the texts that can hold one of them once for each model. A word that more than half
of the texts or more than 5,000 can hold is looked for in all texts of the model. With 67,000 texts of five models it looks like this
(the whole answer of 20,000 records):

| Search | Fields off | On, without the index | On, with it |
|---|---|---|---|
| A list, one rare word | 0.05 s | 0.08 s | 0.06 s |
| A list, five words | 0.20 s | 0.24 s | 0.21 s |
| At the top, three words | 0.15 s | 0.21 s | 0.17 s |
| At the top, the exact text | 0.04 s | 0.08 s | 0.05 s |

It is built in two seconds, takes 6 MB, and storing a text takes 0.1 ms longer. Where the extension is gone from the server,
texts cannot be stored until the worker has taken the index away; the records themselves are.

## Ordinary fields

Titles, numbers and names need no index of this kind. A search for a part of a word goes through all
records, which takes 20 to 30 ms for 15,000 of them and stays under a quarter of a second for 150,000,
linked names included.
