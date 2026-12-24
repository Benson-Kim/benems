from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.documents"
    label = "documents"
    verbose_name = "Documents"

    def ready(self) -> None:
        from apps.documents.models import Document
        from apps.documents.services.processing import process_next, remove_expired
        from apps.filestore.worker import register

        register("documents", Document, process_next, remove_expired)
