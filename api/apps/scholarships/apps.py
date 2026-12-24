from django.apps import AppConfig


class ScholarshipsConfig(AppConfig):
    name = "apps.scholarships"
    label = "scholarships"

    def ready(self) -> None:
        from apps.identity.domain.roles import ScopeType
        from apps.identity.services.scopes import register_record_finder
        from apps.scholarships.adapters.graduate_directory import (
            BeneficiaryDirectory,
            graduate_scope,
            register_graduate_directory,
        )
        from apps.scholarships.adapters.policy_gate import SettingsPolicyGate, register_policy_gate

        register_graduate_directory(BeneficiaryDirectory())
        register_record_finder(ScopeType.GRADUATE, graduate_scope)
        register_policy_gate(SettingsPolicyGate())
