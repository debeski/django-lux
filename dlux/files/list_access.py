"""Which files of a list's records a person may take along, asked for all records at once."""

from django.core.files.storage import FileSystemStorage, default_storage
from django.db.models import Q

from .specs import document_file_fields, file_field_names, get_document_file, listed_file_fields


def _reached(request, spec, keys):
    """The keys of the documents that ``spec`` lets ``request`` look up."""
    from ..views.sections import _scope_filtered_modal_queryset

    rows = spec.queryset(request, spec.model) if spec.queryset else _scope_filtered_modal_queryset(spec.model, request.user)
    return set(rows.filter(pk__in=keys).values_list('pk', flat=True))


def _in_media(storage):
    """Is ``storage`` the one that `/media/` serves from?"""
    if storage is default_storage:
        return True
    # A lazy storage passes on the class of what it stands for.
    return storage.__class__ is default_storage.__class__ and isinstance(storage, FileSystemStorage) \
        and storage.location == default_storage.location


class ListedFiles:
    """Asks for the files of ``records``, all of one model, as the pages of a single record do.

    A registered document file follows its own rules (scope, ``queryset``, ``can_access``, ``public``),
    and another file of such a document follows the document's ``view`` check. Any other file has to be
    one that `/media/` serves to the person: what it refuses has a view of its own, which asks what no
    list knows.
    """

    def __init__(self, request, model, records):
        self.request = request
        self.model = model
        self.specs = document_file_fields(model)
        keys = [record.pk for record in records]
        self.records = records
        self._refused = None
        self.reached = {spec.field_name: _reached(request, spec, keys) for spec in self.specs}

    def _document(self, spec, record, action):
        from .views import can_access

        return record.pk in self.reached[spec.field_name] and can_access(self.request, spec, record, action)

    def may_see(self, record):
        """Where the model has document files, the ``view`` check of one of them has to let the person in."""
        return not self.specs or any(self._document(one, record, 'view') for one in self.specs)

    def may_open(self, record, field_name):
        spec = get_document_file(self.model, field_name)
        if spec is not None:
            if spec.public and not getattr(record, 'deleted_at', None) and spec.public(record):
                return True
            return self._document(spec, record, 'download')
        return self.may_see(record) and _in_media(record._meta.get_field(field_name).storage) \
            and getattr(record, field_name).name not in self._refused_names()

    def _refused_names(self):
        """The names that `/media/` refuses, among the files of all records that are no document file."""
        if self._refused is None:
            from .media import refused_media

            others = set(file_field_names(self.model)) - {spec.field_name for spec in self.specs}
            others = [name for name in others if _in_media(self.model._meta.get_field(name).storage)]
            self._refused = refused_media(self.request, self.model, {
                getattr(record, name).name for record in self.records for name in others if getattr(record, name)})
        return self._refused


def example_names(request, model, rule):
    """What the files of the newest record that has some, and that ``request`` may see, would be called by ``rule``; None for the standard name."""
    from ..utils.authorization import hidden_fields
    from ..utils.file_names import FileNames, file_fields
    from ..utils.users import visible_rows

    named = [name for name in listed_file_fields(model) if name not in hidden_fields(request.user, model)]
    if not named:
        return []
    # Leaves out '' and NULL. A hidden field must not count: its files would fill the room for those that can be named.
    with_file = Q(*((f'{name}__gt', '') for name in named), _connector=Q.OR)
    records = list(visible_rows(request.user, model).filter(with_file).order_by('-pk')[:50])
    access = ListedFiles(request, model, records)
    for record in records:
        fields = file_fields(record, request.user)
        if fields and access.may_see(record):
            names = FileNames(request.user, {model: rule})
            return [names.give(record, field) for field in fields]
    return []
