"""Preparing, publishing and discarding figures for one donor."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import datetime

from django.db.models import TextField
from django.db.models.functions import Cast

from apps.donors.domain.longitudinal import BREAKDOWNS, DEFINITION_VERSION, protect
from apps.donors.domain.values import ProgrammeKind
from apps.donors.models import DRAFT_LIFETIME, DonorImpactSnapshot, DonorSnapshotCohort
from apps.donors.services import programmes
from apps.donors.services.access import authorize_staff, find_donor, record
from apps.donors.services.partners import find_programme
from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.identity.services.compartments import in_own_compartment
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.publications.domain.sources import as_cohort
from apps.publications.services import membership
from apps.publications.services.snapshots import MAX_PEOPLE, allow_a_long_search, lock_publications
from apps.schools.services.access import acting_as

SNAPSHOT = "donor_snapshot"
NEWEST_FIRST = Keyset("donors.snapshots", ("-prepared_at", "id"))
NOT_FOUND = "Figures not found."
_LAPSE_BATCH = 200
_COVERAGE = {
    ProgrammeKind.SCHOLARSHIP_CYCLE: "Everyone awarded a scholarship in this cycle, except cancelled awards.",
    ProgrammeKind.PROGRAMME_EVENT: "Everyone this event approved or paid support for.",
    ProgrammeKind.FUND_POOL: "Everyone whose support was paid from this fund.",
}

NOBODY = (
    "There is nobody to count yet. Figures need students with an award, or support approved or paid for named students."
)


class DonorCohorts:
    """Whom every donor's figures counted, for comparing any new figures with."""

    def count(self) -> int:
        return DonorSnapshotCohort.objects.count()

    def members(self) -> list[str]:
        cohorts = DonorSnapshotCohort.objects.order_by("snapshot__prepared_at", "pk")
        return list(cohorts.annotate(text=Cast("members", TextField())).values_list("text", flat=True))


@in_own_compartment
def prepare_snapshot(
    actor: AppUser, donor_id: uuid.UUID, programme_id: uuid.UUID, *, now: datetime
) -> DonorImpactSnapshot:
    """Counts and protects the figures once. What is stored is what will be published, unchanged."""
    with acting_as(actor):
        decision = authorize_staff(actor, Action.DONOR_FIGURES_PREPARE, now, deciding_on=donor_id)
        find_donor(donor_id).require_active()
        link = find_programme(donor_id, programme_id)
        kind = ProgrammeKind(link.programme_kind)
        with rls_transaction(SYSTEM_CONTEXT):
            people = as_cohort(programmes.people_in(kind, link.programme_id), len(BREAKDOWNS))
    if not people or len(people) > MAX_PEOPLE:
        raise ValidationError(NOBODY if not people else "There are too many people to count.")
    with rls_transaction(SYSTEM_CONTEXT):
        recalled = membership.recall()
        cohort = membership.disguise(people, recalled.joined)
    # The search can take seconds, so the lock that makes others wait is taken afterwards, and whatever was added
    # meanwhile is noticed then.
    allow_a_long_search()
    protected = protect(cohort, membership.earlier_figures(recalled))
    with rls_transaction(SYSTEM_CONTEXT):
        lock_publications()
        membership.require_nothing_new(recalled)
        snapshot = DonorImpactSnapshot.objects.create(
            donor_partner_id=donor_id,
            funded_programme=link,
            title=link.programme_public_title,
            coverage=_COVERAGE[kind],
            definition_version=DEFINITION_VERSION,
            figures=asdict(protected.figures),
            prepared_by=actor,
            prepared_at=now,
        )
        DonorSnapshotCohort.objects.create(
            snapshot=snapshot,
            members=membership.members_of(cohort, protected.shown),
            joins_digest=recalled.joins_digest,
        )
        record("donor_snapshot.prepare", SNAPSHOT, snapshot.pk, actor, decision, donor_id=str(donor_id))
    return snapshot


def _locked(donor_id: uuid.UUID, snapshot_id: uuid.UUID) -> DonorImpactSnapshot:
    snapshot = DonorImpactSnapshot.objects.select_for_update().filter(pk=snapshot_id, donor_partner=donor_id).first()
    if snapshot is None:
        raise NotFoundError(NOT_FOUND)
    return snapshot


def publish_snapshot(
    actor: AppUser, donor_id: uuid.UUID, snapshot_id: uuid.UUID, *, now: datetime
) -> DonorImpactSnapshot:
    with acting_as(actor):
        authorize_staff(actor, Action.DONOR_FIGURES_PUBLISH, now)
        find_donor(donor_id).require_active()
        with rls_transaction(SYSTEM_CONTEXT):
            lock_publications()
            snapshot = _locked(donor_id, snapshot_id)
            preparer = frozenset({str(snapshot.prepared_by_id)})
            decision = authorize_staff(actor, Action.DONOR_FIGURES_PUBLISH, now, deciding_on=donor_id, not_by=preparer)
            snapshot.publish(actor, membership.current_joins_digest(), now)
        record("donor_snapshot.publish", SNAPSHOT, snapshot.pk, actor, decision, donor_id=str(donor_id))
        return snapshot


def _authorize_discard(actor: AppUser, now: datetime) -> PolicyDecision:
    try:
        return authorize_staff(actor, Action.DONOR_FIGURES_PREPARE, now)
    except PermissionDeniedError:
        return authorize_staff(actor, Action.DONOR_FIGURES_PUBLISH, now)


def discard_snapshot(
    actor: AppUser, donor_id: uuid.UUID, snapshot_id: uuid.UUID, *, now: datetime
) -> DonorImpactSnapshot:
    with acting_as(actor):
        decision = _authorize_discard(actor, now)
        with rls_transaction(SYSTEM_CONTEXT):
            snapshot = _locked(donor_id, snapshot_id)
            snapshot.discard(now)
        record("donor_snapshot.discard", SNAPSHOT, snapshot.pk, actor, decision, donor_id=str(donor_id))
        return snapshot


def list_snapshots(
    actor: AppUser, donor_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> CursorPage[DonorImpactSnapshot]:
    with acting_as(actor):
        authorize_staff(actor, Action.DONOR_VIEW, now)
        find_donor(donor_id)
        rows = DonorImpactSnapshot.objects.filter(donor_partner=donor_id)
        return cursor_page(rows, NEWEST_FIRST, cursor=cursor, limit=limit)


def find_snapshot(actor: AppUser, action: Action, snapshot_id: uuid.UUID, *, now: datetime) -> DonorImpactSnapshot:
    """For someone who may still do ``action``."""
    with acting_as(actor):
        authorize_staff(actor, action, now)
        snapshot = DonorImpactSnapshot.objects.filter(pk=snapshot_id).first()
        if snapshot is None:
            raise NotFoundError(NOT_FOUND)
        return snapshot


def remove_lapsed(now: datetime) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        drafts = DonorImpactSnapshot.objects.select_for_update(skip_locked=True).filter(
            status=DonorImpactSnapshot.Status.DRAFT, prepared_at__lte=now - DRAFT_LIFETIME
        )
        for snapshot in drafts.order_by("prepared_at", "pk")[:_LAPSE_BATCH]:
            snapshot.lapse()
