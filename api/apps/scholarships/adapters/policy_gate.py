"""Whether decisions may be recorded, from the server's settings."""

from __future__ import annotations

from django.conf import settings

from apps.scholarships.domain.ports import PolicyGatePort


class SettingsPolicyGate:
    def decisions_enabled(self) -> bool:
        return bool(settings.SCHOLARSHIP_DECISIONS_ENABLED)


_gate: PolicyGatePort | None = None


def register_policy_gate(gate: PolicyGatePort) -> PolicyGatePort | None:
    """Install ``gate`` and return the one it replaced."""
    global _gate
    previous, _gate = _gate, gate
    return previous


def policy_gate() -> PolicyGatePort:
    if _gate is None:
        raise RuntimeError("No policy gate is registered.")
    return _gate
