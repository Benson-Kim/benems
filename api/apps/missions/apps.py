from django.apps import AppConfig


class MissionsConfig(AppConfig):
    name = "apps.missions"
    label = "missions"

    def ready(self) -> None:
        from apps.finance.adapters import Gateways, register_event_gateway
        from apps.missions import personal_data  # noqa: F401
        from apps.missions.event_gateway import ProgrammeEventGateway

        register_event_gateway(ProgrammeEventGateway(registered=Gateways.events))
