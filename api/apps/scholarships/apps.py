from django.apps import AppConfig


class ScholarshipsConfig(AppConfig):
    name = "apps.scholarships"
    label = "scholarships"

    def ready(self) -> None:
        from apps.scholarships.adapters.graduate_directory import ScopeGraduateDirectory, register_graduate_directory
        from apps.scholarships.adapters.policy_gate import SettingsPolicyGate, register_policy_gate

        register_graduate_directory(ScopeGraduateDirectory())
        register_policy_gate(SettingsPolicyGate())
