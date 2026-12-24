from django.apps import AppConfig


class ExportsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.exports"
    label = "exports"
    verbose_name = "Exports"

    def ready(self) -> None:
        from apps.exports.models import Export
        from apps.exports.services.generation import process_next, remove_expired
        from apps.filestore.worker import register

        register("exports", Export, process_next, remove_expired)
