from django.apps import AppConfig


class BeneficiariesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.beneficiaries"
    label = "beneficiaries"
    verbose_name = "Beneficiaries"

    def ready(self) -> None:
        from apps.beneficiaries import personal_data  # noqa: F401
        from apps.beneficiaries.services.joined_records import joined_records
        from apps.beneficiaries.services.majority_transition import await_consent_of_invitee, why_no_guardian
        from apps.identity.services.invitations import register_accepted_step
        from apps.identity.services.place_rules import register_closed_role
        from apps.publications.services.membership import recognize_joined

        recognize_joined("beneficiaries", joined_records)
        register_accepted_step(await_consent_of_invitee)
        register_closed_role("guardian_of_an_adult", why_no_guardian)
