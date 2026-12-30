# Document files

A *document file* is a model `FileField` that holds a record's PDF. DjangoLux
connects everything around it — the upload card (with Scan), accepted file
types, the PDF viewer, the page editor, downloads and file history — from one
registration. Projects keep their models, permissions and naming; they write no
views, templates or history code. The design decisions are in
[§8](#8-design-decisions).

Every save of a document file reads and rewrites the PDF with `pypdf`, so the
project installs the `pdf` extra (`django-lux[pdf]`; generated projects pin
`django-lux[ocr,pdf]`). While a document file is registered and `pypdf`
is missing, system check `dlux.W103` names the registered fields.

## 1. One call

```python
# <app>/apps.py — AppConfig.ready()   (or the app's dlux_options.py)
from dlux.files.registry import register_document_file

register_document_file(
    Contract, 'pdf_file',
    accept=('pdf', 'image'),            # default; kinds from the file-type registry (§2)
    file_name=contract_file_name,         # optional: (document, field_name) -> storage name
    pdf_metadata=contract_pdf_metadata,   # optional: document -> {'/Title': ..., ...}
    can_access=reviewer_access,         # optional: (request, document, action) -> True / False / None
    queryset=archive_queryset,          # optional: (request, model) -> QuerySet to look documents up in
    ocr=True,                           # optional: False keeps this field out of OCR text (docs/ocr.md)
    public=is_published,                # optional: document -> True serves its stored file to anyone
)
```

| Hook | Default |
|---|---|
| `accept` | `('pdf', 'image')` |
| `file_name` | the field's `upload_to` applied to `<model>_<pk>.pdf`; a name containing `/` is used as is. The storage never overwrites; a taken name gets a suffix. Downloads keep this name until an administrator chooses [names for the model](list-downloads.md#file-names). |
| `pdf_metadata` | `{'/Title': str(document), '/Subject': <verbose name>}`; existing info keys are kept unless replaced. |
| `can_access` | `None` for every action, i.e. the standard check below. `True` grants, `False` refuses. Actions: `view`, `download`, `history`, `edit`. |
| `ocr` | `True`: the field's text is read when OCR is enabled in Extra Features, and the viewer offers **Extracted text (OCR)**. `False` opts the field out. See [OCR text](ocr.md). |
| `queryset` | the dynamic modal's scope- and access-filtered set (`_scope_filtered_modal_queryset`). A project whose central users see `scope IS NULL` rows supplies its own. |
| `public` | `None`: only users who pass the standard check get the stored file from `/media/`. See below. |

The standard check is `view_<model>` for `view`/`download`/`history` and
`change_<model>` for `edit`, on a document found in the lookup set (scope
applied, soft-deleted rows hidden). Backend checks match what the UI offers
(DSRP-1).

A `public` callable `(document) -> bool` returning `True` lets anyone, signed in
or not and whatever their scope, fetch that document's file from the proxy, such
as a published contract on a public site. It is not consulted for a soft-deleted
document, and it doesn't open the viewer, editor or history views. See
[Stored files](deployment-configuration.md#stored-files-media).

## 2. File types (`dlux.files`)

```python
from dlux.files import register_file_type

register_file_type(
    'heic', extensions=['.heic'], mime_types=['image/heic'],
    sniff=lambda data: data[4:12] in (b'ftypheic', b'ftypheix'),
    to_pdf=heic_to_pdf,                 # bytes -> PDF bytes; omit for kinds that are stored but not paged
    label_key='files_type_heic', label='HEIC', max_bytes=50 * 1024 * 1024,
)
```

Built in: `pdf` and `image` (JPG/JPEG, PNG, TIF/TIFF, WebP). Projects register
their own kinds as above.

- `detect_file_type(data, filename, accept)` decides by **content**: the
  extension must belong to an accepted kind and the bytes must match it.
  Renamed, damaged and unaccepted files raise `ValueError` with a translated
  message (`files_*` strings).
- `validate_upload(upload, accept, limit)` is the form version
  (`ValidationError`).
- `to_pdf_bytes()` returns PDF bytes, `accept_attribute(accept)` the
  `<input accept>` value, and `convertible_types()` the kinds other than PDF that
  can become pages.

Images become pages without visible loss:

- A JPEG is embedded with its compressed pixels untouched. Its EXIF orientation
  becomes the page rotation; mirrored orientations are redrawn losslessly. Of a phone's
  JPEG with a second picture in it, the photo is used.
- Every other image is stored as Flate-compressed pixels, greys of 16 bits with 8.
- There is one page per image and one per frame of a multi-page TIFF; an
  animated WebP gives its first frame. Transparency is flattened onto white.
- Only what draws the picture goes into the page. The place, the camera and other
  notes in the image file do not.
- A page keeps the image's own size at its recorded DPI (72–1200), or at 150
  DPI.
- Refused are images above 89 megapixels, or 50 when they have to be redrawn upright; a
  WebP above 25; a JPEG above 65 that cannot be embedded as it is, or 32 in four colours;
  more than 1,000 pages in one file, 2 GB of them unpacked, or 500 MB or 60 seconds of
  them as a PDF; a JPEG with more than 50 passes or 5,000 parts; and a TIFF with more than
  100,000 strips on a page or 500,000 in all, with strips that share their data, or with
  tiles far larger than its picture.

Every assembled or saved PDF is cleaned up losslessly
(`dlux.pdf.assembly.optimize_pdf_writer`): page content streams are
Flate-compressed and identical objects are stored once. Nothing is downsampled;
lossy shrinking is not offered.

A field that stores its images as they are keeps them byte for byte: a scan or a photo
may be evidence. A form can ask for clean pictures on such a field with
`apply_picture_field()`; see [Picture fields](ui-integration.md#picture-fields).

## 3. What the registration provides

![A contract's window with its details and the PDF viewer](images/document-window.webp)

| Surface | Detail |
|---|---|
| Routes (in `dlux.urls`) | `/sys/files/<app>/<model>/<pk>/<field>/` + `source/` (inline), `download/`, `edit/` (page editor), `history/` (modal list), `history/<version>/download/`. Excluded from navigation discovery. The file goes by [the naming rule of the model](list-downloads.md#file-names), not by its stored name. |
| Route names | `dlux_document_file_source`, `_download`, `_edit`, `_history`, `_version`. File responses: [Serving stored files](#serving-stored-files). |
| Viewer | `{% load dlux_files %}{% dlux_document_viewer object 'pdf_file' %}` renders `dlux/pdf/viewer.html` with these routes; edit and history buttons follow the user's access and the PDF tools settings. `dlux.files.views.document_file_context()` gives the same context to a project template. |
| Page editor | The built-in `DocumentFileAdapter` behind `PdfEditorView` (accept = the registration's kinds). Images join as pages; pages can be selected, rotated and fitted to A4; Scan uses ScanLink (§5). Saving keeps the previous file in history. |
| Forms | Every form the dynamic modal builds gets, for each registered field, the DjangoLux file card with Scan, the `accept` attribute and the server-side type check (`dlux.files.forms.apply_document_file_fields(form)`; a project form can call it too). Every other plain file field on the form refuses uploads a browser would run as a page or script: HTML, SVG, XHTML, XSLT, MHTML and JavaScript by extension, or markup such as `<html>` or `<svg>` at the start of the file under any name (`files_active_content`). A model field that lists its own extensions with `FileExtensionValidator` decides for itself. `dlux.files.is_active_content(data, filename)` and `refuse_active_content(upload)` give a project form the same check. |
| Modal save | The modal save and the history write share one transaction: a replaced file goes to history (`replace`, or `clear` when emptied) and stays in place, a new PDF gets metadata and its target name while the upload itself stays beside it, and an accepted image uploaded through the form becomes the PDF (the uploaded image itself is not kept). |
| Direct `/media/` links | On a stack-schema-4 proxy, the file's own `/media/` path is served only to users who may view the document: the same scope and `can_access('view')` check as `source/`. The current file of any other file field on the document model (an attachment, a photo) follows the same check, in any folder. Other files in the document files' folder or in the folder they are uploaded to, and earlier files of any document, are refused to everyone. See [Stored files](deployment-configuration.md#stored-files-media). |
| Soft delete | Deleting a registered document (`instance.delete()` or `queryset.delete()`) soft-deletes its history rows with the same time and actor; `restore()` brings back exactly those rows. |
| Removal for good | `hard_delete()` (Reset data's permanent mode included) leaves the document's files on disk. Their names are noted in `FileVersion` rows whose `field_name` starts with `removed:`, so `/media/` keeps refusing them; no history view shows these rows and Reset data keeps them. |

The PDF tools settings (System Settings → Extra Features: editing, history,
maximum pages and size) still apply to every surface.

![A form with the file card of a signed copy: open, upload, scan and clear](images/document-file-card.webp)

![The page editor with two pages that can be dragged, rotated and removed](images/document-editor.webp)

### Serving stored files

`source/`, `download/` and version downloads go through
`dlux.files.serving.serve_file(request, field_file, *, content_type=None, as_attachment=False, filename=None)`.
It serves an already-authorised stored file and never checks access; callers
do. A project's own file view can use it the same way
([PDF toolkit](pdf-toolkit.md#editor-adapter)).
`serve_stored(request, name, *, storage=None, ...)` does the same for a name in a
storage (the default storage unless given), with the same options.

Behind a proxy that can send files, the bytes come from the proxy and the app's thread
is free at once ([Downloads sent by the proxy](deployment-configuration.md#downloads-sent-by-the-proxy)).

| Request | Response |
|---|---|
| Plain `GET` | `200` with the whole file |
| One byte range | `206`; `416` when it cannot be satisfied |
| Several ranges, or a stale `If-Range` | `200` with the whole file |
| Matching `If-None-Match` / `If-Modified-Since` | `304` |

Every response carries `Accept-Ranges: bytes`, an `ETag` (built from the storage
name, size and modification time), `Last-Modified` when the storage reports a
modification time, `nosniff` and `Cache-Control: private, no-cache`. A missing file is a
`404`.

Only raster images and PDF open in the browser. Any other type could run as a page of
this site, so it is sent as a download with a sandboxing `Content-Security-Policy`,
whatever `as_attachment` says. `content_type` decides when it is given, else the file
name.

Without a `filename` a registered document file, and any file of a record whose stored name is only
random letters, goes by [the naming rule](list-downloads.md#file-names) for the person who asks. Any other
keeps its stored name, which may be the one that somebody gave the file. The type is that of the stored
file. A `304` carries the name too, so a browser that has the file learns its new name.

Byte ranges let pdf.js draw the first page before a large scan finishes
downloading; revalidation means reopening a record does not download an
unchanged file again.

## 4. File history

![The version history of a contract with the pages, the file and who changed it](images/document-history.webp)

- `dlux.FileVersion` (migration `0026_file_versions`, additive and inline-safe):
  generic document link, `field_name`, `version_number`, `action_type`
  (`replace`, `edit`, `normalize`, `clear`), `archived_file`
  (`dlux/file_history/<app>_<model>/<id>/<field>/v<n>_<name>`),
  `active_name_before`/`after`, `page_count`, `metadata`, scope and audit fields.
  Unique on document + field + version. History rows take the document's scope,
  never the actor's.
- `dlux.files.history`: `save_new_version(document, pdf_bytes, field_name, user)`
  (editor saves), `record_upload(document, previous_name, field_name, user)`
  (form saves), `archive_previous(...)`, `versions_for(document, field)`,
  `next_version_number(...)`. The previous file is always copied byte-for-byte
  before the new one is written under a new storage name; nothing is
  overwritten. A missing original stops the save. Earlier files are never
  deleted: the replaced file and a PDF upload stay in the document's folder
  beside their history copy, so they remain available for audits. `/media/`
  refuses them to everyone, and the history views serve the copies.
- The history lists and sends an earlier file under the record's name with **Earlier version** and the
  number of the version at the end, `Contract_Signed_copy_112_2026-12-20_Earlier_version_3.pdf`, so
  that nobody takes it for the present file. A long name is shortened before that part.
- Soft-delete wiring uses `dlux.models.soft_delete_signals` (`soft_deleted`,
  `restored`). `ScopedModel` and `ScopedQuerySet` gather the arguments only when
  a receiver is connected for that model, so unregistered models pay nothing.
- The history table's translated **Changed by** column shows each version's
  `created_by`: the person who edited, replaced or cleared the file, alongside
  the timestamp. It displays their full name, falls back to username, and shows
  `—` when no actor is recorded. The archived PDF is the file from before that
  change.

### Moving a project's own history

```bash
python manage.py dlux_adopt_file_history documents.DocumentFileVersion           # dry run: counts only
python manage.py dlux_adopt_file_history documents.DocumentFileVersion --apply --verify
```

Copies every row (soft-deleted ones included) with all values kept: document
link, field, version number, action, archived file name, before/after names, page
count, metadata, scope, created/updated/deleted times and users. Archived files
stay where they are; the copies point at the same storage names, which `/media/`
refuses to everyone once adopted. History downloads keep serving them.

Re-running skips adopted rows; a different row with the same
document/field/version is a conflict and stops the run before anything is
written. `--verify` checks each copy and that its file can be read. The source
table is never modified; a later project release retires it.

## 5. Scan

`scan_button.js` exposes `window.DluxScan.scan({messages, onProgress, metadata})`,
which resolves to the scanned PDF. The file card's Scan button and the page
editor both call it, so they share the ScanLink health checks (HTTPS/HTTP
fallback), scanner selection, progress text and translated errors; see
[How a scan connects](scanlink.md#how-a-scan-connects).

File-card Scan buttons inside modals loaded after the page work through event
delegation. The attribute set with the wording lives in
`dlux/helpers/scanlink/scan_messages.html`. ScanLink stays opt-in (System
Settings → Extra Features); without it no scan code reaches the page.

## 6. Existing adapters

`PdfEditorView` with a project adapter is unchanged: `accept` defaults to
`('pdf',)`, so existing editors offer PDFs only. Setting
`accept=('pdf', 'image')` adds images, converted to PDF in the browser round trip
(`POST /sys/files/convert/`, `dlux_files_convert`) so the adapter still reads PDF
bytes. This path and project-owned history models keep working until they
are removed in 1.26.0
([Deprecation countdown](deprecation-countdown.md)).

## 7. Moving a project over

Installing DjangoLux registers no fields, copies no history rows and rewrites no
archived files; each of these is an explicit project step.

1. Apply migration `0026_file_versions` (additive) through the normal migration
   flow.
2. `register_document_file(...)` for each document field, with
   `queryset`/`can_access` where the project's rules differ from the defaults,
   and `file_name`/`pdf_metadata` to keep its naming.
3. `dlux_adopt_file_history <app.Model> --apply --verify` on a restored copy,
   then in production.
4. Replace project PDF routes/templates with the DjangoLux routes and
   `{% dlux_document_viewer %}`; delete the copied history helpers.
5. Check current and historical downloads byte-for-byte on the restored copy
   before deploying.

## 8. Design decisions

- **D1 — History storage:** one table, `dlux.FileVersion`; projects move their
  rows with `dlux_adopt_file_history` (deployed history is a few hundred editor
  changes); archived files do not move.
- **D2 — Page size:** pages keep their own size (A3 scans, receipts and
  screenshots stay as they are); **Fit to A4** is an editor option for selected
  pages, PDF or image.
- **D3 — Original images:** not kept. The assembled PDF is the record; earlier
  PDFs, including pages that came from images, stay in history.
- **D4 — Image types:** JPG, JPEG, PNG, TIF, TIFF and WebP; more through
  `register_file_type()`.
- The asset manager stays a separate feature (a reusable library) and does not
  use the file-type registry.
