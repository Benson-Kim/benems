"""Preparing, publishing and discarding public figures."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import datetime

from django.db import connection
from django.db.models import Max
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision, ScopeRef
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize
from apps.identity.services.compartments import in_own_compartment
from apps.platform.domain.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from apps.publications.domain.figures import build_figures, shown_sets
from apps.publications.domain.sources import as_cohort, source
from apps.publications.models import DRAFT_LIFETIME, PublicationSnapshot
from apps.publications.services import membership

MAX_PEOPLE = 20_000
SEARCH_TIMEOUT = "60s"
NEWEST_FIRST = Keyset("publications", ("-prepared_at", "id"))
_LAPSE_BATCH = 200


def _authorize(actor: AppUser, action: Action, now: datetime, not_by: frozenset[str] = frozenset()) -> PolicyDecision:
    context = AuthorizationContext(now=now, required_scope=ScopeRef(ScopeType.ORGANIZATION), disallow_actor_ids=not_by)
    return authorize(actor, action, context)


def _authorize_discard(actor: AppUser, now: datetime) -> PolicyDecision:
    try:
        return _authorize(actor, Action.PUBLICATION_PREPARE, now)
    except PermissionDeniedError:
        return _authorize(actor, Action.PUBLICATION_PUBLISH, now)


def _record(action: str, snapshot: PublicationSnapshot, actor: AppUser, decision: PolicyDecision) -> None:
    record_audit_event(
        action=action,
        resource_type="publication",
        resource_id=str(snapshot.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={"source": snapshot.source, "sequence": snapshot.sequence},
    )


@in_own_compartment
def prepare_figures(actor: AppUser, source_key: str, *, now: datetime | None = None) -> PublicationSnapshot:
    """Counts and protects the figures once. What is stored is what will be published, unchanged."""
    now = now or timezone.now()
    decision = _authorize(actor, Action.PUBLICATION_PREPARE, now)
    counted = source(source_key)
    if counted is None:
        raise NotFoundError("These figures are not offered.")
    with rls_transaction(SYSTEM_CONTEXT):
        people = as_cohort(counted.people(), len(counted.breakdowns))
    if not people or len(people) > MAX_PEOPLE:
        raise ValidationError("There is nobody to count." if not people else "There are too many people to count.")
    with rls_transaction(SYSTEM_CONTEXT):
        cohort = membership.disguise(people)
        recalled = membership.recall()
    # The search can take seconds, so nobody else is kept waiting for it: the lock is taken afterwards, and
    # whatever changed meanwhile is noticed then.
    _allow_a_long_search()
    figures = build_figures(cohort, counted.breakdowns, membership.earlier_figures(recalled))
    with rls_transaction(SYSTEM_CONTEXT):
        lock_publications()
        # A draft compared with an older publication could never be published, yet later figures would still be
        # held back because of it.
        if membership.counted_so_far() != (recalled.latest, recalled.snapshots):
            raise ConflictError("Someone else prepared or published figures at the same moment. Try again.")
        snapshot = PublicationSnapshot.objects.create(
            source=counted.key,
            title=counted.title,
            coverage=counted.coverage,
            definition_version=counted.definition_version,
            figures=asdict(figures),
            compared_up_to=recalled.latest,
            prepared_by=actor,
            prepared_at=now,
        )
        membership.remember(snapshot, cohort, shown_sets(cohort, figures))
        _record("publication.prepare", snapshot, actor, decision)
    return snapshot


def _locked(snapshot_id: uuid.UUID) -> PublicationSnapshot:
    snapshot = PublicationSnapshot.objects.select_for_update().filter(pk=snapshot_id).first()
    if snapshot is None:
        raise NotFoundError("Figures not found.")
    return snapshot


def _allow_a_long_search() -> None:
    """The caller's own transaction stays open and idle during the search, longer than is usually allowed."""
    if connection.vendor != "postgresql" or not connection.in_atomic_block:
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('idle_in_transaction_session_timeout', %s, true)", [SEARCH_TIMEOUT])


def lock_publications() -> None:
    """Changes to published figures take turns. Held to the end of the transaction."""
    assert_lock_rank(LockRank.SUBJECT_HOLD_PUBLICATION, "publications", step=2)
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended('publications', 0))")


@in_own_compartment
def publish_figures(actor: AppUser, snapshot_id: uuid.UUID, *, now: datetime | None = None) -> PublicationSnapshot:
    now = now or timezone.now()
    _authorize(actor, Action.PUBLICATION_PUBLISH, now)
    with rls_transaction(SYSTEM_CONTEXT):
        lock_publications()
        snapshot = _locked(snapshot_id)
        decision = _authorize(actor, Action.PUBLICATION_PUBLISH, now, not_by=frozenset({str(snapshot.prepared_by_id)}))
        latest = PublicationSnapshot.objects.aggregate(latest=Max("sequence"))["latest"] or 0
        snapshot.publish(actor, latest, now)
        _record("publication.publish", snapshot, actor, decision)
    return snapshot


@in_own_compartment
def discard_figures(actor: AppUser, snapshot_id: uuid.UUID, *, now: datetime | None = None) -> PublicationSnapshot:
    now = now or timezone.now()
    decision = _authorize_discard(actor, now)
    with rls_transaction(SYSTEM_CONTEXT):
        snapshot = _locked(snapshot_id)
        snapshot.discard(now)
        _record("publication.discard", snapshot, actor, decision)
    return snapshot


@in_own_compartment
def list_snapshots(actor: AppUser, *, cursor: str | None, limit: int) -> CursorPage[PublicationSnapshot]:
    """The database shows drafts only to the roles that prepare or publish."""
    ctx = actor_context_for_user(actor)
    if ctx is None:
        return CursorPage([], None)
    with rls_transaction(ctx):
        return cursor_page(PublicationSnapshot.objects.all(), NEWEST_FIRST, cursor=cursor, limit=limit)


@in_own_compartment
def find_snapshot(actor: AppUser, snapshot_id: uuid.UUID) -> PublicationSnapshot:
    ctx = actor_context_for_user(actor)
    snapshot = None
    if ctx is not None:
        with rls_transaction(ctx):
            snapshot = PublicationSnapshot.objects.filter(pk=snapshot_id).first()
    if snapshot is None:
        raise NotFoundError("Figures not found.")
    return snapshot


@in_own_compartment
def recall_snapshot(actor: AppUser, snapshot_id: uuid.UUID, action: Action | None) -> PublicationSnapshot:
    """For someone who may still do ``action``, or discard a draft when it is None."""
    now = timezone.now()
    if action is None:
        _authorize_discard(actor, now)
    else:
        _authorize(actor, action, now)
    return find_snapshot(actor, snapshot_id)


def current_figures() -> list[PublicationSnapshot]:
    """The newest published figures of each source."""
    published = PublicationSnapshot.objects.filter(status=PublicationSnapshot.Status.PUBLISHED)
    newest = published.order_by("source").values("source").annotate(newest=Max("sequence")).values("newest")
    return list(published.filter(sequence__in=newest).order_by("title", "id"))


def remove_lapsed(now: datetime) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        drafts = PublicationSnapshot.objects.select_for_update(skip_locked=True).filter(
            status=PublicationSnapshot.Status.DRAFT, prepared_at__lte=now - DRAFT_LIFETIME
        )
        for snapshot in drafts.order_by("prepared_at", "pk")[:_LAPSE_BATCH]:
            snapshot.lapse()
