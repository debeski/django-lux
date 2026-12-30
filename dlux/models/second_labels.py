"""The text of a short field in the site's other languages, for the records of every model."""

from django.contrib.contenttypes.models import ContentType
from django.db import models


class SecondLabel(models.Model):
    """One field of one record in one more language.

    Read and written through ``dlux.second_labels`` alone, which asks who may see the field.
    The original stays in the record. ``original_digest`` says for which original the text was
    written: beside another one it is kept and not shown.
    """

    dlux_report = False
    dlux_seed = False
    dlux_notify = False
    dlux_reset = False

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, db_constraint=False, related_name='+')
    object_id = models.CharField(max_length=255)
    field_name = models.CharField(max_length=100)
    language = models.CharField(max_length=16)
    # Empty where a person took the text out: nothing is added there by itself.
    text = models.CharField(max_length=1000, blank=True)
    original_digest = models.CharField(max_length=40)
    original_language = models.CharField(max_length=16, blank=True)
    by_person = models.BooleanField(default=True, db_default=True)
    # For the search alone, which cannot work out a digest. A page compares the digest itself.
    outdated = models.BooleanField(default=False, db_default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=['content_type', 'object_id', 'field_name', 'language'], name='dlux_second_label_unique'),
        ]
        indexes = [
            models.Index(fields=['content_type', 'field_name', 'language', 'original_digest', '-id'], name='dlux_second_label_same_idx'),
        ]

    def __str__(self):
        return f'{self.field_name} ({self.language}) #{self.object_id}'
