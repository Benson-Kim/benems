from __future__ import annotations

from apps.platform.services.personal_data import PersonalData, registry

_PLACE = "Describes a school, not a person"

registry.declare(
    PersonalData(
        "schools.School",
        keep={name: _PLACE for name in ("code", "name", "county", "school_type", "archive_reason")},
    )
)
