"""What is kept about a scholarship case when a person is erased: who acted, when, and with what outcome.

Everything written about the graduate is sealed under their own key, because the database refuses any change to a
finished case. Their erasure destroys the key, also for a case opened under a duplicate record.
"""

from __future__ import annotations

from apps.beneficiaries.personal_data import SEALED, named_by_id_alone
from apps.platform.services.personal_data import PersonalData, registry
from apps.scholarships.models import (
    EligibilityContestRequest,
    ReviewAssignment,
    ScholarshipApplication,
    ScholarshipAward,
)

_CODES = "Holds codes and identifiers only"
_PROGRAMME = "Describes the programme, not a person"
_DATES = "Fixes when the award or application counted"
_RULES = "Says what the programme asks of every applicant"

named_by_id_alone(ScholarshipApplication)
named_by_id_alone(ReviewAssignment, ScholarshipAward, EligibilityContestRequest, by="application__beneficiary")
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
        "scholarships.RubricVersion",
        keep={
            "gates_ast_json": _RULES,
            "parameters_json": _RULES,
            "tie_breakers_json": _RULES,
            "contributor_user_ids": _CODES,
            "rules_sha256": _CODES,
            "dpia_reference_code": _CODES,
        },
    ),
    PersonalData(
        "scholarships.RubricAmendmentRequest",
        keep={
            "board_justification": "Says why the programme changed its rules",
            "dpia_reference_code": _CODES,
            "proposed_gates_ast_json": _RULES,
            "proposed_parameters_json": _RULES,
            "impact_summary_json": "Counts groups of five or more people",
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
    PersonalData(
        "scholarships.BeneficiaryFactAttestation",
        keep={
            "fact_key": _CODES,
            "coded_value_json": "Empty: the database checks the value and drops it",
            "sealed_value": SEALED,
            "source_answers_sha256": "Covers a number sealed with the note",
            "effective_on": _DATES,
            "sealed_evidence_note": SEALED,
            "sealed_source_ref": SEALED,
            "sealed_answers_nonce": SEALED,
        },
    ),
    PersonalData(
        "scholarships.ApplicationFactSnapshot",
        keep={
            "sealed_inputs_token": SEALED,
            "inputs_commitment_sha256": "Covers a number sealed with the facts",
        },
    ),
    PersonalData("scholarships.EligibilityEvaluation", keep={"sealed_details": SEALED}),
    PersonalData(
        "scholarships.EligibilityContestRequest",
        keep={
            "sealed_reasons": SEALED,
            "sealed_applicant_statement": SEALED,
            "sealed_resolution_note": SEALED,
            "due_on": _DATES,
        },
    ),
)
