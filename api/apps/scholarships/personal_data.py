"""What is kept about a scholarship case when a person is erased: who acted, when, and with what outcome.

Everything written about the graduate is sealed under their own key, because the database refuses any change to a
finished case. Their erasure destroys the key, also for a case opened under a duplicate record.
"""

from __future__ import annotations

from apps.beneficiaries.personal_data import SEALED, named_by_id_alone
from apps.platform.services.personal_data import PersonalData, registry
from apps.scholarships.models import ScholarshipApplication

_CODES = "Holds codes and identifiers only"
_PROGRAMME = "Describes the programme, not a person"
_DATES = "Fixes when the award or application counted"

named_by_id_alone(ScholarshipApplication)
registry.declare(
    PersonalData(
        "scholarships.ScholarshipCycle",
        keep={
            "programme_code": _CODES,
            "label": _PROGRAMME,
            "normalized_label": _PROGRAMME,
            "opens_on": _PROGRAMME,
            "closes_on": _PROGRAMME,
            "required_checklist_keys": _PROGRAMME,
        },
    ),
    PersonalData(
        "scholarships.ScholarshipApplication",
        keep={
            "reference_code": _CODES,
            "received_on": _DATES,
            "course_label": SEALED,
            "provenance_ref": SEALED,
            "withdrawal_reason": SEALED,
        },
    ),
    PersonalData("scholarships.ScholarshipRevision", keep={"course_label_snapshot": SEALED, "summary": SEALED}),
    PersonalData("scholarships.ApplicationChecklistItem", keep={"item_key": _PROGRAMME, "evidence_ref": SEALED}),
    PersonalData("scholarships.ScholarshipConflict", keep={"reason": SEALED}),
    PersonalData("scholarships.ReviewAssignment", keep={"conflict_reason": SEALED, "removal_reason": SEALED}),
    PersonalData("scholarships.ScholarshipReview", keep={"rationale": SEALED}),
    PersonalData(
        "scholarships.ScholarshipDecision", keep={"decided_on": _DATES, "provenance_ref": SEALED, "reason": SEALED}
    ),
    PersonalData("scholarships.ScholarshipAward", keep={"starts_on": _DATES, "ends_on": _DATES, "conditions": SEALED}),
    PersonalData("scholarships.AwardTransition", keep={"reason": SEALED}),
)
