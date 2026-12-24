from django.apps import AppConfig


class DetectionConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.detection"
    label = "detection"
    verbose_name = "Detection"

    def ready(self) -> None:
        from apps.detection import checks  # noqa: F401
        from apps.detection.services.read_budget import guard_reads
        from apps.platform.services.sensitive_reads import register_sensitive_read_guard

        register_sensitive_read_guard(guard_reads)
