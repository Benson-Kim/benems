from __future__ import annotations

import uuid
from itertools import chain

from django.db.models import Model, Q, QuerySet
from django.utils import timezone

from apps.beneficiaries.models import (
    Beneficiary,
    BeneficiaryMergeRequest,
    BeneficiaryObservation,
    BeneficiarySponsorshipConsent,
    FamilyMember,
    FamilyNote,
    MajorityTransitionCase,
    MergeRequestStatus,
)
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.platform.records import NEXT_REVISION
from apps.platform.services.personal_data import ERASED_TEXT, PersonalData, Subject, erased_if_set, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

SEALED = "Sealed under the person's own key, which their erasure destroys"
_DAY = "A date says nothing about anyone once the text beside it is gone"

_named_by_id: list[tuple[type[Model], str]] = []


def named_by_id_alone(*models: type[Model], by: str = "beneficiary") -> None:
    """Records about a beneficiary that page addresses and queued messages name without naming the person."""
    _named_by_id.extend((model, by) for model in models)


def load_beneficiary(beneficiary_id: uuid.UUID) -> Subject | None:
    """The kept record and every duplicate merged into it, whichever of them is asked about."""
    with rls_transaction(SYSTEM_CONTEXT):
        found = Beneficiary.objects.filter(pk=beneficiary_id).first()
        if found is None:
            return None
        kept = found.merged_into_id or found.pk
        codes = dict(Beneficiary.objects.filter(Q(pk=kept) | Q(merged_into=kept)).values_list("pk", "kh_code"))
        records = chain.from_iterable(
            model._default_manager.filter(**{f"{by}__in": codes}).values_list("pk", flat=True)
            for model, by in _named_by_id
        )
        # A short code could match unrelated text.
        identifiers = frozenset(code for code in codes.values() if len(code) >= 6)
        return Subject(SUBJECT_KIND, kept, identifiers, frozenset(codes) - {kept}, frozenset(records))


def records_of_account(user_id: uuid.UUID) -> frozenset[uuid.UUID]:
    with rls_transaction(SYSTEM_CONTEXT):
        own = Beneficiary.objects.filter(Q(user=user_id) | Q(merged_into__user=user_id))
        return frozenset(own.values_list("pk", flat=True))


def _merges(subject: Subject) -> QuerySet[BeneficiaryMergeRequest]:
    return BeneficiaryMergeRequest.objects.filter(Q(source_id=subject.subject_id) | Q(target_id=subject.subject_id))


named_by_id_alone(MajorityTransitionCase, BeneficiarySponsorshipConsent)
named_by_id_alone(BeneficiaryMergeRequest, by="source")
named_by_id_alone(BeneficiaryMergeRequest, by="target")
registry.subject_kind(SUBJECT_KIND, load_beneficiary, ids_of_account=records_of_account)
registry.declare(
    # Archived as well, so that nobody writes about the person again. An account they sign in with is erased as
    # an account of its own.
    PersonalData(
        "beneficiaries.Beneficiary",
        rows={SUBJECT_KIND: lambda subject: Beneficiary.objects.filter(pk=subject.subject_id)},
        erase={
            "user": None,
            "full_name": ERASED_TEXT,
            "level": "",
            "county": "",
            "case_owner": "",
            "last_contact_on": None,
            "date_of_birth": None,
            "birth_year": None,
            "dob_verified_at": None,
            "dob_verified_by": None,
            "attained_majority_at": None,
            "guardian_consent_member": None,
            "archived_at": lambda row: row.archived_at or timezone.now(),
            "archive_reason": ERASED_TEXT,
            **NEXT_REVISION,
        },
        keep={
            "kh_code": "Can never change, and stands for the record wherever a name would",
            "adult_consent_recorded_at": "Shows that consent was asked for, and says nothing about the answers",
        },
    ),
    PersonalData("beneficiaries.BeneficiaryStatusHistory", keep={"note": SEALED, "effective_on": _DAY}),
    PersonalData(
        "beneficiaries.FamilyMember",
        rows={SUBJECT_KIND: lambda subject: FamilyMember.objects.filter(beneficiary_id=subject.subject_id)},
        erase={
            "full_name": ERASED_TEXT,
            "relationship": ERASED_TEXT,
            "phone": "",
            "email": "",
            "occupation": "",
            "date_of_birth": None,
            "gender": "",
            "marital_status": "",
            "employment_status": "",
            "education_level": "",
            "monthly_income": "",
            "id_number": "",
            "notes": "",
            "archive_reason": erased_if_set("archive_reason"),
            **NEXT_REVISION,
        },
    ),
    PersonalData(
        "beneficiaries.FamilyNote",
        rows={SUBJECT_KIND: lambda subject: FamilyNote.objects.filter(beneficiary_id=subject.subject_id)},
        erase={
            "category": "",
            "body": ERASED_TEXT,
            "archive_reason": erased_if_set("archive_reason"),
            **NEXT_REVISION,
        },
        keep={"noted_on": _DAY},
    ),
    PersonalData(
        "beneficiaries.BeneficiaryObservation",
        rows={SUBJECT_KIND: lambda subject: BeneficiaryObservation.objects.filter(beneficiary_id=subject.subject_id)},
        erase={
            "title": ERASED_TEXT,
            "description": "",
            "category": "",
            "subject": "",
            "archive_reason": erased_if_set("archive_reason"),
            **NEXT_REVISION,
        },
        keep={"observed_on": _DAY},
    ),
    PersonalData(
        "beneficiaries.BeneficiaryMergeRequest",
        rows={SUBJECT_KIND: _merges},
        # Nobody can approve a request about an erased record, so it must not wait for a decision either.
        erase={
            "reason": ERASED_TEXT,
            "decision_note": erased_if_set("decision_note"),
            "status": lambda item: (
                MergeRequestStatus.LAPSED if item.status == MergeRequestStatus.PENDING else item.status
            ),
            "decided_at": lambda item: item.decided_at or timezone.now(),
        },
        keep={"moved": "Holds record ids only"},
    ),
    PersonalData(
        "beneficiaries.MajorityTransitionCase",
        rows={SUBJECT_KIND: lambda subject: MajorityTransitionCase.objects.filter(beneficiary_id=subject.subject_id)},
        erase={
            "verification_note": erased_if_set("verification_note"),
            "evidence_document_ref": "",
            "decision_note": erased_if_set("decision_note"),
            **NEXT_REVISION,
        },
    ),
    PersonalData(
        "beneficiaries.BeneficiarySponsorshipConsent",
        keep={
            "granted_scopes_json": "Names parts of a card from a fixed list, never what they said",
            "sealed_note": SEALED,
        },
    ),
    PersonalData(
        "beneficiaries.AdultDataConsentRecord",
        keep={
            "purpose_code": "One of a fixed list",
            "policy_version_code": "Names the wording, never a person",
            "consent_action": "Proves what was agreed, against a record that no longer names anyone",
            "sealed_note": SEALED,
        },
    ),
)
