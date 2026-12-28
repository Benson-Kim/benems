from __future__ import annotations

from apps.platform.services.personal_data import PersonalData, registry

_ABOUT_GROUPS = "Describes groups, and hides every group small enough to point at someone"

registry.declare(
    PersonalData(
        "publications.PublicationSnapshot",
        keep={name: _ABOUT_GROUPS for name in ("source", "title", "coverage", "definition_version", "figures")},
    ),
    PersonalData(
        "publications.SnapshotCohort",
        keep={
            "members": "Keyed digests; without them later figures could reveal a small group",
            "joins_digest": "One digest of every join there was, not about anyone",
        },
    ),
    PersonalData("publications.MembershipKey", keep={"sealed_key": "An encrypted key, not about anyone"}),
)
