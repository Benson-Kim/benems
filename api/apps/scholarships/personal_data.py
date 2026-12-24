"""Nothing here is erased. The database refuses any change to a finished case or to its history, because who
recommended and decided what, and why, has to stay provable. People are named here by id only, except where someone
types a name into a note. So erasing an account leaves its notes about cases, and a graduate must not become
erasable before their notes can be.
"""

from __future__ import annotations

from apps.platform.services.personal_data import PersonalData, registry

_CODES = "Holds codes and identifiers only"
_PROGRAMME = "Describes the programme, not a person"
_DATES = "Fixes when the award or application counted"
_CASE = "Part of the case that was judged; a finished case never changes"
_HISTORY = "Append-only record of why a case or award went the way it did"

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
            "course_label": _CASE,
            "received_on": _DATES,
            "provenance_ref": _CODES,
            "withdrawal_reason": _CASE,
        },
    ),
    PersonalData("scholarships.ScholarshipRevision", keep={"course_label_snapshot": _HISTORY, "summary": _HISTORY}),
    PersonalData("scholarships.ApplicationChecklistItem", keep={"item_key": _PROGRAMME, "evidence_ref": _CODES}),
    PersonalData("scholarships.ScholarshipConflict", keep={"reason": _HISTORY}),
    PersonalData("scholarships.ReviewAssignment", keep={"conflict_reason": _HISTORY, "removal_reason": _HISTORY}),
    PersonalData("scholarships.ScholarshipReview", keep={"rationale": _HISTORY}),
    PersonalData(
        "scholarships.ScholarshipDecision", keep={"decided_on": _DATES, "provenance_ref": _CODES, "reason": _HISTORY}
    ),
    PersonalData("scholarships.ScholarshipAward", keep={"starts_on": _DATES, "ends_on": _DATES, "conditions": _CASE}),
    PersonalData("scholarships.AwardTransition", keep={"reason": _HISTORY}),
)
