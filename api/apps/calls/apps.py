from django.apps import AppConfig


class CallsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.calls"
    label = "calls"
    verbose_name = "Calls"

    def ready(self) -> None:
        from apps.calls import personal_data  # noqa: F401
        from apps.calls.services import settling
        from apps.calls.services.recording import finish_recordings
        from apps.filestore.worker import register_chore
        from apps.messaging.services.chat.removals import register_leaver_watch
        from apps.platform.services.live_signals import Signal, react

        react(Signal.ACCESS_CHANGED, settling.on_access_changed)
        register_leaver_watch(settling.on_room_left)
        register_chore("call recordings", finish_recordings)
