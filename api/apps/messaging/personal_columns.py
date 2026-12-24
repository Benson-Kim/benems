"""The personal data this app keeps."""

from __future__ import annotations

from apps.beneficiaries.services.personal_data import Sensitivity, register_personal_columns
from apps.messaging.models import MessageThread, ThreadMessage


def register() -> None:
    register_personal_columns(MessageThread, {"subject": Sensitivity.SENSITIVE})
    register_personal_columns(ThreadMessage, {"body": Sensitivity.SENSITIVE}, append_only=True, sealed=("body",))
