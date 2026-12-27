# Managed assets

DjangoLux provides a superuser-only Asset Manager dynamic modal, opened from the
Options admin-panel action rail. Its `sys/assets/` endpoint returns modal JSON rather
than a standalone page. It centralizes reusable branding images and WOFF2 font files
while keeping each feature's semantic field in its own settings form.

![The Asset Manager of a shop with its saved images](images/assets.webp)

The *library* it manages is not superuser-only: any model can hold an asset through
`ManagedAssetField`, and the field's own permission decides who may add to it — see
[Using an asset field in a project](#using-an-asset-field-in-a-project).

The modal uses fixed Dlux Ribbon tabs that are not part of the configurable
list-page Ribbon Builder:

- **Images** shows only the image grid. **Upload images** stays in the modal footer,
  opens a multi-file chooser, and uploads immediately after selection. Image names
  come from their files and can be changed in place by selecting the displayed name;
  renaming does not change the stable asset slug or stored filename.
- **Fonts** keeps its metadata in two desktop rows, followed by a full-width file row
  and a family/variant list. Its upload action stays with that form, and the modal
  footer is hidden on this tab.

Tab links use `asset_tab=images|fonts`. Modal-internal navigation preserves the
original manager URL for delete routing while successful uploads reload the selected
tab. Unknown tab values resolve to Images.

## Using an asset field in a project

`ManagedAssetField` is the file field to reach for whenever a model holds an image or a font. It costs what an `ImageField` costs:

```python
from dlux.models import ManagedAssetField, ScopedModel

class Product(ScopedModel):
    image = ManagedAssetField(kind='image')
```

That is a `ManagedAsset` foreign key with `null=True`, `blank=True` and `on_delete=PROTECT` already set — an asset in use cannot be deleted out from under a record — plus the two things a picker needs: the **kind** of file that belongs there and the **namespace** it lives in.

The form side is one mixin. It swaps each asset field for its picker and resolves the selection on save:

```python
from dlux.forms import ManagedAssetFormMixin

class ProductForm(ManagedAssetFormMixin, forms.ModelForm):
    class Meta:
        model = Product
        fields = ['name', 'image']
```

Use `build_asset_field('image')` to place it in a crispy layout, the same way `build_file_field` places a plain file field. Set `asset_capture = 'environment'` on the form and a phone opens the camera rather than the file chooser.

Without the mixin, call `apply_asset_pickers(form)` and `apply_asset_selections(form, instance)` directly. The picker is built in the form layer rather than by the model field's `formfield()` because `dlux.models` importing `dlux.forms` closes an import cycle through `dlux.widgets`.

### Namespaces

Every asset carries a namespace, and a picker lists only the namespaces its field is declared to read. That is what keeps branding off a product form and product photos out of the branding picker, without anyone remembering to filter. It defaults to the owning model's `app_label.modelname`.

A field that should *see* another pool without writing into it says so:

```python
image_override = ManagedAssetField(
    kind='image',
    namespace='public_catalog.listing',
    reads=['catalog.product'],
)
```

`namespace` is where an upload lands; `reads` widens what the picker lists and never
widens what it writes. An asset id posted from outside the read set is refused during
`clean()`, not merely hidden in the UI.

De-duplication is keyed on `(namespace, checksum)` rather than the checksum alone —
matching globally would hand one pool's row, title and all, to a caller who uploaded
the same bytes into another.

Namespaces dlux owns: `dlux.systemsettings` (branding), `dlux.fonts`, `dlux.scanlink`, and `dlux.shared`.

**`dlux.shared` is read by every picker, automatically.** A file uploaded straight
through the Asset Manager's Images tab lands there, because it belongs to no single
model — an admin putting a file in the library by hand is doing it so a form can use
it, and having to name which form in advance would defeat the point. No field has to
list it in `reads`.

An asset whose `namespace` column is empty belongs to whatever its kind defaults to:
`dlux.systemsettings` for an image, `dlux.fonts` for a font, `dlux.scanlink` for an
installer. `effective_namespace` resolves it, a picker matches those rows when it
reads that default, and `save()` writes a concrete value the first time the row is
touched.

### Instant upload and who may do it

Choosing a file uploads it immediately and the form then carries only an asset id.
The picker posts the field it belongs to as `app_label.modelname.fieldname`, and the
server resolves that against its own registry of declared fields to decide the
namespace, the accepted kind, and the permission. The identity is an identifier,
never a grant: a forged or renamed value resolves to nothing and is refused, and
nothing in the request body can choose where a file lands.

**Whoever may add or change the record may add its picture** — the field's own
`add_`/`change_` permission is the gate. There is deliberately no `add_managedasset`
permission to invent, seed and grant to every role that already holds
`change_product`. A picker built by hand with no field identity gets no instant
upload and stays superuser-only, which is what the System Settings branding pickers
do.

### Migrating off an ImageField

Keep the existing `ImageField` and add the asset field beside it, then name the pair on the form:

```python
class ProductForm(ManagedAssetFormMixin, forms.ModelForm):
    legacy_asset_files = {'image_asset': 'image'}
```

The first save with no asset chosen adopts the stored file into the library **in place** — the bytes are not copied, the existing storage name becomes the asset's file. Read through the asset and fall back to the legacy field until the backfill is complete.

## Uploaded pictures are cleaned

An image is cleaned before it is stored, whichever way it is uploaded, and keeps its
format:

- **Hidden data goes:** the place, the camera, an editor's notes and previews, the second
  picture a phone puts in a JPEG, and anything appended to the file. The colour
  profile stays, without the serial number of a screen some of them hold.
- **Upright:** a photo taken with the phone on its side is turned.
- **Size:** a picture longer than `DLUX_ASSET_MAX_IMAGE_EDGE` pixels is shrunk to that. The
  default, `3840`, fills a 4K screen and an A4 sheet at 300 dots per inch.

A picture that is upright and small enough keeps its exact pixels: only the parts that
do not draw it are left out. A turned or shrunk JPEG or WebP is compressed once more; a PNG
and a lossless WebP stay lossless, but a PNG with 16 bits a colour then has 8. Animated
GIF, PNG and WebP files and icons keep every frame, are never shrunk, and only lose
their hidden data.

A picture that cannot be read whole is refused, and so is one that asks for more work than
a picture should:

| Format | Refused above |
| --- | --- |
| GIF, PNG | 50 million pixels |
| WebP | 25 million pixels |
| JPEG | 65 million pixels at the scale it is decoded at, 178 million in the file, 50 passes, or 5,000 parts |
| ICO | 4096 × 4096 pixels in one of its pictures, or pictures that share their bytes |

A JPEG is decoded at a half, a quarter or an eighth of its size when that is enough for
`DLUX_ASSET_MAX_IMAGE_EDGE`, so one of 108 million pixels is accepted. A progressive JPEG is
always held whole and counts whole.

The browser shrinks a large JPEG before sending it, and the card shows the
picture. Both are conveniences: the server cleans every upload in any case. The browser's
copy prints as large as the photo. Its colours are those of a phone's wide screen when the
photo has them and the browser can write them, and plain sRGB otherwise. A CMYK photo is
sent as it is. A photo over `DLUX_ASSET_MAX_IMAGE_MB` holds the form back until it has been
shrunk.

A file already in storage is never rewritten. That includes one adopted from an
`ImageField`: it keeps what it holds until somebody uploads the picture again.

## Storage and references

`ManagedAsset` stores the file through Django's default storage plus its namespace,
type, MIME type, byte size, SHA-256 checksum, and image dimensions. Identical active
uploads of the same type *in the same namespace* reuse the existing row. The checksum is
that of the stored file, so two uploads of one picture match after cleaning.

Images and fonts are written to `dlux/assets/<kind>/<namespace>/`. Installers are
written to `dlux/assets/private/installer/<namespace>/`, which the media proxy
refuses to everyone, so they are served only by the app's own views. Changing that
path affects new saves only, so existing files keep their stored names.

`SystemSettings.logo_asset`, `favicon_asset`, `login_logo_asset`, and
`login_background_asset` are nullable `PROTECT` references.

The System Settings fields appear as System Logo, Favicon, Login Logo, and Login
Background. Their shared picker uses the standard Dlux file-card surface: the card
opens the compatible saved-file library in a field-anchored overlay that does not
reflow the form, while its compact toolbar provides open, upload, and clear actions.

A direct image upload is validated and registered immediately through the
`sys/assets/upload/` endpoint (`sys/setup/assets/upload/`, URL name
`managed_image_picker_upload`, is an alias of it). The first-run setup gate lets
that endpoint through, so the wizard's pickers upload before the system is
configured; the view still authorizes every upload against the field's declaration.

The returned asset replaces the pending browser file and is added to every
compatible picker on the open form, so later setup steps can select it without
saving settings first. Asset Manager image uploads publish the same browser event to
open pickers. Photos chosen in the Asset Manager are sent even when its window is closed
before they are shrunk, and a refusal is still shown. Clearing a file that was just chosen
goes back to what the picker held before. Clearing a saved one detaches it and never deletes
the file.

Legacy `SystemSettings.logo` and `favicon` files are still read. Saving settings
adopts a valid legacy file into `ManagedAsset` without copying it, then uses the
protected relation. The separate login logo falls back to the system logo when
unset.

## Upload policy

Only these formats are accepted:

- Images: GIF, ICO, JPEG, PNG, and WebP, verified with Pillow.
- Fonts: WOFF2 files with a WOFF2 signature.
- Installers: Windows `.exe` files that start with the `MZ` header, published as
  ScanLink releases (see [ScanLink](scanlink.md#publishing-installers)).

CSS, JavaScript, SVG, HTML, and arbitrary attachment uploads are not supported.

| Setting | Default | Limit |
| --- | --- | --- |
| `DLUX_ASSET_MAX_IMAGE_MB` | `10` | Largest image upload, in MB. |
| `DLUX_ASSET_MAX_IMAGE_EDGE` | `3840` | Longest side of a stored image, in pixels. `0` shrinks nothing. |
| `DLUX_ASSET_MAX_FONT_MB` | `20` | Largest font upload, in MB. |
| `DLUX_ASSET_MAX_INSTALLER_MB` | `200` | Largest installer upload, in MB. |

Each is a Django setting holding a whole number. A limit in megabytes below `1` is
raised to `1`, and a value that is not a number falls back to the default. The size limit
applies to the file as it arrives.

An image is also refused when it asks for more work than a picture should: a JPEG with
more than 50 passes or 5,000 parts, an icon with a picture above 4096 × 4096 pixels, in
run lengths, or with pictures that share their bytes, or a PNG with a colour profile
above 1 MB or more than 100,000 parts. The profile picture has the same limits, and pixel
limits at the size it is decoded at: 65 million for a JPEG, half of that in four colours,
25 million for a WebP or AVIF, 15 million for a JPEG 2000 and 50 million for the rest. An
AVIF is put together from pictures, which may not measure more than 60 million together.

## Cleaning up unused files

Each tab has a **Clean up unused** action that removes every asset in it that nothing
references. It previews what would go before deleting anything, and leaves alone
anything uploaded within the last 24 hours: instant upload registers an asset the
moment a file is chosen, so a shorter grace period would delete a picture out of a
record somebody is still writing.

References are counted the same way as for the command below
(`dlux.assets.prunable_assets()` reads `referenced_asset_ids()`), so a project's
`ManagedAssetField` images and assets held only by soft-deleted records are kept. If
a relation cannot be read, the action removes nothing and says so. `PROTECT`
re-checks each delete, so a reference added between the preview and the
confirmation blocks that row rather than the whole run. A stored file is removed
only after its row is deleted.

### `dlux_prune_assets`

`python manage.py dlux_prune_assets` reports, or with `--apply` deletes, managed
assets that nothing references:

| Option | Effect |
| --- | --- |
| *(none)* | Dry run: print the declared field count, the referenced asset count and the candidates grouped by namespace (the first 20 of each), and delete nothing. |
| `--apply` | Delete the candidates, each row before its stored file. One failed delete is reported and the run continues. |
| `--namespace NS` | Consider only this namespace. Repeatable. |
| `--kind KIND` | Consider only one asset kind (`image`, `font`, `installer`). |
| `--include-shared` | Also consider `dlux.shared`, which is skipped by default because it is a curated pool any field may read. |

An asset counts as referenced when any row points at it through any relation to
`ManagedAsset`: plain foreign keys (DjangoLux's branding fields, font variants and
ScanLink releases), one-to-ones, many-to-manys, and hidden relations such as the
`ManagedAssetField`s a project declares, which are also read from the field
registry. Rows are read through each model's base manager, so a soft-deleted record
that can still be restored, or a record in another scope, keeps its asset. If a
relation or declared model cannot be read (an app mid-migration, say), the command
refuses to prune rather than treat its assets as unreferenced.

Each delete runs in its own transaction and removes the row first. The stored file
is removed only after that row delete commits, and only when no other asset row uses
the same file. A delete the database refuses, such as one blocked by a `PROTECT`
reference added since the scan, is reported as kept and leaves both the row and its
file in place.

There is no 24-hour grace period: run it when no instant upload is waiting for its
form to be saved.

## Image deletion guard

The Images tab shows the usage report returned by
`dlux.assets.collect_asset_usages()`: the rows pointing at each image through any
relation, hidden ones and soft-deleted records included, grouped by model. A
relation that cannot be read is listed as a usage. Its delete action is disabled
while usages are visible, and database `PROTECT` relations remain authoritative if a
usage changes between display and submission. Deleting an unused image removes its
storage object after the database transaction commits.

## UI-managed fonts

A WOFF2 upload can register a font family, stable slug, display label, weight, and
normal/italic style. `ManagedFontFamily` and `ManagedFontVariant` feed the existing
font registry and `@font-face` generator, so the font becomes available to System
Settings through the normal allowed-font and default-font pipeline. Additional
uploads can add or replace variants for the same family and weight/style.

System-settings JSON exports contain storage names, not file bytes. An import
reattaches a referenced asset only when that storage object is available in the
destination storage.
