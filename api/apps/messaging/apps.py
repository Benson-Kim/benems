from django.apps import AppConfig


class MessagingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.messaging"
    label = "messaging"
    verbose_name = "Messaging"

    def ready(self) -> None:
        from apps.beneficiaries.services.merge_steps import register_merge_step
        from apps.messaging.personal_columns import register
        from apps.messaging.services.threads import move_threads

        register()
        register_merge_step("message_threads", move_threads)
