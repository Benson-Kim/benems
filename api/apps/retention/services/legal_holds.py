"""Legal holds: while one is open, nothing about that person may be erased."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from functools import partial

from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.filestore.holds import recall_removed
from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.domain.roles import SAFEGUARDING_CLEARED_ROLES, SensitivityTier
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize, load_actor
from apps.identity.services.compartments import bound_compartment, in_own_compartment
from apps.identity.services.custody import require_settled
from apps.identity.services.restore import record_tombstone
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.paging import OffsetPage, Page
from apps.platform.services.personal_data import Subject, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.hold_keys import hold_scope_key, manual_hold_key, origin_of, origin_tag
from apps.retention.models import ErasureRequest, LegalHold
from apps.retention.services.case_holds import keys_hidden_from
from apps.retention.services.held_erasures import block_erasures, has_erasure_begun, unblock_erasures
from apps.retention.services.locks import lock_holds
from apps.retention.services.own_data import context_about
from apps.retention.services.people import lock_person, same_person

ControlType = RestoreTombstone.ControlType
Origin = LegalHold.Origin


def is_held(subject_kind: str, subject_id: uuid.UUID) -> bool:
    return LegalHold.objects.filter(subject_kind=subject_kind, subject_id=subject_id, released_at__isnull=True).exists()


def _authorize_about(actor: AppUser, subject_kind: str, subject_id: uuid.UUID, now: datetime) -> PolicyDecision:
    """Nobody manages a hold on themselves."""
    return authorize(actor, Action.LEGAL_HOLD_MANAGE, context_about(actor, subject_kind, subject_id, now))


def _is_cleared(actor: AppUser, now: datetime) -> bool:
    """For safeguarding, under the grant this work is done with."""
    return any(
        grant.is_live(now) and (grant.has_safeguarding_grant or grant.role in SAFEGUARDING_CLEARED_ROLES)
        for grant in load_actor(actor).grants
    )


@in_own_compartment
def visible_reason(actor: AppUser, hold: LegalHold, *, now: datetime) -> str:
    """Safeguarding staff place holds too, so a reason is shown only to its author and to people cleared for that."""
    return hold.reason if hold.placed_by_id == actor.pk or _is_cleared(actor, now) else ""


def visible_placer_id(actor: AppUser, hold: LegalHold) -> uuid.UUID | None:
    """A hold that came with a report was placed by whoever made the report, and who that was is told nobody here."""
    return hold.placed_by_id if hold.hold_origin != Origin.SAFEGUARDING or hold.placed_by_id == actor.pk else None


def _audited_as(hold: LegalHold) -> dict[str, str]:
    """The mark that keeps an event about safeguarding from everyone who is not cleared for it."""
    marked = {"sensitivity": SensitivityTier.SAFEGUARDING.value} if hold.hold_origin == Origin.SAFEGUARDING else {}
    return {"hold_id": str(hold.pk), **marked}


def _control_details(hold: LegalHold) -> list[dict[str, str]]:
    """What a replay needs to tell this hold from the person's others. It is copied outside the database."""
    kept = {"retain_until": hold.retain_until.isoformat()} if hold.retain_until else {}
    return [{"hold_scope_key": hold.hold_scope_key, "hold_origin": origin_tag(hold.hold_origin), **kept}]


def lock_for_hold(subject_kind: str, subject_id: uuid.UUID) -> Subject:
    """Take this before any other lock, also before an account's. Runs as the system."""
    person = lock_person(subject_kind, subject_id)
    lock_holds()
    return person


def _place(
    actor: AppUser,
    person: Subject,
    subject_id: uuid.UUID,
    reason: str,
    *,
    now: datetime,
    origin: Origin,
    ref_id: str,
    retain_until: datetime | None,
) -> LegalHold:
    # Once recorded outside the database, a later restore carries the erasure out whatever happens here. A hold
    # after that would only bring back files that were removed for good.
    if has_erasure_begun(person.kind, person.every_id()):
        raise ConflictError("This person's erasure has already begun.")
    return _create(
        LegalHold(
            subject_kind=person.kind,
            subject_id=subject_id,
            hold_scope_key=hold_scope_key(origin, ref_id),
            hold_origin=origin,
            retain_until=retain_until,
            reason=reason.strip(),
            placed_by=actor,
            placed_at=now,
        ),
        person,
    )


def _record_placed(actor: AppUser, hold: LegalHold, decision: PolicyDecision) -> None:
    record_audit_event(
        action="legal_hold.place",
        resource_type=hold.subject_kind,
        resource_id=str(hold.subject_id),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata=_audited_as(hold),
    )


@contextmanager
def statutory_hold(
    actor: AppUser,
    decision: PolicyDecision,
    subject_kind: str,
    subject_id: uuid.UUID,
    reason: str,
    *,
    ref_id: str,
    retain_until: datetime,
    now: datetime,
) -> Iterator[None]:
    """Keep someone's records because the law says so, as part of the step that makes it say so.

    The person who takes that step needs no right to manage holds: ``decision`` is what let them take it. They hold
    ``lock_for_hold`` already. Everything else about the step happens inside the block, since the audit event for
    the hold comes last. Does nothing if the hold is already in place."""
    key = hold_scope_key(Origin.STATUTORY_AWARD, ref_id)
    with rls_transaction(SYSTEM_CONTEXT):
        placed = None
        if not LegalHold.objects.filter(
            subject_kind=subject_kind, subject_id=subject_id, hold_scope_key=key, released_at__isnull=True
        ).exists():
            placed = _place(
                actor,
                same_person(subject_kind, subject_id),
                subject_id,
                reason,
                now=now,
                origin=Origin.STATUTORY_AWARD,
                ref_id=ref_id,
                retain_until=retain_until,
            )
    yield
    if placed is not None:
        with rls_transaction(SYSTEM_CONTEXT):
            _record_placed(actor, placed, decision)


@in_own_compartment
def place_hold(
    actor: AppUser,
    subject_kind: str,
    subject_id: uuid.UUID,
    reason: str,
    *,
    now: datetime,
    origin: Origin = Origin.MANUAL,
    ref_id: str = "",
    retain_until: datetime | None = None,
) -> LegalHold:
    """``ref_id`` names the record the hold belongs to, for one that was not placed by hand."""
    decision = _authorize_about(actor, subject_kind, subject_id, now)
    if origin == Origin.SAFEGUARDING and not _is_cleared(actor, now):
        raise PermissionDeniedError("Only people cleared for safeguarding can place this hold.")
    if not reason.strip():
        raise ValidationError("A reason is required.")
    if (origin == Origin.MANUAL) != (ref_id == ""):
        raise ValueError("A hold names the record it belongs to, unless it was placed by hand.")
    if retain_until is not None and retain_until <= now:
        raise ValidationError("The date to keep records until must be in the future.")
    if registry.load_subject(subject_kind, subject_id) is None:
        raise NotFoundError("Person not found.")
    with rls_transaction(SYSTEM_CONTEXT):
        person = lock_for_hold(subject_kind, subject_id)
        hold = _place(
            actor, person, subject_id, reason, now=now, origin=origin, ref_id=ref_id, retain_until=retain_until
        )
        _record_placed(actor, hold, decision)
    return hold


def _create(hold: LegalHold, person: Subject) -> LegalHold:
    """Call holding the person's locks and the lock on holds."""
    try:
        with transaction.atomic():
            hold.save(force_insert=True)
    except IntegrityError:
        raise ConflictError("This person is already under this legal hold.") from None
    block_erasures(person)
    recall_removed({*person.every_id(), *person.records}, hold.placed_at)
    record_tombstone(
        ControlType.LEGAL_HOLD_PLACED,
        hold.subject_id,
        "",
        now=hold.placed_at,
        target_kind=hold.subject_kind,
        details=_control_details(hold),
    )
    return hold


def lock_for_case(subjects: Iterable[tuple[str, uuid.UUID]]) -> list[Subject]:
    """Everyone a case is about, locked in one fixed order. Call with system rights before any other lock."""
    people = [lock_person(kind, subject_id) for kind, subject_id in sorted(set(subjects))]
    lock_holds()
    return people


def hold_for_case(people: Iterable[Subject], case_id: uuid.UUID, reporter: AppUser, *, now: datetime) -> int:
    """Holds that come with a safeguarding report, which anyone may make. Call after ``lock_for_case``.

    Whoever makes the report gains no authority over holds. Nothing is written to the audit log here, because an event
    that names a person would tell them that a case exists. Someone whose erasure has begun can no longer be held."""
    placed = 0
    for person in people:
        if has_erasure_begun(person.kind, person.every_id()):
            continue
        _create(
            LegalHold(
                subject_kind=person.kind,
                subject_id=person.subject_id,
                hold_scope_key=hold_scope_key(Origin.SAFEGUARDING, str(case_id)),
                hold_origin=Origin.SAFEGUARDING,
                reason="Kept for an open case.",
                placed_by=reporter,
                placed_at=now,
            ),
            person,
        )
        placed += 1
    return placed


def _refuse_people_behind_the_erasure(actor: AppUser, person: Subject, now: datetime) -> None:
    """A waiting erasure runs once the hold ends, so ending it takes someone who did not ask for or approve it,
    nor was given the role just for this."""
    waiting = ErasureRequest.objects.filter(
        subject_kind=person.kind,
        subject_id__in=person.every_id(),
        status__in=[
            ErasureRequest.Status.REQUESTED,
            ErasureRequest.Status.APPROVED,
            ErasureRequest.Status.BLOCKED_BY_LEGAL_HOLD,
        ],
    )
    if waiting.filter(Q(requested_by=actor) | Q(decided_by=actor)).exists():
        raise PermissionDeniedError("You asked for or approved this person's erasure. Someone else must end the hold.")
    if waiting.exists():
        require_settled(actor, Action.LEGAL_HOLD_MANAGE, now=now)


@in_own_compartment
def release_hold(actor: AppUser, hold_id: uuid.UUID, *, now: datetime) -> LegalHold:
    authorize(actor, Action.LEGAL_HOLD_MANAGE, AuthorizationContext(now=now))
    with rls_transaction(SYSTEM_CONTEXT):
        found = LegalHold.objects.filter(pk=hold_id).exclude(hold_scope_key__in=keys_hidden_from(actor.pk)).first()
    if found is None or (found.hold_origin == Origin.SAFEGUARDING and not _is_cleared(actor, now)):
        raise NotFoundError("Legal hold not found.")
    decision = _authorize_about(actor, found.subject_kind, found.subject_id, now)
    with rls_transaction(SYSTEM_CONTEXT):
        person = lock_person(found.subject_kind, found.subject_id)
        hold = LegalHold.objects.select_for_update().get(pk=hold_id)
        _refuse_people_behind_the_erasure(actor, person, now)
        if hold.released_at is not None:
            raise ConflictError("This legal hold is already released.")
        if hold.retain_until is not None and now < hold.retain_until:
            raise ConflictError(
                "These records must be kept until a set date.", details={"retain_until": hold.retain_until.isoformat()}
            )
        hold.released_at = now
        hold.released_by = actor
        hold.save(update_fields=["released_at", "released_by"])
        record_tombstone(
            ControlType.LEGAL_HOLD_RELEASED,
            hold.subject_id,
            "",
            now=now,
            target_kind=hold.subject_kind,
            details=_control_details(hold),
        )
        resumed = unblock_erasures(person)
        record = partial(
            record_audit_event,
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
        )
        record(
            action="legal_hold.release",
            resource_type=hold.subject_kind,
            resource_id=str(hold.subject_id),
            metadata=_audited_as(hold),
        )
        for erasure in resumed:
            record(
                action="erasure.unblocked_after_hold",
                resource_type="erasure",
                resource_id=str(erasure.pk),
                metadata={
                    "subject_kind": erasure.subject_kind,
                    "subject_id": str(erasure.subject_id),
                    "status": erasure.status,
                },
            )
    return hold


def list_holds(actor: AppUser, page: Page, *, now: datetime) -> OffsetPage[LegalHold]:
    """Read with the actor's own rights, which leave out safeguarding holds unless they are cleared for them."""
    with bound_compartment(actor) as context, rls_transaction(context):
        authorize(actor, Action.LEGAL_HOLD_MANAGE, AuthorizationContext(now=now))
        others = LegalHold.objects.all()
        if not _is_cleared(actor, now):
            others = others.exclude(hold_origin=Origin.SAFEGUARDING)
        with rls_transaction(context.as_system()):
            own_ids = registry.own_ids(actor.pk)
            others = others.exclude(hold_scope_key__in=keys_hidden_from(actor.pk))
        for kind, own in own_ids.items():
            others = others.exclude(subject_kind=kind, subject_id__in=own)
        return page.of(others.order_by("-placed_at", "-id"))


def _named_in(control: RestoreTombstone) -> dict[str, str]:
    return next((item for item in control.details if "hold_scope_key" in item), {})


def _scope_key_of(control: RestoreTombstone) -> str:
    """A control without one is for a hold placed by hand, the only kind there was before they had keys."""
    return _named_in(control).get("hold_scope_key") or manual_hold_key()


def _origin_of(control: RestoreTombstone) -> str:
    named = _named_in(control)
    return origin_of(named["hold_origin"]) if "hold_origin" in named else Origin.MANUAL


def replay_hold(control: RestoreTombstone, now: datetime) -> bool:
    key, named = _scope_key_of(control), _named_in(control)
    releases = RestoreTombstone.objects.filter(
        control_type=ControlType.LEGAL_HOLD_RELEASED,
        target_id=control.target_id,
        target_kind=control.target_kind,
        applied_at__gte=control.applied_at,
    )
    standing = LegalHold.objects.filter(
        subject_kind=control.target_kind, subject_id=control.target_id, hold_scope_key=key, released_at__isnull=True
    )
    if any(_scope_key_of(release) == key for release in releases) or standing.exists():
        return False
    LegalHold.objects.create(
        subject_kind=control.target_kind,
        subject_id=control.target_id,
        hold_scope_key=key,
        hold_origin=_origin_of(control),
        retain_until=datetime.fromisoformat(named["retain_until"]) if "retain_until" in named else None,
        reason="Re-applied after a restore.",
        placed_at=control.applied_at,
    )
    block_erasures(same_person(control.target_kind, control.target_id))
    return True


def replay_release(control: RestoreTombstone, now: datetime) -> bool:
    ended = LegalHold.objects.filter(
        subject_kind=control.target_kind,
        subject_id=control.target_id,
        hold_scope_key=_scope_key_of(control),
        released_at__isnull=True,
        placed_at__lte=control.applied_at,
    ).update(released_at=control.applied_at)
    if ended:
        unblock_erasures(same_person(control.target_kind, control.target_id))
    return bool(ended)
