import hashlib
import re
from pathlib import Path

from PIL import Image
from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files import File
from django.core.files.storage import default_storage
from django.db import transaction


IMAGE_EXTENSIONS = {'.gif', '.ico', '.jpeg', '.jpg', '.png', '.webp'}
FONT_EXTENSIONS = {'.woff2'}
INSTALLER_EXTENSIONS = {'.exe'}
FONT_SLUG_RE = re.compile(r'^[a-z][a-z0-9_-]{0,49}$')
FONT_FAMILY_RE = re.compile(r'^\w[\w .-]{0,99}$')
#: Fills a 4K screen, and an A4 sheet at 300 dots per inch.
DEFAULT_IMAGE_EDGE = 3840


def asset_max_bytes(kind):
    # Installers are whole desktop applications, so they need a far larger
    # ceiling than an image or a webfont.
    limits = {
        'font': ('DLUX_ASSET_MAX_FONT_MB', 20),
        'installer': ('DLUX_ASSET_MAX_INSTALLER_MB', 200),
    }
    setting_name, default_mb = limits.get(kind, ('DLUX_ASSET_MAX_IMAGE_MB', 10))
    try:
        limit_mb = max(1, int(getattr(settings, setting_name, default_mb)))
    except (TypeError, ValueError):
        limit_mb = default_mb
    return limit_mb * 1024 * 1024


def asset_image_edge():
    """The longest side a stored image may have, in pixels; 0 when nothing is shrunk."""
    edge = getattr(settings, 'DLUX_ASSET_MAX_IMAGE_EDGE', DEFAULT_IMAGE_EDGE)
    try:
        return max(0, int(edge))
    except (TypeError, ValueError):
        return DEFAULT_IMAGE_EDGE


def _checksum(upload):
    digest = hashlib.sha256()
    upload.seek(0)
    for chunk in iter(lambda: upload.read(1024 * 1024), b''):
        digest.update(chunk)
    upload.seek(0)
    return digest.hexdigest()


def validate_asset_upload(upload, kind):
    if kind not in {'image', 'font', 'installer'}:
        raise ValidationError("Unsupported asset type.")
    if not upload:
        raise ValidationError("Choose a file to upload.")

    size = int(getattr(upload, 'size', 0) or 0)
    if size <= 0:
        raise ValidationError("The uploaded file is empty.")
    # A cleaned picture may be larger than the file somebody chose, whose size the limit is for.
    if (getattr(upload, 'uploaded_size', 0) or size) > asset_max_bytes(kind):
        raise ValidationError("The uploaded asset exceeds the configured size limit.")

    suffix = Path(str(getattr(upload, 'name', '') or '')).suffix.lower()
    allowed_extensions = {
        'font': FONT_EXTENSIONS,
        'installer': INSTALLER_EXTENSIONS,
    }.get(kind, IMAGE_EXTENSIONS)
    if suffix not in allowed_extensions:
        raise ValidationError("This file type is not allowed for the selected asset type.")

    metadata = {
        'checksum': _checksum(upload),
        'size_bytes': size,
        'mime_type': str(getattr(upload, 'content_type', '') or ''),
        'width': None,
        'height': None,
    }
    if kind == 'font':
        upload.seek(0)
        header = upload.read(48)
        upload.seek(0)
        declared_length = int.from_bytes(header[8:12], 'big') if len(header) >= 12 else 0
        table_count = int.from_bytes(header[12:14], 'big') if len(header) >= 14 else 0
        reserved = int.from_bytes(header[14:16], 'big') if len(header) >= 16 else 1
        sfnt_size = int.from_bytes(header[16:20], 'big') if len(header) >= 20 else 0
        compressed_size = int.from_bytes(header[20:24], 'big') if len(header) >= 24 else 0
        if (
            len(header) != 48
            or header[:4] != b'wOF2'
            or size <= 48
            or declared_length != size
            or table_count < 1
            or reserved != 0
            or sfnt_size < 12
            or compressed_size < 1
            or compressed_size > size - 48
        ):
            raise ValidationError("The font file is not a valid WOFF2 asset.")
        metadata['mime_type'] = 'font/woff2'
        return metadata

    if kind == 'installer':
        # A Windows PE image starts with the DOS 'MZ' stub. This is a sanity
        # check on what is being published, not a safety guarantee — the file is
        # never executed here, only stored and handed to operators who asked for
        # it. The real protection is that it stays off MEDIA_URL.
        upload.seek(0)
        magic = upload.read(2)
        upload.seek(0)
        if magic != b'MZ':
            raise ValidationError("The installer is not a Windows executable.")
        metadata['mime_type'] = 'application/vnd.microsoft.portable-executable'
        return metadata

    from .translations import get_strings
    from .utils.images import READ_ERRORS, PictureTooLargeError, open_picture, refused_picture

    try:
        upload.seek(0)
        image, _parts = open_picture(upload.read())
        with image:
            metadata['width'], metadata['height'] = image.size
            metadata['mime_type'] = Image.MIME.get(image.format, metadata['mime_type'] or 'application/octet-stream')
            image.verify()
    except PictureTooLargeError as exc:
        raise refused_picture(exc, get_strings()) from exc
    except READ_ERRORS as exc:
        upload.seek(0)
        raise ValidationError("The uploaded file is not a valid image.") from exc
    upload.seek(0)
    return metadata


def _checked_and_cleaned(upload, kind):
    """``(what to store, its metadata)`` for an upload; `ValidationError` when it is refused."""
    from .translations import get_strings
    from .utils.images import CleanPicture, PictureError, clean_picture, refused_picture

    metadata = validate_asset_upload(upload, kind)
    if kind != 'image' or isinstance(upload, CleanPicture):
        return upload, metadata

    try:
        cleaned = clean_picture(upload, asset_image_edge())
    except PictureError as exc:
        raise refused_picture(exc, get_strings()) from exc
    return cleaned, validate_asset_upload(cleaned, kind)


def clean_asset_upload(upload, kind):
    """The upload as it will be stored, or `ValidationError` when it is refused.

    An image keeps its format and loses what is not the picture: it is turned
    upright, shrunk to ``DLUX_ASSET_MAX_IMAGE_EDGE`` and stripped of the place, the
    camera and other hidden data. A font or an installer is only checked. A form
    calls this while it validates, so a picture that cannot be read is a field error.
    """
    return _checked_and_cleaned(upload, kind)[0]


def _asset_title(upload, title=''):
    resolved = str(title or '').strip()
    if resolved:
        return resolved[:150]
    return (Path(str(getattr(upload, 'name', '') or '')).stem or 'Asset')[:150]


def create_managed_asset(upload, *, kind, user=None, title='', namespace=''):
    """Store an upload as a ``ManagedAsset``, reusing an identical one.

    De-duplication is keyed on ``(namespace, checksum)``, never on the checksum
    alone. Matching globally would hand one pool's row — title and all — to a
    caller who uploaded the same bytes into another, which turns the storage
    saving into a way of learning what is in a pool you cannot see. The checksum
    is that of the stored file, so an image is cleaned before it is looked up.
    """
    from .models.assets import default_namespace_for_kind

    upload, metadata = _checked_and_cleaned(upload, kind)
    namespace = str(namespace or '') or default_namespace_for_kind(kind)
    Asset = apps.get_model('dlux', 'ManagedAsset')
    existing = Asset.objects.filter(
        kind=kind,
        namespace=namespace,
        checksum=metadata['checksum'],
        is_active=True,
    ).first()
    if existing:
        return existing, False

    asset = Asset(
        title=_asset_title(upload, title),
        kind=kind,
        namespace=namespace,
        file=upload,
        created_by=user if getattr(user, 'is_authenticated', False) else None,
        **metadata,
    )
    asset.full_clean(exclude=('slug',))
    asset.save()
    return asset, True


def adopt_stored_asset(field_file, *, user=None, title='', namespace=''):
    """Bring a file already on disk into the library, in place.

    This is the migration path off a plain ``ImageField``: the bytes are not
    copied, the existing stored name becomes the asset's file, and the record
    starts pointing at the asset instead. A stored file is never rewritten, so
    this one keeps what it holds.
    """
    stored_name = str(getattr(field_file, 'name', '') or '').strip()
    storage = getattr(field_file, 'storage', None)
    return adopt_storage_asset(stored_name, storage=storage, user=user, title=title, namespace=namespace)


def adopt_storage_asset(stored_name, *, storage=None, user=None, title='', namespace=''):
    stored_name = str(stored_name or '').strip()
    normalized_parts = Path(stored_name).parts
    if not stored_name or Path(stored_name).is_absolute() or '..' in normalized_parts:
        return None
    storage = storage or default_storage
    try:
        if not storage.exists(stored_name):
            return None
        with storage.open(stored_name, 'rb') as stored:
            wrapped = File(stored, name=Path(stored_name).name)
            metadata = validate_asset_upload(wrapped, 'image')
    except (OSError, ValidationError):
        return None

    from .models.assets import default_namespace_for_kind

    namespace = str(namespace or '') or default_namespace_for_kind('image')
    Asset = apps.get_model('dlux', 'ManagedAsset')
    existing = Asset.objects.filter(
        kind='image', namespace=namespace, checksum=metadata['checksum'], is_active=True,
    ).first()
    if existing:
        return existing
    asset = Asset(
        title=_asset_title(Path(stored_name), title),
        kind='image',
        namespace=namespace,
        file=stored_name,
        created_by=user if getattr(user, 'is_authenticated', False) else None,
        **metadata,
    )
    asset.full_clean(exclude=('slug',))
    asset.save()
    return asset


def register_managed_font(asset, *, slug, family, label='', weight=400, style='normal', user=None):
    normalized_slug = str(slug or '').strip().lower()
    normalized_family = str(family or '').strip()
    normalized_label = str(label or normalized_family).strip()
    if not FONT_SLUG_RE.fullmatch(normalized_slug):
        raise ValidationError("Font slug must start with a letter and use lowercase letters, numbers, underscores, or hyphens.")
    if not FONT_FAMILY_RE.fullmatch(normalized_family):
        raise ValidationError("Enter a valid CSS font family name.")
    if not normalized_label or len(normalized_label) > 100:
        raise ValidationError("Enter a font label up to 100 characters.")
    if asset.kind != 'font':
        raise ValidationError("Font variants must reference a WOFF2 font asset.")
    try:
        normalized_weight = int(weight)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Font weight must be between 100 and 900.") from exc
    if normalized_weight not in range(100, 901, 100):
        raise ValidationError("Font weight must be between 100 and 900 in steps of 100.")
    if style not in {'normal', 'italic'}:
        raise ValidationError("Unsupported font style.")

    FontFamily = apps.get_model('dlux', 'ManagedFontFamily')
    FontVariant = apps.get_model('dlux', 'ManagedFontVariant')
    with transaction.atomic():
        font, created = FontFamily.objects.get_or_create(
            slug=normalized_slug,
            defaults={
                'family': normalized_family,
                'label': normalized_label,
                'created_by': user if getattr(user, 'is_authenticated', False) else None,
            },
        )
        if not created and font.family != normalized_family:
            raise ValidationError("That font slug is already registered to another family.")
        if not font.is_active:
            font.is_active = True
        if font.label != normalized_label:
            font.label = normalized_label
        font.save(update_fields=['label', 'is_active'])
        variant, _ = FontVariant.objects.update_or_create(
            font=font,
            weight=normalized_weight,
            style=style,
            defaults={'asset': asset},
        )

        SystemSettings = apps.get_model('dlux', 'SystemSettings')
        system_settings = SystemSettings.load()
        allowed_fonts = list(system_settings.allowed_fonts or [])
        if normalized_slug not in allowed_fonts:
            allowed_fonts.append(normalized_slug)
            system_settings.allowed_fonts = allowed_fonts
            system_settings.save(update_fields=['typography_config'])
    return font, variant


def _asset_relations():
    """`(model, field name)` for every relation that can point at a managed asset.

    Every relation to `ManagedAsset` counts: plain foreign keys (the branding
    fields, font variants, ScanLink releases), one-to-ones, many-to-manys and
    hidden ones. `ManagedAssetField` sets `related_name='+'`, so a walk that skips
    hidden relations misses exactly the fields projects declare. Callers read rows
    through `_base_manager`: a default manager may hide soft-deleted or
    out-of-scope records, and a trashed record can still be restored.
    """
    from django.db.models import ForeignObjectRel

    Asset = apps.get_model('dlux', 'ManagedAsset')
    for relation in Asset._meta.get_fields(include_hidden=True):
        if not isinstance(relation, ForeignObjectRel):
            continue
        model = relation.related_model
        if model._meta.auto_created:
            # An implicit many-to-many table; its ManyToManyRel is read instead.
            continue
        yield model, relation.field.name


def collect_asset_usages(asset):
    """What points at `asset`, as `{verbose name plural: [up to 20 rows]}`.

    Reads the same relations as `referenced_asset_ids`, so a card shows "in use"
    exactly when clean-up would keep it. A relation that cannot be read is listed
    with no rows, which still counts as in use and keeps Delete disabled.
    """
    usages = {}
    for model, name in _asset_relations():
        label = str(model._meta.verbose_name_plural)
        rows = usages.get(label, {})
        try:
            with transaction.atomic():
                for row in model._base_manager.filter(**{f'{name}__pk': asset.pk}).distinct()[:20]:
                    rows.setdefault(row.pk, str(row))
        except Exception:
            usages[label] = rows
            continue
        if rows:
            usages[label] = rows
    return {label: list(rows.values())[:20] for label, rows in usages.items()}


def referenced_asset_ids():
    """Ids of every managed asset some row points at, through any relation.

    A relation that cannot be read raises `RuntimeError` instead of counting as
    empty, so a caller about to delete refuses rather than widening its set.
    """
    referenced = set()
    for model, name in _asset_relations():
        try:
            values = (
                model._base_manager
                .filter(**{f'{name}__isnull': False})
                .values_list(f'{name}__pk', flat=True)
                .distinct()
            )
            referenced.update(value for value in values if value is not None)
        except Exception as exc:
            raise RuntimeError(
                f"Could not read {model._meta.label}.{name}; refusing to treat its assets as unused: {exc}"
            ) from exc
    return referenced


#: How long an asset is left alone regardless of whether anything points at it.
#:
#: Instant upload registers the asset the moment a file is chosen — before the
#: form that will reference it has been saved. Pruning without a grace period
#: would delete the picture out of somebody's half-finished record.
ASSET_PRUNE_MIN_AGE_HOURS = 24


def prunable_assets(kind=None, *, min_age_hours=ASSET_PRUNE_MIN_AGE_HOURS, namespaces=None):
    """Assets nothing references and that are old enough to be safe to remove.

    References come from `referenced_asset_ids`, the relations each card's usage
    report reads, so this is the set whose Delete is enabled. Raises
    `RuntimeError` when a relation cannot be read.
    """
    from datetime import timedelta

    from django.utils import timezone

    Asset = apps.get_model('dlux', 'ManagedAsset')
    queryset = Asset.objects.all()
    if kind:
        queryset = queryset.filter(kind=kind)
    if namespaces:
        queryset = queryset.filter(namespace__in=list(namespaces))
    if min_age_hours:
        queryset = queryset.filter(created_at__lte=timezone.now() - timedelta(hours=min_age_hours))
    referenced = referenced_asset_ids()
    return [asset for asset in queryset.order_by('title', 'pk') if asset.pk not in referenced]
