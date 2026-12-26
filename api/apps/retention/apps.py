from django.apps import AppConfig
from django.utils.module_loading import autodiscover_modules


class RetentionConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.retention"
    label = "retention"
    verbose_name = "Retention"

    def ready(self) -> None:
        autodiscover_modules("personal_data")

        from apps.filestore.holds import register_held_ids
        from apps.identity.services.restore import register_control_handler
        from apps.platform.models import RestoreTombstone
        from apps.platform.services.crypto import RESEALERS
        from apps.retention.services import erasure, legal_holds, purge, subject_keys

        controls = RestoreTombstone.ControlType
        register_control_handler(controls.SUBJECT_ERASED, erasure.replay_erasure)
        register_control_handler(controls.LEGAL_HOLD_PLACED, legal_holds.replay_hold)
        register_control_handler(controls.LEGAL_HOLD_RELEASED, legal_holds.replay_release)
        register_held_ids(purge.held_record_ids)
        RESEALERS["subject_keys"] = subject_keys.reseal_subject_keys
