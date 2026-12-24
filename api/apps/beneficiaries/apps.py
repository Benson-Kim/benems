from django.apps import AppConfig


class BeneficiariesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.beneficiaries"
    label = "beneficiaries"
    verbose_name = "Beneficiaries"

    def ready(self) -> None:
        from apps.beneficiaries.personal_columns import register

        register()
