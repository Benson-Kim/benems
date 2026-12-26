"""Asking for an export and deciding on one."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import batched

from django.db import connection
from django.db.models import Q, Sum
from django.utils import timezone

from apps.exports.domain.cells import pack
from apps.exports.domain.datasets import Column, Dataset, Row, RowScope, Sensitivity, dataset, highest
from apps.exports.domain.release import WINDOW, needs_approval, personal_records
from apps.exports.models import APPROVAL_WINDOW, Export, ExportFormat, ExportRows, ExportScope
from apps.exports.services.coverage import Coverage
from apps.identity.domain.policy import RULES, Action, PolicyDecision
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, load_actor
from apps.identity.services.compartments import in_own_compartment
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.domain.text import has_hidden_characters
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction

MIN_PURPOSE_LENGTH = 10
MAX_ROWS = 5_000
# A PDF is for reading; larger sets belong in a data format.
MAX_PDF_ROWS = 1_000
MAX_PDF_COLUMNS = 12
_READ_BATCH = 500


@dataclass(frozen=True, slots=True)
class ExportRequest:
    dataset: str
    format: ExportFormat
    purpose: str
    columns: tuple[str, ...] = ()


def _choose_columns(source: Dataset, wanted: Sequence[str]) -> list[tuple[int, Column]]:
    """The named columns in the dataset's order. Without names, everything that is not sensitive: a sensitive
    field is only ever included because someone asked for it by name."""
    known = {column.key for column in source.columns}
    if set(wanted) - known or len(set(wanted)) != len(wanted):
        raise ValidationError("Choose columns this dataset offers, each once.")
    ordinary = (Sensitivity.NONE, Sensitivity.PERSONAL)
    chosen = [
        (index, column)
        for index, column in enumerate(source.columns)
        if (column.key in wanted if wanted else column.sensitivity in ordinary)
    ]
    if not chosen:
        raise ValidationError("Choose at least one column.")
    return chosen


def _read_rows(source: Dataset, coverage: Coverage, limit: int) -> list[Row]:
    """Only rows this person may take out count towards the limit, so its error says nothing about the others."""
    allowed: list[Row] = []
    for batch in batched(source.rows(coverage.reach()), _READ_BATCH, strict=False):
        if any(len(row.values) != len(source.columns) for row in batch):
            raise ValueError(f"Dataset {source.key!r} returned a row that does not match its columns.")
        decisions = coverage.decide({row.scope for row in batch})
        allowed += [row for row in batch if decisions[row.scope].allowed]
        if len(allowed) > limit:
            raise ValidationError(f"This export has more than {limit} rows. Choose a smaller set or another format.")
    return allowed


def _one_request_at_a_time(requester: AppUser) -> None:
    """Two requests at once could each look small enough on their own. Held until the transaction ends."""
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"export-requests:{requester.pk}"])


def _released_without_approval(requester: AppUser, now: datetime) -> int:
    """Counts every such request, whatever became of it: the rows were set aside for this person."""
    recent = Export.objects.filter(requested_by=requester, approval_required=False, created_at__gt=now - WINDOW)
    return recent.aggregate(total=Sum("personal_records"))["total"] or 0


def _may_request(requester: AppUser, now: datetime) -> None:
    facts = load_actor(requester)
    rule = RULES[Action.EXPORT_REQUEST]
    if not any(grant.role in rule.roles and grant.is_live(now) for grant in facts.grants):
        raise PermissionDeniedError(rule.refusal, details={"policy_id": f"{rule.policy_id}:role-denied"})


@in_own_compartment
def request_export(requester: AppUser, request: ExportRequest, *, now: datetime | None = None) -> Export:
    now = now or timezone.now()
    _may_request(requester, now)
    purpose = request.purpose.strip()
    if len(purpose) < MIN_PURPOSE_LENGTH or has_hidden_characters(purpose):
        raise ValidationError(f"State the purpose in at least {MIN_PURPOSE_LENGTH} ordinary characters.")
    source = dataset(request.dataset)
    if source is None:
        raise NotFoundError("Dataset not found.")
    chosen = _choose_columns(source, request.columns)
    if request.format is ExportFormat.PDF and len(chosen) > MAX_PDF_COLUMNS:
        raise ValidationError(
            f"A PDF has room for at most {MAX_PDF_COLUMNS} columns. Choose fewer, or use CSV or JSON."
        )
    sensitivity = highest([source.row_sensitivity, *(column.sensitivity for _, column in chosen)])
    coverage = Coverage(requester, Action.EXPORT_REQUEST, source, sensitivity, now)
    ctx = actor_context_for_user(requester)
    if ctx is None:
        raise PermissionDeniedError
    with rls_transaction(ctx):
        rows = _read_rows(source, coverage, MAX_PDF_ROWS if request.format is ExportFormat.PDF else MAX_ROWS)
    if not rows:
        raise ValidationError("There is nothing to export within your access.")
    decision = coverage.require_all(sorted({row.scope for row in rows}, key=str))
    records = personal_records(rows, sensitivity)
    with rls_transaction(SYSTEM_CONTEXT):
        _one_request_at_a_time(requester)
        held_back = needs_approval(sensitivity, records, _released_without_approval(requester, now))
        export = Export(
            dataset=source.key,
            dataset_label=source.label,
            columns=[{"key": column.key, "label": column.label} for _, column in chosen],
            format=request.format.value,
            purpose=purpose,
            sensitivity=sensitivity.value,
            row_count=len(rows),
            personal_records=records,
            approval_required=held_back,
            requested_by=requester,
            created_at=now,
            expires_at=now + APPROVAL_WINDOW,
            status=Export.Status.AWAITING_APPROVAL,
        )
        if not held_back:
            export.enqueue(now)
        export.save()
        ExportScope.objects.bulk_create(
            ExportScope(export=export, scope_type=scope.scope_type.value, scope_id=scope.scope_id)
            for scope in {row.scope for row in rows}
        )
        ExportRows.objects.create(
            export=export, rows=[[pack(row.values[index]) for index, _ in chosen] for row in rows]
        )
        if held_back:
            enqueue_outbox_event("exports.approval_needed", {"export_id": str(export.pk)})
        record_audit_event(
            action="export.request",
            resource_type="export",
            resource_id=str(export.pk),
            outcome="success",
            actor_id=requester.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={
                "dataset": export.dataset,
                "columns": [column.key for _, column in chosen],
                "format": export.format,
                "rows": export.row_count,
                "personal_records": records,
                "sensitivity": export.sensitivity,
                "approval_required": held_back,
            },
        )
    return export


def scopes_of(export: Export) -> list[RowScope]:
    return [
        RowScope(ScopeType(scope_type), scope_id)
        for scope_type, scope_id in export.scopes.order_by("scope_type", "scope_id").values_list(
            "scope_type", "scope_id"
        )
    ]


def source_of(export: Export) -> Dataset:
    source = dataset(export.dataset)
    if source is None:
        raise NotFoundError("This dataset is no longer offered.")
    return source


def _require_decider(actor: AppUser, export: Export, now: datetime) -> PolicyDecision:
    coverage = Coverage(
        actor,
        Action.EXPORT_APPROVE,
        source_of(export),
        Sensitivity(export.sensitivity),
        now,
        not_by=frozenset({str(export.requested_by_id)}),
    )
    try:
        return coverage.require_all(scopes_of(export))
    except PermissionDeniedError:
        if actor.pk == export.requested_by_id:
            raise
        raise NotFoundError("Export not found.") from None


@in_own_compartment
def find_decided_export(actor: AppUser, export_id: uuid.UUID, *, now: datetime | None = None) -> Export:
    """An export this person decided on, while they could still decide on it."""
    with rls_transaction(SYSTEM_CONTEXT):
        decided = Export.objects.filter(Q(approved_by=actor) | Q(declined_by=actor), pk=export_id).first()
        if decided is None:
            raise NotFoundError("Export not found.")
        _require_decider(actor, decided, now or timezone.now())
    return decided


def _decide(actor: AppUser, export_id: uuid.UUID, note: str, now: datetime, *, approve: bool) -> Export:
    if not note.strip() or has_hidden_characters(note):
        raise ValidationError("A note in ordinary characters is required.")
    with rls_transaction(SYSTEM_CONTEXT):
        export = Export.objects.select_for_update().filter(pk=export_id, approval_required=True).first()
        if export is None:
            raise NotFoundError("Export not found.")
        decision = _require_decider(actor, export, now)
        if approve:
            export.approve(actor, note.strip(), now)
        else:
            export.decline(actor, note.strip(), now)
        enqueue_outbox_event("exports.decided", {"export_id": str(export.pk), "status": export.status})
        record_audit_event(
            action="export.approve" if approve else "export.decline",
            resource_type="export",
            resource_id=str(export.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"requested_by": str(export.requested_by_id), "rows": export.row_count},
        )
    return export


@in_own_compartment
def approve_export(actor: AppUser, export_id: uuid.UUID, note: str, *, now: datetime | None = None) -> Export:
    return _decide(actor, export_id, note, now or timezone.now(), approve=True)


@in_own_compartment
def decline_export(actor: AppUser, export_id: uuid.UUID, note: str, *, now: datetime | None = None) -> Export:
    return _decide(actor, export_id, note, now or timezone.now(), approve=False)
