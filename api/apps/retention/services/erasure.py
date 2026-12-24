"""Erasing one person's data in two steps.

The first step records the erasure in the database and in the store outside it. Only then does the second
redact, so a restore can never bring the person back unnoticed. Everything that could refuse is
checked before the first step, because its record cannot be withdrawn. Either step can be run again.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import datetime

from django.db import IntegrityError, transaction

from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize
from apps.identity.services.custody import require_independent, require_still_trusted
from apps.identity.services.restore import record_tombstone
from apps.imports.services.erased_identities import identities_of, remember_erased
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.durable_store import DurableStore
from apps.platform.services.paging import OffsetPage, Page
from apps.platform.services.personal_data import Subject, registry
from apps.platform.services.restore_controls import export_control
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import ErasureRequest, SubjectKey
from apps.retention.services.legal_holds import is_held
from apps.retention.services.locks import lock_subject
from apps.retention.services.own_data import context_about
from apps.retention.services.subject_keys import destroy_subject_key

Status = ErasureRequest.Status
_MERGED = "merged_id"
_RECORD = "record_id"


def _same_person(subject_kind: str, subject_id: uuid.UUID, recorded: Iterable[Mapping[str, str]] = ()) -> Subject:
    """With the merged records and the records about them that the database knows, and those ``recorded`` with an
    erasure, which a backup may lack or not connect to them."""
    recorded = list(recorded)
    merged = frozenset(uuid.UUID(item[_MERGED]) for item in recorded if _MERGED in item)
    records = frozenset(uuid.UUID(item[_RECORD]) for item in recorded if _RECORD in item)
    subject = registry.load_subject(subject_kind, subject_id) or registry.recognise(subject_kind, subject_id, records)
    return replace(subject, merged=subject.merged | merged, records=subject.records | records)


def _lock(subject: Subject) -> None:
    for one in subject.every_id():
        lock_subject(subject.kind, one)


def _lock_person(subject_kind: str, subject_id: uuid.UUID) -> Subject:
    """Joining two records takes these locks too, so one joined while this waited is loaded and locked as well."""
    subject = _same_person(subject_kind, subject_id)
    while True:
        _lock(subject)
        current = _same_person(subject_kind, subject_id)
        if current.every_id() == subject.every_id():
            return current
        subject = current


def _refuse_if_held(subject: Subject) -> None:
    if any(is_held(subject.kind, one) for one in subject.every_id()):
        raise ConflictError("This person is under a legal hold; nothing about them may be erased.")


def _refuse_open_account(subject_kind: str, subject_id: uuid.UUID) -> None:
    if subject_kind == "user" and AppUser.objects.filter(pk=subject_id, is_active=True).exists():
        raise ConflictError("Disable this account before erasing it.")


def request_erasure(
    actor: AppUser, subject_kind: str, subject_id: uuid.UUID, reason: str, *, now: datetime
) -> ErasureRequest:
    decision = authorize(
        actor,
        Action.ERASURE_REQUEST,
        context_about(actor, subject_kind, subject_id, now),
    )
    if not reason.strip():
        raise ValidationError("A reason is required.")
    if not registry.knows(subject_kind):
        raise ValidationError("This kind of person cannot be erased here.")
    if registry.load_subject(subject_kind, subject_id) is None:
        raise NotFoundError("Person not found.")
    with rls_transaction(SYSTEM_CONTEXT):
        subject = _lock_person(subject_kind, subject_id)
        _refuse_if_held(subject)
        _refuse_open_account(subject_kind, subject_id)
        try:
            with transaction.atomic():
                erasure = ErasureRequest.objects.create(
                    subject_kind=subject_kind,
                    subject_id=subject_id,
                    reason=reason.strip(),
                    requested_by=actor,
                    created_at=now,
                )
        except IntegrityError:
            raise ConflictError("This person already has an open erasure request.") from None
        _audit(erasure, "erasure.request", actor, acting_role(decision), decision.policy_id)
    return erasure


def _audit(
    erasure: ErasureRequest,
    action: str,
    actor: AppUser | None,
    role: str,
    policy_id: str,
    counts: dict[str, int] | None = None,
) -> None:
    record_audit_event(
        action=action,
        resource_type="erasure",
        resource_id=str(erasure.pk),
        outcome="success",
        actor_id=actor.pk if actor else None,
        actor_role=role,
        policy_id=policy_id,
        metadata={
            "subject_kind": erasure.subject_kind,
            "subject_id": str(erasure.subject_id),
            **({"records": counts} if counts is not None else {}),
        },
    )


def decide_erasure(actor: AppUser, request_id: uuid.UUID, *, approve: bool, now: datetime) -> ErasureRequest:
    with rls_transaction(SYSTEM_CONTEXT):
        erasure = ErasureRequest.objects.select_related("requested_by").filter(pk=request_id).first()
    if erasure is None:
        raise NotFoundError("Erasure request not found.")
    decision = authorize(
        actor,
        Action.ERASURE_DECIDE,
        context_about(actor, erasure.subject_kind, erasure.subject_id, now),
    )
    if approve:
        require_independent(actor, Action.ERASURE_DECIDE, erasure.requested_by, Action.ERASURE_REQUEST, now=now)
    with rls_transaction(SYSTEM_CONTEXT):
        subject = _lock_person(erasure.subject_kind, erasure.subject_id)
        erasure = ErasureRequest.objects.select_for_update().get(pk=request_id)
        if approve:
            require_still_trusted(erasure.requested_by)
            _refuse_if_held(subject)
        erasure.decide(actor, Status.APPROVED if approve else Status.REJECTED, now)
        _audit(
            erasure,
            "erasure.approve" if approve else "erasure.reject",
            actor,
            acting_role(decision),
            decision.policy_id,
        )
    return erasure


def list_erasures(actor: AppUser, page: Page, *, now: datetime) -> OffsetPage[ErasureRequest]:
    authorize(actor, Action.ERASURE_REQUEST, AuthorizationContext(now=now))
    with rls_transaction(SYSTEM_CONTEXT):
        return page.of(ErasureRequest.objects.order_by("-created_at", "-id"))


def _record(request_id: uuid.UUID, now: datetime) -> RestoreTombstone:
    """The first step, inside the database."""
    unclassified = registry.unclassified()
    if unclassified:
        raise ConflictError(
            "Some stored fields are not classified, so an erasure could miss data.", details={"fields": unclassified}
        )
    with rls_transaction(SYSTEM_CONTEXT):
        subject_kind, subject_id = ErasureRequest.objects.values_list("subject_kind", "subject_id").get(pk=request_id)
        subject = _lock_person(subject_kind, subject_id)
        erasure = ErasureRequest.objects.select_for_update().get(pk=request_id)
        if erasure.control_id is not None:
            return RestoreTombstone.objects.get(pk=erasure.control_id)
        if erasure.status != Status.APPROVED:
            raise ConflictError("This erasure request is not approved.")
        _refuse_if_held(subject)
        _refuse_open_account(subject_kind, subject_id)
        control = record_tombstone(
            RestoreTombstone.ControlType.SUBJECT_ERASED,
            subject_id,
            "",
            now=now,
            target_kind=subject_kind,
            details=[
                *(identity for one in subject.every_id() for identity in identities_of(one)),
                *({_MERGED: str(one)} for one in subject.every_id() if one != subject_id),
                *({_RECORD: str(one)} for one in sorted(subject.records)),
            ],
        )
        erasure.status = Status.RECORDED
        erasure.control_id = control.pk
        erasure.save(update_fields=["status", "control_id"])
        return control


def _erase_everywhere(control: RestoreTombstone, now: datetime) -> dict[str, int]:
    subject = _same_person(control.target_kind, control.target_id, control.details)
    counts: Counter[str] = Counter()
    for person in subject.for_each_id():
        counts.update(registry.erase(person))
    # Records first and keys last: writers lock a person's record before they seal text about them.
    for one in subject.every_id():
        destroy_subject_key(subject.kind, one, now=now)
    return dict(counts)


def run_erasure(request_id: uuid.UUID, store: DurableStore, *, now: datetime) -> ErasureRequest:
    """Carry out an approved request, or finish one that stopped halfway."""
    control = _record(request_id, now)
    export_control(control, store, now=now)
    with rls_transaction(SYSTEM_CONTEXT):
        _lock(_same_person(control.target_kind, control.target_id, control.details))
        erasure = ErasureRequest.objects.select_for_update().get(pk=request_id)
        if erasure.status == Status.COMPLETED:
            return erasure
        counts = _erase_everywhere(control, now)
        # The person's own declarations redact this row too, so it is read again before the last change.
        erasure.refresh_from_db()
        erasure.status = Status.COMPLETED
        erasure.completed_at = now
        erasure.save(update_fields=["status", "completed_at"])
        _audit(erasure, "erasure.complete", None, "system", "", counts)
    return erasure


def require_not_erased(subject_kind: str, subject_ids: Iterable[uuid.UUID]) -> None:
    """For joining records of one person: refused once the erasure of any of them has begun.

    Call it inside the transaction, before locking the records themselves. An erasure takes its locks in that
    order too, and waits until the caller's transaction ends."""
    ids = sorted(set(subject_ids))
    with rls_transaction(SYSTEM_CONTEXT):
        for one in ids:
            lock_subject(subject_kind, one)
        begun = ErasureRequest.objects.filter(
            subject_kind=subject_kind, subject_id__in=ids, status__in=[Status.RECORDED, Status.COMPLETED]
        )
        # A restore can bring back an erasure without the request that led to it.
        destroyed = SubjectKey.objects.filter(subject_kind=subject_kind, subject_id__in=ids, destroyed_at__isnull=False)
        if begun.exists() or destroyed.exists():
            raise ConflictError("The erasure of one of these records has begun; they cannot be joined.")


def approved_erasures() -> list[uuid.UUID]:
    with rls_transaction(SYSTEM_CONTEXT):
        waiting = ErasureRequest.objects.filter(status__in=[Status.APPROVED, Status.RECORDED])
        return list(waiting.order_by("decided_at", "id").values_list("pk", flat=True))


def replay_erasure(control: RestoreTombstone, now: datetime) -> bool:
    """Erase again what a restore brought back. A key destroyed since then marks an erasure this copy already has."""
    if not registry.knows(control.target_kind):
        raise RuntimeError(f"Nothing here can erase a {control.target_kind!r}.")
    done = SubjectKey.objects.filter(
        subject_kind=control.target_kind, subject_id=control.target_id, destroyed_at__gte=control.applied_at
    )
    if done.exists():
        return False
    identities = [item for item in control.details if item.keys().isdisjoint({_MERGED, _RECORD})]
    remember_erased(control.target_id, identities, now=now)
    _erase_everywhere(control, now)
    return True
