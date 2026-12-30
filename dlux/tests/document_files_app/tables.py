"""A table that only a function view shows, as projects write them."""
from dlux.tables import DluxTable
from dlux.tests.document_files_app.models import Portrait, Volume


class VolumeTable(DluxTable):
    class Meta(DluxTable.Meta):
        model = Volume
        fields = ('title', 'number', 'published', 'press', 'worth')


class PortraitTable(DluxTable):
    """Its records have three file fields, beside the one that keeps the original of a picture."""
    class Meta(DluxTable.Meta):
        model = Portrait
        fields = ('name',)
