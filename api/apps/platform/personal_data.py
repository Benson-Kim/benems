from __future__ import annotations

from apps.platform.models import IdempotencyRecord, OutboxMessage, RestoreTombstone
from apps.platform.services.personal_data import ANY_KIND, PersonalData, mentioning, registry

_CODES = "Holds codes and identifiers only"
_CHAIN = "Append-only chain; holds ids, codes and counts, never names or contact details"

registry.declare(
    PersonalData(
        "platform.AuditEvent",
        keep={
            name: _CHAIN
            for name in (
                "actor_role",
                "action",
                "resource_type",
                "resource_id",
                "policy_id",
                "request_id",
                "ip_hash",
                "metadata",
                "prev_hash",
                "event_hash",
            )
        },
    ),
    # Matched by who asked as well, since a reply repeats what they typed.
    # The record itself stays, so a late retry is still recognised instead of running a second time.
    PersonalData(
        "platform.IdempotencyRecord",
        rows={ANY_KIND: mentioning(IdempotencyRecord, "actor_id", "path", "response_body")},
        # What a short request said can be guessed from its digest.
        erase={"response_body": lambda record: {"erased": True}, "request_hash": ""},
        keep={"key": _CODES, "method": _CODES, "path": _CODES, "etag": _CODES},
    ),
    PersonalData(
        "platform.OutboxMessage",
        rows={ANY_KIND: mentioning(OutboxMessage, "payload")},
        # Without its recipient a waiting message can never be sent, so it must not stay pending.
        erase={
            "payload": lambda message: {"erased": True},
            "status": lambda message: (
                OutboxMessage.Status.FAILED if message.status == OutboxMessage.Status.PENDING else message.status
            ),
        },
        keep={"event_type": _CODES},
    ),
    PersonalData("platform.RateLimitBucket", keep={"bucket_key": "A one-way digest"}),
    PersonalData(
        "platform.RestoreTombstone",
        rows={ANY_KIND: mentioning(RestoreTombstone, "target_id")},
        erase={"reason": ""},
        keep={"target_kind": _CODES, "details": "Record ids and one-way digests"},
    ),
)
