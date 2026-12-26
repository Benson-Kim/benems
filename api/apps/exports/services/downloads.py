"""Handing a finished export to the person who asked for it, and to nobody else."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.utils import timezone

from apps.exports.domain.datasets import Sensitivity
from apps.exports.models import Export
from apps.exports.services.coverage import Coverage
from apps.exports.services.requests import scopes_of, source_of
from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role
from apps.identity.services.compartments import in_own_compartment
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read


def find_own_export(actor: AppUser, export_id: uuid.UUID) -> Export:
    ctx = actor_context_for_user(actor)
    if ctx is None:
        raise NotFoundError("Export not found.")
    with rls_transaction(ctx):
        export = Export.objects.filter(pk=export_id, requested_by=actor).first()
    if export is None:
        raise NotFoundError("Export not found.")
    return export


def _require_access(actor: AppUser, export: Export, now: datetime) -> PolicyDecision:
    """Access is judged as it is today, not as it was when the export was requested or approved."""
    with rls_transaction(SYSTEM_CONTEXT):
        scopes = scopes_of(export)
    try:
        coverage = Coverage(actor, Action.EXPORT_REQUEST, source_of(export), Sensitivity(export.sensitivity), now)
        return coverage.require_all(scopes)
    except (PermissionDeniedError, NotFoundError) as refusal:
        raise PermissionDeniedError(
            "Your access has changed since this export was made. Request a new one.", details=refusal.details
        ) from None


@in_own_compartment
def find_requested_export(actor: AppUser, export_id: uuid.UUID, *, now: datetime | None = None) -> Export:
    """The person's own export, while they may still take out everything in it."""
    export = find_own_export(actor, export_id)
    _require_access(actor, export, now or timezone.now())
    return export


def _refused(actor: AppUser, export: Export, policy_id: str) -> None:
    record_audit_event(
        action="export.download",
        resource_type="export",
        resource_id=str(export.pk),
        outcome="denied",
        actor_id=actor.pk,
        policy_id=policy_id,
    )


@in_own_compartment
def open_export(actor: AppUser, export_id: uuid.UUID, *, now: datetime | None = None) -> Export:
    """Check the export may be downloaded right now and record it."""
    asked = now or timezone.now()
    export = find_own_export(actor, export_id)
    try:
        decision = _require_access(actor, export, asked)
    except PermissionDeniedError as refusal:
        _refused(actor, export, str(refusal.details.get("policy_id", "")))
        raise
    with rls_transaction(SYSTEM_CONTEXT):
        # Locked, so an export withdrawn meanwhile is refused and one withdrawn next waits its turn. The clock is
        # read after the wait, during which the export may have expired.
        export = Export.objects.select_for_update(of=("self",)).get(pk=export.pk)
        opened = now or timezone.now()
        if export.status_at(opened) != Export.Status.READY or not export.output_key:
            raise ConflictError("This export has no file to download.")
        guard_sensitive_read(
            actor_id=actor.pk,
            resource_type="export",
            record_ids=[export.pk],
            now=opened,
            records=max(1, export.personal_records),
        )
        export.download_count += 1
        export.save(update_fields=["download_count"])
        record_audit_event(
            action="export.download",
            resource_type="export",
            resource_id=str(export.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"dataset": export.dataset, "rows": export.row_count, "format": export.format},
        )
    return export
