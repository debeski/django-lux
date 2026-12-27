from django.apps import AppConfig


class StudioConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'projects.studio'
    label = 'studio'

    def ready(self):
        from dlux.files.registry import register_document_file

        from .models import Contract

        register_document_file(Contract, 'pdf_file')
