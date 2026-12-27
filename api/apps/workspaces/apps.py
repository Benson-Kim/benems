from django.apps import AppConfig


class WorkspacesConfig(AppConfig):
    name = "apps.workspaces"
    label = "workspaces"

    def ready(self) -> None:
        from apps.beneficiaries.services.merge_steps import move, register_merge_step
        from apps.identity.services.place_rules import register_hidden_places
        from apps.workspaces import personal_data  # noqa: F401
        from apps.workspaces.models import BeneficiaryContactLoad
        from apps.workspaces.services.access import hidden_committees

        register_hidden_places("safeguarding_committees", hidden_committees)
        register_merge_step(
            "committee_contacts",
            lambda source, target: move(BeneficiaryContactLoad.objects.filter(beneficiary=source), target),
        )
