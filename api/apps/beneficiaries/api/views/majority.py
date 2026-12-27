from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.beneficiaries.api import schemas as s
from apps.beneficiaries.domain.majority import REQUIRED_PURPOSES, ConsentPurpose, MajorityStatus
from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.services import majority_transition as transitions
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import disclose, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.platform.domain.errors import ValidationError
from apps.platform.http.etag import if_match

TAG = "majority-transitions"


def _case(view: transitions.CaseView) -> s.MajorityCaseResponse:
    row, person = view.case, view.beneficiary
    return s.MajorityCaseResponse(
        id=row.id,
        version=row.version,
        beneficiary_id=person.id,
        kh_code=person.kh_code,
        full_name=person.full_name,
        school_name=person.school.name,
        stage=BeneficiaryStage(person.stage),
        status=MajorityStatus(row.status),
        date_of_birth=person.date_of_birth,
        birth_year=person.birth_year,
        verified_by_id=row.verified_by_id,
        verified_at=row.verified_at,
        verification_note=row.verification_note,
        evidence_document_ref=row.evidence_document_ref,
        decision_note=row.decision_note,
        invitation_expires_at=view.invitation_expires_at,
        has_account=person.user_id is not None,
        completed_at=row.completed_at,
        guardian_grants_sunset=row.guardian_grants_sunset,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _respond(view: transitions.CaseView) -> JsonResponse:
    return versioned_response(_case(view), view.case.version)


def _read(request: HttpRequest, case_id: uuid.UUID, /, **_: object) -> JsonResponse:
    view = transitions.get_case(current_user(request), case_id, now=timezone.now())
    disclose(request, "beneficiary", [view.beneficiary.pk])
    return _respond(view)


@reads(
    Action.MAJORITY_VIEW,
    EndpointSpec(
        "listMajorityTransitions",
        "Beneficiaries who came of age, or whose age nobody confirmed, newest first.",
        TAG,
        s.MajorityCasePage,
        query=s.MajorityQuery,
    ),
)
def list_cases(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.MajorityQuery)
    page = transitions.list_cases(
        current_user(request), status=query.status, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    disclose(request, "beneficiary", [view.beneficiary.pk for view in page.items])
    return respond(s.MajorityCasePage(items=[_case(view) for view in page.items], next_cursor=page.next_cursor))


@reads(
    Action.MAJORITY_VIEW,
    EndpointSpec("getMajorityTransition", "One case.", TAG, s.MajorityCaseResponse, errors=(404,)),
    etag=True,
)
def get_case(request: HttpRequest, case_id: uuid.UUID) -> JsonResponse:
    return _read(request, case_id)


@writes(
    Action.MAJORITY_VERIFY,
    EndpointSpec(
        "verifyMajority",
        "Confirm from a document when the person was born, and that they are an adult.",
        TAG,
        s.MajorityCaseResponse,
        request=s.MajorityVerify,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
    step_up=True,
)
def verify(request: HttpRequest, case_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.MajorityVerify)
    evidence = transitions.AgeEvidence(
        document_ref=body.evidence_document_ref,
        note=body.note,
        date_of_birth=body.date_of_birth,
        birth_year=body.birth_year,
    )
    return _respond(
        transitions.verify_majority_eligibility(
            current_user(request), case_id, evidence, expected=if_match(request), now=timezone.now()
        )
    )


@writes(
    Action.MAJORITY_INVITE,
    EndpointSpec(
        "inviteNewAdult",
        "Open the portal to the person, by someone other than whoever confirmed the age.",
        TAG,
        s.MajorityCaseResponse,
        request=s.MajorityInvite,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
    step_up=True,
)
def invite(request: HttpRequest, case_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.MajorityInvite)
    return _respond(
        transitions.issue_majority_portal_invitation(
            current_user(request),
            case_id,
            email=body.email,
            reason=body.reason,
            expected=if_match(request),
            now=timezone.now(),
        )
    )


def _consent(own: transitions.OwnConsent) -> s.AdultConsentResponse:
    case = own.case
    return s.AdultConsentResponse(
        id=case.pk if case else None,
        status="not_asked" if case is None else "given" if case.completed_at else "waiting",
        policy_version=own.policy_version,
        questions=[
            s.ConsentQuestion(purpose=purpose, required=purpose in REQUIRED_PURPOSES) for purpose in ConsentPurpose
        ],
        completed_at=case.completed_at if case else None,
    )


def _read_own_consent(request: HttpRequest, _case_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return respond(_consent(transitions.own_consent(current_user(request), now=timezone.now())))


@reads(
    Action.PORTAL_ADULT_CONSENT,
    EndpointSpec("getAdultConsent", "What you are asked now that you are an adult.", TAG, s.AdultConsentResponse),
    sensitive=False,
)
def get_own_consent(request: HttpRequest) -> JsonResponse:
    return respond(_consent(transitions.own_consent(current_user(request), now=timezone.now())))


@writes(
    Action.PORTAL_ADULT_CONSENT,
    EndpointSpec(
        "giveAdultConsent",
        "Answer for yourself. It opens your record to you and ends your guardians' access.",
        TAG,
        s.AdultConsentResponse,
        status=201,
        request=s.AdultConsentCreate,
        errors=(404, 409),
    ),
    recall=_read_own_consent,
)
def give_consent(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.AdultConsentCreate)
    answers = {answer.purpose: answer.action for answer in body.answers}
    if len(answers) != len(body.answers):
        raise ValidationError("Answer each question once.")
    given = transitions.record_adult_student_consent(
        current_user(request), answers, policy_version=body.policy_version, note=body.note, now=timezone.now()
    )
    return respond(_consent(given), status=201)
