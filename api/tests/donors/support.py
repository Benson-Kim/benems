"""Donors, the programmes they fund and adults who agreed to be named. Every name is invented."""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from django.db import connection
from django.db.models import Model
from django.utils import timezone

from apps.beneficiaries.domain.majority import CONSENT_POLICY_VERSION, ConsentAction, ConsentPurpose
from apps.beneficiaries.domain.sponsorship import ShareField
from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import Beneficiary, BeneficiarySponsorshipConsent, MajorityTransitionCase
from apps.beneficiaries.services import majority_transition as transitions
from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.donors.db.row_access import CARD
from apps.donors.domain.values import PartnerKind, ProgrammeKind
from apps.donors.models import (
    ApprovedSponsorshipCard,
    DonorFundedProgrammeLink,
    DonorPartner,
    NamedSponsorshipPolicy,
)
from apps.donors.services import partners, policies, sponsorship
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode
from apps.messaging.domain.chat_rules import RoomKind
from apps.missions.domain.enums import EventType
from apps.missions.models import ProgrammeEvent
from apps.platform.domain.money import Currency
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.chat.support import Device, Talk, device_of, talk
from tests.conftest import grant
from tests.finance.support import Treasury, a_student, new_event, new_treasury
from tests.people import new_account, new_beneficiary, new_graduate, new_school, staff
from tests.workspaces.support import settled

_numbers = itertools.count(1)
WORDS = sponsorship.CardWords("Zawadi", "Second year", "Studies nursing and mentors two pupils.")
EVERYTHING = tuple(ShareField)


def new_adult() -> tuple[AppUser, Beneficiary]:
    """Someone who has long had access, whose age was confirmed and who took over their own record."""
    user, row = new_graduate(new_school(), "Zawadi Example")
    with rls_transaction(SYSTEM_CONTEXT):
        settled(RoleGrant.objects.get(user=user))
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(stage=BeneficiaryStage.COLLEGE.value)
    transitions.queue_majority_transitions(now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        case = MajorityTransitionCase.objects.get(beneficiary=row)
    steward = staff(Role.RECORDS_STEWARD)
    born = timezone.localdate() - timedelta(days=365 * 23)
    evidence = transitions.AgeEvidence("ID file 12", "Seen the original", date_of_birth=born)
    confirmed = transitions.verify_majority_eligibility(
        steward, case.pk, evidence, expected=ExpectedVersion(case.version), now=timezone.now()
    )
    transitions.issue_majority_portal_invitation(
        staff(Role.SYSTEM_ADMIN),
        case.pk,
        email=None,
        reason="Came of age",
        expected=ExpectedVersion(confirmed.case.version),
        now=timezone.now(),
    )
    answers = {purpose: ConsentAction.GRANTED for purpose in ConsentPurpose}
    transitions.record_adult_student_consent(user, answers, policy_version=CONSENT_POLICY_VERSION, now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        return AppUser.objects.get(pk=user.pk), Beneficiary.objects.get(pk=row.pk)


def new_donor(name: str = "Example Foundation", by: AppUser | None = None, **extra: Any) -> DonorPartner:
    details = partners.DonorDetails(
        display_name=name,
        partner_kind=PartnerKind.FOUNDATION,
        contact_email=f"donor{next(_numbers)}@example.invalid",
        phone="+254 700 000 000",
        country_code="US",
        billing_address="1 Example Street",
        notes="Met at the gala",
        **extra,
    )
    return partners.create_donor(by or staff(Role.LEADERSHIP_COORDINATOR), details, now=timezone.now())


def donor_person(donor: DonorPartner) -> AppUser:
    user = new_account("Donor contact")
    grant(user, Role.DONOR_PARTNER, ScopeType.DONOR_PARTNER, scope_id=donor.pk, scope_ref=donor.partner_code)
    return user


def liaison_of(donor: DonorPartner) -> AppUser:
    user = new_account("Liaison")
    grant(user, Role.US_BOARD_LIAISON, ScopeType.DONOR_PARTNER, scope_id=donor.pk, scope_ref=donor.partner_code)
    return user


def donor_conversation(donor: DonorPartner, *contacts: AppUser, title: str = "") -> tuple[Talk, Device, list[Device]]:
    """The room, the member of staff who opened it and the donor's own people."""
    opener, devices = device_of(liaison_of(donor)), [device_of(one) for one in contacts]
    return talk(opener, *devices, kind=RoomKind.STAKEHOLDER, title=title), opener, devices


def report_for(donor: DonorPartner, key: str = "", **extra: Any) -> Document:
    """A checked report written for the donor."""
    values = {
        "purpose": Purpose.DONOR_REPORT.value,
        "scope_type": ScopeType.DONOR_PARTNER.value,
        "scope_id": donor.pk,
        "file_name": "report",
        "kind": "pdf",
        "status": Document.Status.AVAILABLE,
        "output_key": key or f"clean/{uuid.uuid4().hex}",
        "clean_size": 10,
        "available_at": timezone.now(),
        "created_by": staff(Role.LEADERSHIP_COORDINATOR),
        **extra,
    }
    with rls_transaction(SYSTEM_CONTEXT):
        return Document.objects.create(**values)


def funds(
    donor: DonorPartner,
    kind: ProgrammeKind,
    programme_id: uuid.UUID,
    *,
    since_days: int = 30,
    until: date | None = None,
) -> DonorFundedProgrammeLink:
    return partners.fund_programme(
        staff(Role.LEADERSHIP_COORDINATOR),
        donor.pk,
        partners.Funding(
            programme_kind=kind,
            programme_id=programme_id,
            programme_public_title="College support",
            currency=Currency.USD,
            committed_minor=500_000,
            active_from=timezone.localdate() - timedelta(days=since_days),
            active_until=until,
        ),
        now=timezone.now(),
    )


def supported(people: Sequence[Beneficiary]) -> tuple[ScopeNode, Treasury]:
    """An event that approved support for each of these people."""
    event = new_event()
    with rls_transaction(SYSTEM_CONTEXT):
        ProgrammeEvent.objects.create(id=event.pk, type=EventType.MISSION_TRIP.value, title=event.name)
    office = new_treasury(event)
    for person in people:
        office.approved(a_student(person), amount=100)
    return event, office


def students(count: int, **extra: Any) -> list[Beneficiary]:
    school = new_school()
    values = {"stage": BeneficiaryStage.COLLEGE.value, "county": "Kisumu", **extra}
    return [new_beneficiary(school, f"Student {next(_numbers)}", **values) for _ in range(count)]


def custodian_pair() -> tuple[AppUser, AppUser]:
    pair = new_account("First custodian"), new_account("Second custodian")
    for person in pair:
        settled(grant(person, Role.SYSTEM_ADMIN))
    return pair


def policy_details(**extra: Any) -> policies.PolicyDetails:
    values = {
        "code": f"NS-{next(_numbers)}",
        "label": "Named sponsorship of adults",
        "dpia_reference_code": "IMPACT-7",
        "legal_basis_summary": "The adult's own explicit consent.",
        "allowed_fields": EVERYTHING,
        **extra,
    }
    return policies.PolicyDetails(**values)


def approved_policy(**extra: Any) -> NamedSponsorshipPolicy:
    first, second = custodian_pair()
    policy = policies.propose_policy(first, policy_details(**extra), now=timezone.now())
    return policies.approve_policy(second, policy.pk, now=timezone.now())


@dataclass(slots=True)
class Sponsorship:
    """An adult whom one donor's money reaches, with everything in place for the adult to decide."""

    user: AppUser
    person: Beneficiary
    donor: DonorPartner
    contact: AppUser
    policy: NamedSponsorshipPolicy
    writer: AppUser
    checker: AppUser

    def agree(self, **extra: Any) -> BeneficiarySponsorshipConsent:
        now = extra.pop("now", timezone.now())
        values = {
            "policy_id": self.policy.pk,
            "fields": EVERYTHING,
            "cross_border_acknowledged": True,
            "expires_at": now + timedelta(days=90),
            "note": "Please do not mention my village.",
            **extra,
        }
        return sponsorship.grant_consent(self.user, self.donor.pk, **values, now=now)

    def revoke(self, **extra: Any) -> BeneficiarySponsorshipConsent:
        now = extra.pop("now", timezone.now())
        return sponsorship.revoke_sponsorship_consent(self.user, self.donor.pk, now=now, **extra)

    def card(self, words: sponsorship.CardWords = WORDS) -> ApprovedSponsorshipCard:
        return sponsorship.prepare_card(self.writer, self.donor.pk, self.person.pk, words, now=timezone.now())

    def approve(self, card: ApprovedSponsorshipCard) -> ApprovedSponsorshipCard:
        return sponsorship.approve_card(self.checker, self.donor.pk, card.pk, now=timezone.now())

    def published(self) -> ApprovedSponsorshipCard:
        self.agree()
        return self.approve(self.card())


def new_sponsorship() -> Sponsorship:
    user, row = new_adult()
    keeper = staff(Role.LEADERSHIP_COORDINATOR)
    donor, policy = new_donor(by=keeper), approved_policy()
    event, _ = supported([row])
    funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk)
    donor = partners.set_named_sponsorship(
        keeper, donor.pk, policy.pk, ExpectedVersion(donor.version), now=timezone.now()
    )
    return Sponsorship(
        user, row, donor, donor_person(donor), policy, staff(Role.RECORDS_STEWARD), staff(Role.RECORDS_STEWARD)
    )


def ended_sponsorship(person: Beneficiary) -> dict[type[Model], Model]:
    """What stays on a record once its owner took everything back. The owner of this record need not be an adult, so
    the checks a real card passes are off while it is written."""
    author, donor, policy = new_account(), new_donor(), approved_policy()
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        consent = BeneficiarySponsorshipConsent.objects.create(
            beneficiary=person, donor_partner=donor, policy=policy, user=author, consent_action="REVOKED"
        )
        cursor.execute(f"ALTER TABLE {CARD} DISABLE TRIGGER donors_guard_sponsorship_card")
        card = ApprovedSponsorshipCard.objects.create(
            donor_partner=donor,
            beneficiary=person,
            consent=consent,
            display_first_name="Zawadi",
            prepared_by=author,
            revoked_at=timezone.now(),
        )
        cursor.execute(f"ALTER TABLE {CARD} ENABLE TRIGGER donors_guard_sponsorship_card")
    return {type(consent): consent, type(card): card}
