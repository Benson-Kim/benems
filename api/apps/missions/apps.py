from django.apps import AppConfig


class MissionsConfig(AppConfig):
    name = "apps.missions"
    label = "missions"

    def ready(self) -> None:
        from apps.missions import personal_data  # noqa: F401
