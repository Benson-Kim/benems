from django.apps import AppConfig


class MessagingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.messaging"
    label = "messaging"
    verbose_name = "Messaging"

    def ready(self) -> None:
        from apps.beneficiaries.services.merge_steps import register_merge_step
        from apps.messaging import personal_data  # noqa: F401
        from apps.messaging.services.threads import move_threads

        register_merge_step("message_threads", move_threads)

        from apps.messaging.services.chat.reports import cases_about
        from apps.retention.services.case_holds import register_cases

        register_cases(cases_about)

        from apps.filestore.worker import register
        from apps.messaging.models import ChatReportEvidence, SafeguardingReferralRequest
        from apps.messaging.services.chat import evidence, referrals

        register("chat evidence", ChatReportEvidence, evidence.process_next)
        register("chat referrals", SafeguardingReferralRequest, referrals.process_next)
