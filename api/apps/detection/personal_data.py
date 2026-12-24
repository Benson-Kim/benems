from __future__ import annotations

from apps.platform.services.personal_data import PersonalData, registry

_CODES = "Holds codes and identifiers only"

registry.declare(
    PersonalData("detection.TrapRecord", keep={"digest": "A keyed digest", "placement": "Names a place, not a person"}),
    PersonalData("detection.TrapHit", keep={"session_key_hash": "A one-way digest", "request_id": _CODES}),
    PersonalData(
        "detection.AuditSeal",
        keep={"last_event_hash": _CODES, "manifest_sha256": _CODES, "envelope": "Hashes and a signature"},
    ),
)
