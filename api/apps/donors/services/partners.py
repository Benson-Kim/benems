"""Donors, the programmes they fund and news about those programmes."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

from django.db import IntegrityError, transaction

from apps.donors.domain.values import PartnerKind, ProgrammeKind, holds_contact_details, new_partner_code
from apps.donors.models import (
    MAX_MINOR,
    DonorFundedProgrammeLink,
    DonorPartner,
    DonorProgrammeMilestone,
)
from apps.donors.services import programmes
from apps.donors.services.access import authorize_staff, find_donor, lock_donor, open_access, record
from apps.donors.services.policies import lock_policy
from apps.donors.services.sponsorship import has_given_consent
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser, Invitation
from apps.identity.services.scopes import register_record_scope
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.records import VersionGuard
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.services.access import acting_as

DONOR = "donor_partner"
PROGRAMME = "donor_programme"
MILESTONE = "donor_milestone"
NEWEST_FIRST = Keyset("donors.partners", ("-created_at", "-id"))
MAX_LISTED = 200


@dataclass(frozen=True, slots=True)
class DonorDetails:
    display_name: str
    partner_kind: PartnerKind
    contact_email: str = ""
    phone: str = ""
    country_code: str = ""
    billing_address: str = ""
    notes: str = ""


@dataclass(frozen=True, slots=True)
class Funding:
    programme_kind: ProgrammeKind
    programme_id: uuid.UUID
    programme_public_title: str
    currency: Currency
    committed_minor: int
    active_from: date
    active_until: date | None = None


# An adult agreed to be named to whoever these say.
NAMES_THE_DONOR = frozenset({"display_name", "partner_kind"})


def _refuse_contact_details(*texts: str) -> None:
    if any(holds_contact_details(text) for text in texts):
        raise ValidationError("Leave out email addresses and long numbers: the donor reads this text.")


def create_donor(actor: AppUser, details: DonorDetails, *, now: datetime) -> DonorPartner:
    code = new_partner_code()
    with acting_as(actor):
        decision = authorize_staff(actor, Action.DONOR_MANAGE, now)
        with rls_transaction(SYSTEM_CONTEXT):
            scope = register_record_scope(ScopeType.DONOR_PARTNER, code, created_by=actor, actor=actor, now=now)
            assert_lock_rank(LockRank.GOVERNANCE_CONTAINER, "donors")
            donor = DonorPartner.objects.create(
                id=scope.pk,
                partner_code=code,
                display_name=details.display_name,
                partner_kind=details.partner_kind.value,
                contact_email=details.contact_email,
                phone=details.phone,
                country_code=details.country_code,
                billing_address=details.billing_address,
                notes=details.notes,
                created_by=actor,
                created_at=now,
                updated_at=now,
            )
        record("donor.create", DONOR, donor.pk, actor, decision, partner_kind=donor.partner_kind)
        return donor


def get_donor(actor: AppUser, donor_id: uuid.UUID, *, now: datetime) -> DonorPartner:
    with acting_as(actor):
        authorize_staff(actor, Action.DONOR_VIEW, now)
        return find_donor(donor_id)


def list_donors(actor: AppUser, *, cursor: str | None, limit: int, now: datetime) -> CursorPage[DonorPartner]:
    with acting_as(actor):
        authorize_staff(actor, Action.DONOR_VIEW, now)
        return cursor_page(DonorPartner.objects.all(), NEWEST_FIRST, cursor=cursor, limit=limit)


def update_donor(
    actor: AppUser, donor_id: uuid.UUID, changes: Mapping[str, object], guard: VersionGuard, *, now: datetime
) -> DonorPartner:
    with acting_as(actor):
        decision = authorize_staff(actor, Action.DONOR_MANAGE, now, deciding_on=donor_id)
        with rls_transaction(SYSTEM_CONTEXT):
            donor = lock_donor(donor_id)
            guard.check(donor.version)
            donor.require_active()
            changed = donor.apply(changes)
            if not NAMES_THE_DONOR.isdisjoint(changed) and has_given_consent(donor.pk, now):
                raise ConflictError("Adults agreed to be named to this donor as it is called now.")
            if changed:
                donor.save_revision(changed, now)
        record("donor.update", DONOR, donor.pk, actor, decision, fields=sorted(changed))
        return donor


def archive_donor(
    actor: AppUser, donor_id: uuid.UUID, reason: str, guard: VersionGuard, *, now: datetime
) -> DonorPartner:
    with acting_as(actor):
        decision = authorize_staff(actor, Action.DONOR_MANAGE, now, deciding_on=donor_id)
        with rls_transaction(SYSTEM_CONTEXT):
            donor = lock_donor(donor_id)
            guard.check(donor.version)
            if open_access(donor.pk, now).exists():
                raise ConflictError("End the access of this donor's people first.")
            offered = Invitation.objects.filter(
                scope_id=donor.pk, consumed_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now
            )
            if offered.exists():
                raise ConflictError("Withdraw the invitation to this donor's portal first.")
            donor.archive(actor, reason, now)
        record("donor.archive", DONOR, donor.pk, actor, decision)
        return donor


def set_named_sponsorship(
    actor: AppUser, donor_id: uuid.UUID, policy_id: uuid.UUID | None, guard: VersionGuard, *, now: datetime
) -> DonorPartner:
    """Without a policy it stops, and every card of the donor's stops showing with it."""
    with acting_as(actor):
        decision = authorize_staff(actor, Action.DONOR_MANAGE, now, deciding_on=donor_id)
        with rls_transaction(SYSTEM_CONTEXT):
            donor = lock_donor(donor_id)
            guard.check(donor.version)
            donor.set_named_sponsorship(None if policy_id is None else lock_policy(policy_id), now)
        record("donor.named_sponsorship", DONOR, donor.pk, actor, decision, allowed=donor.allow_named_sponsorship)
        return donor


def fund_programme(actor: AppUser, donor_id: uuid.UUID, funding: Funding, *, now: datetime) -> DonorFundedProgrammeLink:
    _refuse_contact_details(funding.programme_public_title)
    if not 0 < funding.committed_minor <= MAX_MINOR:
        raise ValidationError("Enter an amount above zero that is not too large to record.")
    if funding.active_until is not None and funding.active_until < funding.active_from:
        raise ValidationError("The last day cannot come before the first.")
    with acting_as(actor):
        decision = authorize_staff(actor, Action.DONOR_MANAGE, now, deciding_on=donor_id)
        with rls_transaction(SYSTEM_CONTEXT):
            donor = lock_donor(donor_id)
            donor.require_active()
            if not programmes.exists(funding.programme_kind, funding.programme_id):
                raise NotFoundError("The programme was not found.")
            try:
                with transaction.atomic():
                    link = DonorFundedProgrammeLink.objects.create(
                        donor_partner=donor,
                        programme_kind=funding.programme_kind.value,
                        programme_id=funding.programme_id,
                        programme_public_title=funding.programme_public_title,
                        currency=funding.currency.value,
                        committed_minor=funding.committed_minor,
                        active_from=funding.active_from,
                        active_until=funding.active_until,
                        created_by=actor,
                        created_at=now,
                    )
            except IntegrityError:
                raise ConflictError("This donor already funds the programme from that day.") from None
        record("donor.fund_programme", PROGRAMME, link.pk, actor, decision, donor_id=str(donor.pk))
        return link


def end_funding(
    actor: AppUser, donor_id: uuid.UUID, programme_id: uuid.UUID, last_day: date, *, now: datetime
) -> DonorFundedProgrammeLink:
    with acting_as(actor):
        decision = authorize_staff(actor, Action.DONOR_MANAGE, now, deciding_on=donor_id)
        with rls_transaction(SYSTEM_CONTEXT):
            lock_donor(donor_id)
            link = find_programme(donor_id, programme_id)
            link.end(last_day)
        record("donor.end_funding", PROGRAMME, link.pk, actor, decision, donor_id=str(donor_id))
        return link


def list_funded_programmes(actor: AppUser, donor_id: uuid.UUID, *, now: datetime) -> list[DonorFundedProgrammeLink]:
    with acting_as(actor):
        authorize_staff(actor, Action.DONOR_VIEW, now)
        find_donor(donor_id)
        return funded_by(donor_id)


def funded_by(donor_id: uuid.UUID) -> list[DonorFundedProgrammeLink]:
    links = DonorFundedProgrammeLink.objects.filter(donor_partner=donor_id).prefetch_related("milestones")
    return list(links.order_by("-active_from", "pk")[:MAX_LISTED])


def find_programme(donor_id: uuid.UUID, programme_id: uuid.UUID) -> DonorFundedProgrammeLink:
    link = DonorFundedProgrammeLink.objects.filter(pk=programme_id, donor_partner=donor_id).first()
    if link is None:
        raise NotFoundError("This donor does not fund that programme.")
    return link


def add_milestone(
    actor: AppUser,
    donor_id: uuid.UUID,
    programme_id: uuid.UUID,
    *,
    title: str,
    summary: str,
    due_on: date | None,
    reached_on: date | None,
    now: datetime,
) -> DonorProgrammeMilestone:
    _refuse_contact_details(title, summary)
    with acting_as(actor):
        decision = authorize_staff(actor, Action.DONOR_MANAGE, now, deciding_on=donor_id)
        with rls_transaction(SYSTEM_CONTEXT):
            lock_donor(donor_id).require_active()
            milestone = DonorProgrammeMilestone.objects.create(
                funded_programme=find_programme(donor_id, programme_id),
                title=title,
                summary=summary,
                due_on=due_on,
                reached_on=reached_on,
                created_by=actor,
                created_at=now,
            )
        record("donor.add_milestone", MILESTONE, milestone.pk, actor, decision, programme_id=str(programme_id))
        return milestone


def reach_milestone(
    actor: AppUser, donor_id: uuid.UUID, milestone_id: uuid.UUID, day: date, *, now: datetime
) -> DonorProgrammeMilestone:
    with acting_as(actor):
        decision = authorize_staff(actor, Action.DONOR_MANAGE, now, deciding_on=donor_id)
        with rls_transaction(SYSTEM_CONTEXT):
            lock_donor(donor_id).require_active()
            milestone = (
                DonorProgrammeMilestone.objects.select_for_update()
                .filter(pk=milestone_id, funded_programme__donor_partner=donor_id)
                .first()
            )
            if milestone is None:
                raise NotFoundError("Milestone not found.")
            milestone.reach(day)
        record("donor.reach_milestone", MILESTONE, milestone.pk, actor, decision)
        return milestone
