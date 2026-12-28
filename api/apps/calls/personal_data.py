from __future__ import annotations

import uuid

from django.db.models import QuerySet

from apps.beneficiaries.personal_data import named_by_id_alone
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.calls.models import SUBJECT, CallParticipant, CallSession
from apps.donors.personal_data import DONOR_PARTNER
from apps.identity.domain.roles import ScopeType
from apps.platform.services.personal_data import PersonalData, Subject, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

_CODES = "Fixed codes and random names"
_DIGEST = "A one-way digest"


def _load_call(call_id: uuid.UUID) -> Subject | None:
    with rls_transaction(SYSTEM_CONTEXT):
        return Subject(SUBJECT, call_id) if CallSession.objects.filter(pk=call_id).exists() else None


def _calls_with_donor(subject: Subject) -> QuerySet[CallSession]:
    return CallSession.objects.filter(
        chat_room__scope_type=ScopeType.DONOR_PARTNER.value, chat_room__scope_id=subject.subject_id
    )


def _calls_of_account(user_id: uuid.UUID) -> frozenset[uuid.UUID]:
    """The calls someone took part in, so that a hold on one is never shown to them."""
    with rls_transaction(SYSTEM_CONTEXT):
        return frozenset(CallParticipant.objects.filter(user=user_id).values_list("call_id", flat=True))


named_by_id_alone(CallSession, by="chat_room__beneficiary")
registry.subject_kind(SUBJECT, _load_call, ids_of_account=_calls_of_account)
registry.declare(
    PersonalData(
        "calls.CallSession",
        rows={
            SUBJECT_KIND: lambda subject: CallSession.objects.filter(chat_room__beneficiary=subject.subject_id),
            SUBJECT: lambda subject: CallSession.objects.filter(pk=subject.subject_id),
            DONOR_PARTNER: _calls_with_donor,
        },
        erase={"sealed_topic": ""},
        keep={
            "media_room_name": _CODES,
            "recording_job_id": _CODES,
            "recording_storage_key": "A random name; the recording itself goes once its time to be kept is over",
            "recording_sha256": _DIGEST,
        },
    ),
    PersonalData(
        "calls.CallParticipant",
        rows={"user": lambda subject: CallParticipant.objects.filter(user=subject.subject_id)},
        erase={"ip_hash": ""},
        keep={"media_session": _CODES, "ended_media_session": _CODES},
    ),
    PersonalData("calls.JoinTokenIssue", keep={"token_jti_sha256": _DIGEST, "grants_code": _CODES}),
    PersonalData("calls.RecordingConsent", keep={"policy_version_code": _CODES, "client_attestation_sha256": _DIGEST}),
    PersonalData(
        "calls.WebhookReceipt",
        keep={"webhook_id": _CODES, "event_type_code": _CODES, "room_sid_sha256": _DIGEST, "payload_sha256": _DIGEST},
    ),
)
