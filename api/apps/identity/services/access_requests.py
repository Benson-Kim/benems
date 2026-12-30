"""Access and renewal requests: any signed-in person may ask; an access administrator decides."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.models import AccessRequest, AppUser
from apps.identity.services.authorization import acting_role, authorize, require_current
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.locking import lock_accounts
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.domain.text import has_hidden_characters, is_app_path
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import OffsetPage, Page
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction

MIN_REASON_LENGTH = 10
Kind = AccessRequest.Kind
Status = AccessRequest.Status


@dataclass(frozen=True, slots=True)
class AccessRequestSubmission:
    kind: AccessRequest.Kind
    reason: str
    path: str
    refusal: str = ""


def submit_access_request(
    requester: AppUser, submission: AccessRequestSubmission, *, now: datetime | None = None
) -> AccessRequest:
    now = now or timezone.now()
    reason = submission.reason.strip()
    if len(reason) < MIN_REASON_LENGTH:
        raise ValidationError(f"Give a reason of at least {MIN_REASON_LENGTH} characters.")
    if not is_app_path(submission.path):
        raise ValidationError("path must be a page path within the app.")
    if has_hidden_characters(reason) or has_hidden_characters(submission.refusal):
        raise ValidationError("Text must not contain control or invisible formatting characters.")
    with rls_transaction(SYSTEM_CONTEXT):
        try:
            with transaction.atomic():
                item = AccessRequest.objects.create(
                    requester=requester,
                    kind=submission.kind,
                    reason=reason,
                    path=submission.path,
                    refusal=submission.refusal.strip(),
                    created_at=now,
                )
        except IntegrityError:
            raise ConflictError("You already have an open request for this page.") from None
        enqueue_outbox_event("identity.access_requested", {"request_id": str(item.pk)})
        record_audit_event(
            action="access_request.submit",
            resource_type="access_request",
            resource_id=str(item.pk),
            outcome="success",
            actor_id=requester.pk,
            metadata={"kind": item.kind},
        )
    return item


def _decide(
    actor: AppUser, request_id: uuid.UUID, status: AccessRequest.Status, note: str, now: datetime | None
) -> AccessRequest:
    now = now or timezone.now()
    if not note.strip():
        raise ValidationError("A note is required.")
    with rls_transaction(SYSTEM_CONTEXT):
        decider = require_current(actor, lock_accounts(actor.pk).get(actor.pk))
        decision = authorize(decider, Action.ACCESS_REQUEST_DECIDE, AuthorizationContext(now=now))
        item = (
            AccessRequest.objects.select_for_update(of=("self",))
            .select_related("requester")
            .filter(pk=request_id)
            .first()
        )
        if item is None:
            raise NotFoundError("Access request not found.")
        item.decide(decider, status, note.strip(), now)
        enqueue_outbox_event("identity.access_request_decided", {"request_id": str(item.pk), "status": item.status})
        record_audit_event(
            action=f"access_request.{status.value}",
            resource_type="access_request",
            resource_id=str(item.pk),
            outcome="success",
            actor_id=decider.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"requester_id": str(item.requester_id), "kind": item.kind},
        )
    return item


@in_own_compartment
def resolve_access_request(
    actor: AppUser, request_id: uuid.UUID, note: str, *, now: datetime | None = None
) -> AccessRequest:
    return _decide(actor, request_id, Status.RESOLVED, note, now)


@in_own_compartment
def decline_access_request(
    actor: AppUser, request_id: uuid.UUID, note: str, *, now: datetime | None = None
) -> AccessRequest:
    return _decide(actor, request_id, Status.DECLINED, note, now)


@in_own_compartment
def list_access_requests(
    actor: AppUser, page: Page, *, status: AccessRequest.Status | None = None, now: datetime | None = None
) -> OffsetPage[AccessRequest]:
    # Reasons are free text that can hold personal details, so only those who decide may read them.
    authorize(actor, Action.ACCESS_REQUEST_DECIDE, AuthorizationContext(now=now or timezone.now()))
    with rls_transaction(SYSTEM_CONTEXT):
        items = AccessRequest.objects.select_related("requester").order_by("-created_at", "-id")
        if status is not None:
            items = items.filter(status=status)
        return page.of(items)


def list_own_access_requests(requester: AppUser, page: Page) -> OffsetPage[AccessRequest]:
    """The requester's own requests, read under their own row-level security context."""
    ctx = actor_context_for_user(requester)
    if ctx is None:
        return OffsetPage([], None)
    with rls_transaction(ctx):
        own = AccessRequest.objects.select_related("requester").filter(requester=requester)
        return page.of(own.order_by("-created_at", "-id"))
