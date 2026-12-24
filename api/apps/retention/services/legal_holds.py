"""Legal holds: while one is open, nothing about that person may be erased."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize, load_actor
from apps.identity.services.custody import require_settled
from apps.identity.services.restore import record_tombstone
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.paging import OffsetPage, Page
from apps.platform.services.personal_data import registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import ErasureRequest, LegalHold
from apps.retention.services.locks import lock_holds, lock_subject
from apps.retention.services.own_data import context_about

ControlType = RestoreTombstone.ControlType


def is_held(subject_kind: str, subject_id: uuid.UUID) -> bool:
    return LegalHold.objects.filter(subject_kind=subject_kind, subject_id=subject_id, released_at__isnull=True).exists()


def _authorize_about(actor: AppUser, subject_kind: str, subject_id: uuid.UUID, now: datetime) -> PolicyDecision:
    """Nobody manages a hold on themselves."""
    return authorize(actor, Action.LEGAL_HOLD_MANAGE, context_about(actor, subject_kind, subject_id, now))


def visible_reason(actor: AppUser, hold: LegalHold, *, now: datetime) -> str:
    """Safeguarding staff place holds too, so a reason is shown only to its author and to people cleared for that."""
    cleared = any(grant.is_live(now) and grant.has_safeguarding_grant for grant in load_actor(actor).grants)
    return hold.reason if cleared or hold.placed_by_id == actor.pk else ""


def _ids_an_erasure_may_use(subject_kind: str, subject_id: uuid.UUID) -> set[uuid.UUID]:
    """An erasure may have been asked for under any record of the same person."""
    person = registry.load_subject(subject_kind, subject_id)
    return {subject_id, *(person.every_id() if person else ())}


def place_hold(actor: AppUser, subject_kind: str, subject_id: uuid.UUID, reason: str, *, now: datetime) -> LegalHold:
    decision = _authorize_about(actor, subject_kind, subject_id, now)
    if not reason.strip():
        raise ValidationError("A reason is required.")
    if registry.load_subject(subject_kind, subject_id) is None:
        raise NotFoundError("Person not found.")
    with rls_transaction(SYSTEM_CONTEXT):
        lock_subject(subject_kind, subject_id)
        lock_holds()
        # Once recorded outside the database, a later restore carries the erasure out whatever happens here.
        if ErasureRequest.objects.filter(
            subject_kind=subject_kind,
            subject_id__in=_ids_an_erasure_may_use(subject_kind, subject_id),
            status=ErasureRequest.Status.RECORDED,
        ).exists():
            raise ConflictError("This person's erasure has already begun.")
        try:
            with transaction.atomic():
                hold = LegalHold.objects.create(
                    subject_kind=subject_kind,
                    subject_id=subject_id,
                    reason=reason.strip(),
                    placed_by=actor,
                    placed_at=now,
                )
        except IntegrityError:
            raise ConflictError("This person is already under a legal hold.") from None
        record_tombstone(ControlType.LEGAL_HOLD_PLACED, subject_id, "", now=now, target_kind=subject_kind)
        record_audit_event(
            action="legal_hold.place",
            resource_type=subject_kind,
            resource_id=str(subject_id),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"hold_id": str(hold.pk)},
        )
    return hold


def _refuse_people_behind_the_erasure(actor: AppUser, hold: LegalHold, now: datetime) -> None:
    """A waiting erasure runs once the hold ends, so ending it takes someone who did not ask for or approve it,
    nor was given the role just for this."""
    waiting = ErasureRequest.objects.filter(
        subject_kind=hold.subject_kind,
        subject_id__in=_ids_an_erasure_may_use(hold.subject_kind, hold.subject_id),
        status__in=[ErasureRequest.Status.REQUESTED, ErasureRequest.Status.APPROVED],
    )
    if waiting.filter(Q(requested_by=actor) | Q(decided_by=actor)).exists():
        raise PermissionDeniedError("You asked for or approved this person's erasure. Someone else must end the hold.")
    if waiting.exists():
        require_settled(actor, Action.LEGAL_HOLD_MANAGE, now=now)


def release_hold(actor: AppUser, hold_id: uuid.UUID, *, now: datetime) -> LegalHold:
    authorize(actor, Action.LEGAL_HOLD_MANAGE, AuthorizationContext(now=now))
    with rls_transaction(SYSTEM_CONTEXT):
        found = LegalHold.objects.filter(pk=hold_id).first()
    if found is None:
        raise NotFoundError("Legal hold not found.")
    decision = _authorize_about(actor, found.subject_kind, found.subject_id, now)
    with rls_transaction(SYSTEM_CONTEXT):
        lock_subject(found.subject_kind, found.subject_id)
        hold = LegalHold.objects.select_for_update().get(pk=hold_id)
        _refuse_people_behind_the_erasure(actor, hold, now)
        if hold.released_at is not None:
            raise ConflictError("This legal hold is already released.")
        hold.released_at = now
        hold.released_by = actor
        hold.save(update_fields=["released_at", "released_by"])
        record_tombstone(ControlType.LEGAL_HOLD_RELEASED, hold.subject_id, "", now=now, target_kind=hold.subject_kind)
        record_audit_event(
            action="legal_hold.release",
            resource_type=hold.subject_kind,
            resource_id=str(hold.subject_id),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"hold_id": str(hold.pk)},
        )
    return hold


def list_holds(actor: AppUser, page: Page, *, now: datetime) -> OffsetPage[LegalHold]:
    authorize(actor, Action.LEGAL_HOLD_MANAGE, AuthorizationContext(now=now))
    with rls_transaction(SYSTEM_CONTEXT):
        others = LegalHold.objects.all()
        for kind, own in registry.own_ids(actor.pk).items():
            others = others.exclude(subject_kind=kind, subject_id__in=own)
        return page.of(others.order_by("-placed_at", "-id"))


def replay_hold(control: RestoreTombstone, now: datetime) -> bool:
    released_since = RestoreTombstone.objects.filter(
        control_type=ControlType.LEGAL_HOLD_RELEASED,
        target_id=control.target_id,
        target_kind=control.target_kind,
        applied_at__gte=control.applied_at,
    )
    if released_since.exists() or is_held(control.target_kind, control.target_id):
        return False
    LegalHold.objects.create(
        subject_kind=control.target_kind,
        subject_id=control.target_id,
        reason="Re-applied after a restore.",
        placed_at=control.applied_at,
    )
    return True


def replay_release(control: RestoreTombstone, now: datetime) -> bool:
    ended = LegalHold.objects.filter(
        subject_kind=control.target_kind,
        subject_id=control.target_id,
        released_at__isnull=True,
        placed_at__lte=control.applied_at,
    ).update(released_at=control.applied_at)
    return bool(ended)
