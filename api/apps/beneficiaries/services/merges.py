"""Merging a duplicate beneficiary into another record. One person asks, another decides."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import cast

from django.db import IntegrityError, transaction
from django.db.models import Model, Q, QuerySet
from django.utils import timezone

from apps.beneficiaries.models import (
    Beneficiary,
    BeneficiaryMergeRequest,
    BeneficiaryObservation,
    FamilyMember,
    FamilyNote,
    MergeRequestStatus,
)
from apps.beneficiaries.services.access import authorize_on, lock_pair, not_about, read_subject
from apps.beneficiaries.services.birth_details import follow_account
from apps.beneficiaries.services.merge_steps import merge_checks, merge_steps, move, register_merge_step
from apps.beneficiaries.services.people import attach_accounts, usable_account
from apps.beneficiaries.services.records import require_linkable
from apps.identity.domain.policy import Action, PolicyDecision, has_role_for
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, load_actor
from apps.platform.domain.errors import ConflictError, NotFoundError, PreconditionFailedError, ValidationError
from apps.platform.records import breaks
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.schools.services.access import acting_as, reach_for

_QUEUE_ORDER = Keyset("beneficiary-merges", ("-created_at", "-id"))


def _yield_primary_contact(source: Beneficiary, target: Beneficiary, now: datetime) -> list[uuid.UUID]:
    """The target's primary contact stays. The source's becomes an ordinary relative and is returned."""
    if not target.family_members.filter(is_primary_contact=True).exists():
        return []
    yielding = list(source.family_members.filter(is_primary_contact=True))
    for member in yielding:
        member.is_primary_contact = False
        member.save_revision(("is_primary_contact",), now)
    return [member.pk for member in yielding]


register_merge_step(
    "family_members", lambda source, target: move(FamilyMember.objects.filter(beneficiary=source), target)
)
register_merge_step("family_notes", lambda source, target: move(FamilyNote.objects.filter(beneficiary=source), target))
register_merge_step(
    "observations", lambda source, target: move(BeneficiaryObservation.objects.filter(beneficiary=source), target)
)


def _require_mergeable(source: Beneficiary, target: Beneficiary) -> None:
    if source.pk == target.pk:
        raise ValidationError("A beneficiary record cannot be merged with itself.")
    if any(item.merged_into_id is not None for item in (source, target)):
        raise ConflictError("One of these records was already merged into another one.")
    if any(item.archived_at is not None for item in (source, target)):
        raise ConflictError("Restore both records before merging them.")
    if source.merged_sources.exists():
        raise ConflictError("Other records were merged into this one, so it must be the record you keep.")
    if source.user_id is not None and target.user_id is not None:
        raise ConflictError("Both records are linked to an account. Unlink one before merging.")
    with rls_transaction(SYSTEM_CONTEXT):
        for _, check in merge_checks():
            check(source, target)


def _require_account_may_move(actor: AppUser, source: Beneficiary, target: Beneficiary, now: datetime) -> None:
    """Moving the duplicate's account links it to the kept record, so it takes what linking takes."""
    if source.user_id is None:
        return
    for record in (source, target):
        authorize_on(actor, Action.BENEFICIARY_LINK_ACCOUNT, record, now)
    try:
        require_linkable(actor, usable_account(source.user_id), now)
    except ValidationError:
        raise ConflictError(
            "The account linked to the duplicate cannot move to the record you keep. Unlink it before merging."
        ) from None


def _record(
    action: str, item: BeneficiaryMergeRequest, actor: AppUser, decision: PolicyDecision, **metadata: object
) -> None:
    guard_sensitive_read(actor_id=actor.pk, resource_type="beneficiary", record_ids=[item.source_id, item.target_id])
    record_audit_event(
        action=action,
        resource_type="beneficiary_merge",
        resource_id=str(item.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={"source_id": str(item.source_id), "target_id": str(item.target_id), **metadata},
    )


def _lapse_stale_request(source: Beneficiary, now: datetime) -> None:
    """Clear a request nobody can act on any more. It may name a record the caller cannot see, so this runs
    as the system. The caller holds the source."""
    with rls_transaction(SYSTEM_CONTEXT):
        pending = (
            BeneficiaryMergeRequest.objects.filter(source=source, status=MergeRequestStatus.PENDING)
            .select_related("source", "target")
            .first()
        )
        if pending is not None and pending.is_stale():
            pending.lapse(now)


def request_merge(
    actor: AppUser,
    source_id: uuid.UUID,
    target_id: uuid.UUID,
    *,
    source_version: int,
    target_version: int,
    reason: str,
    now: datetime | None = None,
) -> BeneficiaryMergeRequest:
    now = now or timezone.now()
    if source_id == target_id:
        raise ValidationError("A beneficiary record cannot be merged with itself.")
    if not reason.strip():
        raise ValidationError("Give the reason for merging these records.")
    with acting_as(actor):
        source, target, decision = lock_pair(actor, Action.BENEFICIARY_EDIT, source_id, target_id, now, to_join=True)
        if (source.version, target.version) != (source_version, target_version):
            raise PreconditionFailedError()
        _require_mergeable(source, target)
        _lapse_stale_request(source, now)
        try:
            with transaction.atomic():
                item = BeneficiaryMergeRequest.objects.create(
                    source=source,
                    target=target,
                    source_version=source.version,
                    target_version=target.version,
                    reason=reason.strip(),
                    requested_by=actor,
                    created_at=now,
                )
        except IntegrityError as error:
            if not breaks(error, "beneficiaries_merge_one_pending"):
                raise
            raise ConflictError("A merge of this record is already waiting for a decision.") from None
        enqueue_outbox_event("beneficiary.merge_requested", {"merge_request_id": str(item.pk)})
        _record("beneficiary.merge_request", item, actor, decision)
    return item


def _visible_requests(actor: AppUser, now: datetime) -> QuerySet[BeneficiaryMergeRequest]:
    """Requests whose two records are both in the actor's schools, and neither is the actor's own."""
    reach = reach_for(actor, Action.BENEFICIARY_VIEW, now)
    return (
        BeneficiaryMergeRequest.objects.filter(reach.filter("source__school_id"), reach.filter("target__school_id"))
        .filter(not_about(actor, "source"), not_about(actor, "target"))
        .select_related("source", "target")
    )


def _find_request(actor: AppUser, request_id: uuid.UUID, now: datetime) -> BeneficiaryMergeRequest:
    item = _visible_requests(actor, now).filter(pk=request_id).first()
    if item is None:
        raise NotFoundError("Merge request not found.")
    return item


def may_read_who_asked(actor: AppUser, *, now: datetime | None = None) -> bool:
    """For those who ask for merges or decide them. Others see the request without its author."""
    return has_role_for(load_actor(actor), Action.BENEFICIARY_EDIT, now or timezone.now())


def get_merge_request(actor: AppUser, request_id: uuid.UUID, *, now: datetime | None = None) -> BeneficiaryMergeRequest:
    with acting_as(actor):
        item = _find_request(actor, request_id, now or timezone.now())
        attach_accounts([item], "requested_by")
        return item


def tables_about_a_beneficiary() -> set[type[Model]]:
    return {
        cast("type[Model]", relation.related_model)
        for relation in Beneficiary._meta.related_objects
        if relation.field.name == "beneficiary"
    }


def _left_behind(source: Beneficiary) -> dict[str, int]:
    """How many rows stay on the source, by table: append-only history, and what the target already has."""
    counts = {
        table._meta.model_name: table._default_manager.filter(beneficiary=source).count()
        for table in tables_about_a_beneficiary()
    }
    return {str(name): count for name, count in counts.items() if count}


def _reparent(
    item: BeneficiaryMergeRequest, actor: AppUser, source: Beneficiary, target: Beneficiary, now: datetime
) -> dict[str, int]:
    """Move every row that may change and archive the source with a pointer to the target. What moved is kept
    on the request; returns what stayed."""
    with rls_transaction(SYSTEM_CONTEXT):
        moved = {"yielded_primary_contact": _yield_primary_contact(source, target, now)}
        moved |= {name: step(source, target) for name, step in merge_steps()}
        linked = source.user
        moved["account"] = [linked.pk] if linked else []
        source.user = None
        source.archived_at = now
        source.archived_by = actor
        source.archive_reason = "Merged as a duplicate."
        source.merged_into = target
        # Its append-only history is read through the target, so the same people must be able to see it.
        source.school = target.school
        source.save_revision(("user", "archived_at", "archived_by", "archive_reason", "merged_into", "school"), now)
        # The target gains the moved rows even when no account moves, so its version always advances.
        target.user = linked or target.user
        target.save_revision(("user",), now)
        if linked:
            follow_account(target, actor, now)
        item.moved = {name: [str(pk) for pk in ids] for name, ids in moved.items()}
        item.save(update_fields=["moved"])
        return _left_behind(source)


def approve_merge(
    actor: AppUser, request_id: uuid.UUID, *, note: str = "", now: datetime | None = None
) -> BeneficiaryMergeRequest:
    now = now or timezone.now()
    with acting_as(actor):
        found = _find_request(actor, request_id, now)
        source, target, decision = lock_pair(
            actor, Action.BENEFICIARY_DECIDE_MERGE, found.source_id, found.target_id, now, to_join=True
        )
        # Read again under the locks: another approver may have decided while this one waited.
        item = _find_request(actor, request_id, now)
        item.decide(actor, MergeRequestStatus.APPROVED, note, now)
        _require_mergeable(source, target)
        if (source.version, target.version) != (item.source_version, item.target_version):
            raise ConflictError("One of these records changed after the merge was requested. Ask for it again.")
        _require_account_may_move(actor, source, target, now)
        from_school_id = source.school_id
        left_behind = _reparent(item, actor, source, target, now)
        enqueue_outbox_event(
            "beneficiary.merged", {"source_id": str(source.pk), "target_id": str(target.pk), "merge_id": str(item.pk)}
        )
        _record(
            "beneficiary.merge",
            item,
            actor,
            decision,
            requested_by=str(item.requested_by_id),
            from_school_id=str(from_school_id),
            moved={name: len(ids) for name, ids in item.moved.items()},
            left_behind=left_behind,
            account_id=next(iter(item.moved["account"]), ""),
        )
    return _with_current_records(item, source, target)


def _with_current_records(
    item: BeneficiaryMergeRequest, source: Beneficiary, target: Beneficiary
) -> BeneficiaryMergeRequest:
    item.source, item.target = source, target
    attach_accounts([item], "requested_by")
    return item


def reject_merge(
    actor: AppUser, request_id: uuid.UUID, note: str, *, now: datetime | None = None
) -> BeneficiaryMergeRequest:
    now = now or timezone.now()
    with acting_as(actor):
        found = _find_request(actor, request_id, now)
        source, target, decision = lock_pair(
            actor, Action.BENEFICIARY_DECIDE_MERGE, found.source_id, found.target_id, now
        )
        item = _find_request(actor, request_id, now)
        item.decide(actor, MergeRequestStatus.REJECTED, note, now)
        _record("beneficiary.merge_reject", item, actor, decision, requested_by=str(item.requested_by_id))
    return _with_current_records(item, source, target)


def list_merge_requests(
    actor: AppUser,
    *,
    beneficiary_id: uuid.UUID | None = None,
    status: MergeRequestStatus | None = None,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[BeneficiaryMergeRequest]:
    now = now or timezone.now()
    with acting_as(actor):
        rows = _visible_requests(actor, now)
        if beneficiary_id is not None:
            read_subject(actor, Action.BENEFICIARY_VIEW, beneficiary_id, now)
            rows = rows.filter(Q(source_id=beneficiary_id) | Q(target_id=beneficiary_id))
        if status is not None:
            rows = rows.filter(status=status)
        page = cursor_page(rows, _QUEUE_ORDER, cursor=cursor, limit=limit)
        attach_accounts(page.items, "requested_by")
        return page
