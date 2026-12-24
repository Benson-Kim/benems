from django.apps import AppConfig


class PublicationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.publications"
    label = "publications"
    verbose_name = "Public figures"

    def ready(self) -> None:
        from apps.exports.domain.datasets import register_dataset
        from apps.filestore.worker import register_chore
        from apps.platform.services.sealed_values import register_sealed_store
        from apps.publications.services.dataset import PublicCounts
        from apps.publications.services.membership import reseal_membership_key
        from apps.publications.services.snapshots import remove_lapsed

        register_dataset(PublicCounts())
        register_chore("publications", remove_lapsed)
        register_sealed_store("publications", reseal_membership_key)
