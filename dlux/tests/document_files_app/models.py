"""Fixture models: a document, a project-owned legacy history table, and rows that hang on a linked device."""

from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.db import models

from dlux.models import ScopedModel, original_picture_upload_to


class Paper(ScopedModel):
    title = models.CharField(max_length=100)
    pdf_file = models.FileField(upload_to='papers/', blank=True)
    attachment = models.FileField(upload_to='papers/', blank=True)

    class Meta:
        app_label = 'document_files_app'

    def __str__(self):
        return self.title


class LegacyFileVersion(ScopedModel):
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    document = GenericForeignKey('content_type', 'object_id')
    document_model = models.CharField(max_length=64)
    field_name = models.CharField(max_length=64, default='pdf_file')
    version_number = models.PositiveIntegerField()
    action_type = models.CharField(max_length=32, default='replace')
    archived_file = models.FileField(upload_to='legacy/', max_length=500)
    active_name_before = models.CharField(max_length=500, blank=True)
    active_name_after = models.CharField(max_length=500, blank=True)
    page_count = models.PositiveIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        app_label = 'document_files_app'


class LegacyFileText(ScopedModel):
    """Shaped like Archive's `documents.DocumentOCR`, the source `dlux_adopt_ocr_text` copies from."""
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    document = GenericForeignKey('content_type', 'object_id')
    document_model = models.CharField(max_length=64)
    field_name = models.CharField(max_length=64, default='pdf_file')
    file_name = models.CharField(max_length=500, blank=True)
    file_sha256 = models.CharField(max_length=64)
    is_current = models.BooleanField(default=True)
    status = models.CharField(max_length=16, default='pending')
    source = models.CharField(max_length=16, default='auto')
    engine = models.CharField(max_length=64, blank=True)
    engine_version = models.CharField(max_length=64, blank=True)
    model_version = models.CharField(max_length=64, blank=True)
    markdown = models.TextField(blank=True)
    text = models.TextField(blank=True)
    pages = models.JSONField(default=list, blank=True)
    page_count = models.PositiveIntegerField(default=0)
    mean_confidence = models.FloatField(null=True, blank=True)
    timings = models.JSONField(default=dict, blank=True)
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = 'document_files_app'


class PushAddress(models.Model):
    """Where a linked device hears from the site: nothing without the device."""
    dlux_logged = False

    device = models.ForeignKey('dlux.LinkedDevice', on_delete=models.CASCADE, related_name='+')
    address = models.CharField(max_length=100)
    groups = models.ManyToManyField('auth.Group', related_name='+')

    class Meta:
        app_label = 'document_files_app'


class DeviceVisit(models.Model):
    """What a device was used for: the record it is about knows it the other way round."""
    device = models.ForeignKey('dlux.LinkedDevice', on_delete=models.CASCADE, related_name='+')
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    record = GenericForeignKey('content_type', 'object_id')

    class Meta:
        app_label = 'document_files_app'


class VisitedPlace(models.Model):
    name = models.CharField(max_length=100)
    visits = GenericRelation(DeviceVisit)

    class Meta:
        app_label = 'document_files_app'


class Portrait(ScopedModel):
    """A picture field that keeps the raw upload beside it, and a file field that takes pictures or other files."""
    name = models.CharField(max_length=100)
    photo = models.ImageField(upload_to='portraits/', blank=True)
    photo_original = models.FileField(upload_to=original_picture_upload_to, blank=True)
    public_copy = models.FileField(upload_to='portraits/', blank=True)
    paper = models.FileField(upload_to='portraits/', blank=True)

    class Meta:
        app_label = 'document_files_app'

    def __str__(self):
        return self.name


class PushTopic(models.Model):
    push_address = models.ForeignKey(PushAddress, on_delete=models.CASCADE, related_name='topics')
    name = models.CharField(max_length=100)

    class Meta:
        app_label = 'document_files_app'


class Ware(models.Model):
    """Some of its fields need the change permission to be seen."""
    dlux_field_permissions = {
        'cost': 'document_files_app.change_ware',
        'margin': ('document_files_app.change_ware', 'is_superuser'),
        'supplier_note': 'document_files_app.change_ware',
        'grade': 'document_files_app.change_ware',
        'contract': 'document_files_app.change_ware',
    }

    name = models.CharField(max_length=50)
    price = models.IntegerField(default=0)
    cost = models.IntegerField(default=0)
    margin = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    supplier_note = models.CharField(max_length=100, blank=True)
    grade = models.CharField(max_length=10, blank=True, choices=[('a', 'Grade A'), ('b', 'Grade B')])
    contract = models.FileField(upload_to='wares/', blank=True)

    class Meta:
        app_label = 'document_files_app'

    def __str__(self):
        return self.name


class Shelf(models.Model):
    """A section whose linked rows and owner need a permission, like its unique code."""
    dlux_field_permissions = {'labels': 'is_superuser', 'code': 'is_superuser', 'best_ware': 'is_superuser'}
    is_section = True

    name = models.CharField(max_length=50)
    code = models.CharField(max_length=10, default='main')
    labels = models.ManyToManyField('ShelfLabel', blank=True)
    best_ware = models.ForeignKey(Ware, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        app_label = 'document_files_app'
        unique_together = [('name', 'code')]

    def __str__(self):
        return self.name


class ShelfLabel(models.Model):
    name = models.CharField(max_length=50)

    class Meta:
        app_label = 'document_files_app'

    def __str__(self):
        return self.name


class WareLine(models.Model):
    """Shows its ware to everybody; what the ware hides needs the ware's permission here too."""
    label = models.CharField(max_length=50)
    ware = models.ForeignKey(Ware, on_delete=models.CASCADE, related_name='lines')

    class Meta:
        app_label = 'document_files_app'

    def __str__(self):
        return self.label
