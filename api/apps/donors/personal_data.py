"""What erasing a donor, or an adult a donor was told about, does to donor records.

A donor's code and what they committed stay for the accounts, which the law keeps for seven years. The code was
drawn at random and says nothing about anyone."""

from __future__ import annotations

import uuid

from django.db.models import QuerySet
from django.utils import timezone

from apps.beneficiaries.personal_data import named_by_id_alone
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND as BENEFICIARY
from apps.donors.models import ApprovedSponsorshipCard, DonorPartner
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import RoleGrant
from apps.platform.records import NEXT_REVISION
from apps.platform.services.personal_data import ERASED_TEXT, PersonalData, Subject, erased_if_set, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

DONOR_PARTNER = "donor_partner"
_FOR_THE_ACCOUNTS = "Part of the accounts, and says nothing about anyone once the donor's name is gone"
_ABOUT_A_PROGRAMME = "Describes a programme as a whole, never a person"
_AGREED_RULE = "A rule of the organization, not about anyone"


def load_donor(donor_id: uuid.UUID) -> Subject | None:
    with rls_transaction(SYSTEM_CONTEXT):
        donor = DonorPartner.objects.filter(pk=donor_id).first()
    if donor is None:
        return None
    return Subject(DONOR_PARTNER, donor.pk, frozenset({donor.contact_email} - {""}))


def donors_of_account(user_id: uuid.UUID) -> frozenset[uuid.UUID]:
    with rls_transaction(SYSTEM_CONTEXT):
        held = RoleGrant.objects.filter(
            user=user_id, role=Role.DONOR_PARTNER.value, scope_type=ScopeType.DONOR_PARTNER.value
        )
        return frozenset(key for key in held.values_list("scope_id", flat=True) if key is not None)


def _cards_for_donor(subject: Subject) -> QuerySet[ApprovedSponsorshipCard]:
    return ApprovedSponsorshipCard.objects.filter(donor_partner=subject.subject_id)


def _cards_about(subject: Subject) -> QuerySet[ApprovedSponsorshipCard]:
    return ApprovedSponsorshipCard.objects.filter(beneficiary=subject.subject_id)


_WITHDRAWN = {"revoked_at": lambda card: card.revoked_at or timezone.now()}

named_by_id_alone(ApprovedSponsorshipCard)
registry.subject_kind(DONOR_PARTNER, load_donor, ids_of_account=donors_of_account)
registry.declare(
    PersonalData(
        "donors.DonorPartner",
        rows={DONOR_PARTNER: lambda subject: DonorPartner.objects.filter(pk=subject.subject_id)},
        # Archived as well, so that nobody writes about the donor or opens their portal again.
        erase={
            "display_name": ERASED_TEXT,
            "contact_email": "",
            "phone": "",
            "country_code": "",
            "billing_address": "",
            "notes": "",
            "allow_named_sponsorship": False,
            "archived_at": lambda donor: donor.archived_at or timezone.now(),
            "archive_reason": ERASED_TEXT,
            **NEXT_REVISION,
        },
        keep={
            "scope_kind": "The same word on every row",
            "partner_code": "Can never change, and stands for the donor in the accounts",
        },
    ),
    PersonalData(
        "donors.NamedSponsorshipPolicy",
        keep={
            name: _AGREED_RULE
            for name in (
                "code",
                "label",
                "dpia_reference_code",
                "legal_basis_summary",
                "allowed_share_fields_json",
            )
        },
    ),
    PersonalData(
        "donors.DonorFundedProgrammeLink",
        keep={
            "programme_public_title": _ABOUT_A_PROGRAMME,
            "active_from": _FOR_THE_ACCOUNTS,
            "active_until": _FOR_THE_ACCOUNTS,
        },
    ),
    PersonalData(
        "donors.DonorProgrammeMilestone",
        keep={name: _ABOUT_A_PROGRAMME for name in ("title", "summary", "due_on", "reached_on")},
    ),
    PersonalData(
        "donors.DonorImpactSnapshot",
        keep={
            name: "Describes groups, and hides every group small enough to point at someone"
            for name in ("title", "coverage", "definition_version", "figures")
        },
    ),
    PersonalData(
        "donors.DonorSnapshotCohort",
        keep={
            "members": "Keyed digests; without them later figures could reveal a small group",
            "joins_digest": "One digest of every join there was, not about anyone",
        },
    ),
    PersonalData(
        "donors.ApprovedSponsorshipCard",
        rows={BENEFICIARY: _cards_about, DONOR_PARTNER: _cards_for_donor},
        erase={
            "display_first_name": erased_if_set("display_first_name"),
            "programme_stage_label": erased_if_set("programme_stage_label"),
            "approved_narrative": erased_if_set("approved_narrative"),
            **_WITHDRAWN,
        },
        erase_for={DONOR_PARTNER: _WITHDRAWN},
    ),
)
