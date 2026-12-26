"""Staging, previewing and applying imports.

A preview works out what each row will do and digests that together with the current state of every
record it touches. Applying works it out again under lock and stops if the digest differs.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from django.conf import settings
from django.db import connection
from django.db.models import Count, Q

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.custody import refuse_own_appointee, require_still_trusted
from apps.imports.domain.rows import Cell, ImportedRow, clean_row, hidden_in, parse_row
from apps.imports.domain.targets import ImportTarget, import_target
from apps.imports.models import ImportBatch, ImportRow, SourceIdentity
from apps.imports.services.people import rows_about
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.paging import OffsetPage, Page
from apps.platform.services.personal_data import Subject
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

_DIGEST_PURPOSE = b"benems.source-key.v1:"
MAX_ROWS = 2000
MAX_ROWS_PER_CALL = 200
MAX_COLUMNS = 40
MAX_CELL_LENGTH = 1000
Status = ImportBatch.Status
RowAction = ImportRow.Action


@dataclass(slots=True, eq=False)
class PlannedRow:
    record: ImportRow
    parsed: ImportedRow | None
    errors: list[dict[str, str]]
    action: RowAction = RowAction.INVALID
    target_id: uuid.UUID | None = None
    references: dict[str, uuid.UUID] = field(default_factory=dict)


def _digest(secret: str, kind: str, source: str, key: str) -> str:
    text = "\x1f".join((kind, source, key)).encode("utf-8")
    return hmac.new(secret.encode("ascii"), _DIGEST_PURPOSE + text, hashlib.sha256).hexdigest()


def key_digest(kind: str, source: str, key: str) -> str:
    """Keyed, because source keys are short enough to guess: a plain digest would name an erased person again."""
    return _digest(settings.SOURCE_KEY_DIGEST_KEYS[0], kind, source, key)


def _target(kind: str) -> ImportTarget:
    target = import_target(kind)
    if target is None:
        raise ValidationError("This kind of record cannot be imported here.")
    return target


def _authorize(actor: AppUser, action: Action, now: datetime) -> PolicyDecision:
    return authorize(actor, action, AuthorizationContext(now=now))


def _locked(batch_id: uuid.UUID) -> ImportBatch:
    batch = ImportBatch.objects.select_for_update().filter(pk=batch_id).first()
    if batch is None:
        raise NotFoundError("Import not found.")
    return batch


def _audit(
    batch: ImportBatch, action: str, actor: AppUser, decision: PolicyDecision, facts: Mapping[str, object]
) -> None:
    record_audit_event(
        action=action,
        resource_type="import_batch",
        resource_id=str(batch.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={"kind": batch.kind, "source": batch.source, "rows": batch.row_count, **facts},
    )


@in_own_compartment
def create_batch(actor: AppUser, kind: str, source: str, *, now: datetime) -> ImportBatch:
    decision = _authorize(actor, Action.IMPORT_MANAGE, now)
    _target(kind)
    # A fixed list: a second spelling of one source would have its own keys and create everyone again.
    if source not in settings.IMPORT_SOURCES:
        raise ValidationError("Unknown import source.")
    with rls_transaction(SYSTEM_CONTEXT):
        batch = ImportBatch.objects.create(kind=kind, source=source, uploaded_by=actor, created_at=now)
        _audit(batch, "import.create", actor, decision, {})
    return batch


@in_own_compartment
def add_rows(actor: AppUser, batch_id: uuid.UUID, rows: Sequence[Mapping[str, Cell]], *, now: datetime) -> ImportBatch:
    _authorize(actor, Action.IMPORT_MANAGE, now)
    if not 1 <= len(rows) <= MAX_ROWS_PER_CALL:
        raise ValidationError(f"Send between 1 and {MAX_ROWS_PER_CALL} rows at a time.")
    for raw in rows:
        texts = [*raw, *(value for value in raw.values() if isinstance(value, str))]
        if len(raw) > MAX_COLUMNS or any(len(text) > MAX_CELL_LENGTH or "\x00" in text for text in texts):
            raise ValidationError(
                f"A row holds at most {MAX_COLUMNS} columns of {MAX_CELL_LENGTH} ordinary characters each."
            )
    with rls_transaction(SYSTEM_CONTEXT):
        batch = _locked(batch_id)
        if batch.uploaded_by_id != actor.pk:
            raise PermissionDeniedError("Only the person who started this import can add rows to it.")
        if not batch.is_open():
            raise ConflictError(f"This import is already {batch.status}.")
        if batch.row_count + len(rows) > MAX_ROWS:
            raise ValidationError(f"An import holds at most {MAX_ROWS} rows. Start another one.")
        schema = _target(batch.kind).schema
        for number, raw in enumerate(rows, batch.row_count + 1):
            if column := hidden_in(schema, raw):
                raise ValidationError(f"Row {number} has hidden characters in the column {column[:64]}. Remove them.")
        cleaned = [clean_row(schema, raw) for raw in rows]
        keys = {item.source_key for item in cleaned if item.source_key}
        known = _identities(batch.kind, batch.source, keys, lock=True)
        for number, item in enumerate(cleaned, batch.row_count + 1):
            if item.source_key in known and known[item.source_key].erased:
                raise ValidationError(f"Row {number} is about someone whose data was erased. Remove it.")
        ImportRow.objects.bulk_create(
            ImportRow(
                batch=batch,
                row_number=number,
                source_key=item.source_key,
                key_digest=_row_digest(batch, item.source_key, known),
                values=item.values,
                cleaned_fields=item.cleaned_fields,
            )
            for number, item in enumerate(cleaned, batch.row_count + 1)
        )
        batch.rows_added(len(rows))
    return batch


def _row_digest(batch: ImportBatch, key: str, known: Mapping[str, SourceIdentity]) -> str:
    """The digest already stored for a known person, which may be made with an older key. It is how an erasure
    or a legal hold finds this row."""
    if not key:
        return ""
    return known[key].key_digest if key in known else key_digest(batch.kind, batch.source, key)


def _identities(kind: str, source: str, keys: set[str], *, lock: bool = False) -> dict[str, SourceIdentity]:
    digests = {_digest(secret, kind, source, key): key for secret in settings.SOURCE_KEY_DIGEST_KEYS for key in keys}
    found = SourceIdentity.objects.filter(kind=kind, source=source, key_digest__in=digests)
    if lock:
        # In the order an erasure takes them.
        found = found.select_for_update().order_by("target_id", "pk")
    return {digests[item.key_digest]: item for item in found}


def _resolve_references(batch: ImportBatch, target: ImportTarget, planned: list[PlannedRow]) -> None:
    for column, kind in target.references.items():
        named = {row: getattr(row.parsed, column) for row in _parsed(planned) if getattr(row.parsed, column)}
        known = _identities(kind, batch.source, set(named.values()))
        for row, key in named.items():
            identity = known.get(key)
            if identity is None or identity.erased:
                row.errors.append({"field": column, "message": f"No imported {kind} has this key."})
            else:
                row.references[column] = identity.target_id


def _parsed(planned: list[PlannedRow]) -> list[PlannedRow]:
    return [row for row in planned if row.parsed is not None]


def _plan(batch: ImportBatch, target: ImportTarget, *, lock: bool) -> tuple[list[PlannedRow], str]:
    planned = []
    for record in ImportRow.objects.filter(batch=batch).order_by("row_number"):
        parsed, errors = parse_row(target.schema, record.values)
        planned.append(PlannedRow(record=record, parsed=parsed, errors=errors))
    _resolve_references(batch, target, planned)

    seen = Counter(row.parsed.source_key for row in planned if row.parsed)
    identities = _identities(batch.kind, batch.source, set(seen))
    taken: set[uuid.UUID] = set()
    for row in planned:
        if row.parsed is None:
            continue
        if seen[row.parsed.source_key] > 1:
            row.errors.append({"field": "source_key", "message": "This key appears more than once in the import."})
        identity = identities.get(row.parsed.source_key)
        if identity is not None:
            if identity.erased:
                row.errors.append({"field": "source_key", "message": "This person's data was erased."})
            row.target_id, row.action = identity.target_id, RowAction.UPDATE
        else:
            row.target_id = target.find_existing(row.parsed)
            row.action = RowAction.LINK if row.target_id else RowAction.CREATE
        if row.target_id in taken:
            row.errors.append({"field": "source_key", "message": "Another row matches the same existing record."})
        if row.target_id:
            taken.add(row.target_id)

    target_ids = sorted({row.target_id for row in planned if row.target_id})
    if lock:
        target.lock(target_ids)
    fingerprints = target.fingerprints(target_ids)
    digest = hashlib.sha256()
    for row in planned:
        if row.target_id and row.target_id not in fingerprints and not row.errors:
            row.errors.append({"field": "source_key", "message": "The record this was imported as no longer exists."})
        if row.errors or row.parsed is None:
            row.action = RowAction.INVALID
        elif (
            row.action == RowAction.UPDATE
            and row.target_id
            and target.matches(row.target_id, row.parsed, row.references)
        ):
            row.action = RowAction.UNCHANGED
        facts = [
            row.record.row_number,
            row.record.values,
            row.action.value,
            str(row.target_id),
            fingerprints.get(row.target_id, "") if row.target_id else "",
            {name: str(value) for name, value in row.references.items()},
            row.errors,
        ]
        digest.update(json.dumps(facts, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n")
    return planned, digest.hexdigest()


def _save_plan(planned: list[PlannedRow]) -> None:
    for row in planned:
        row.record.action = row.action
        row.record.errors = row.errors
        row.record.target_id = row.target_id
    ImportRow.objects.bulk_update([row.record for row in planned], ["action", "errors", "target_id"], batch_size=500)


@in_own_compartment
def preview_batch(actor: AppUser, batch_id: uuid.UUID, *, now: datetime) -> ImportBatch:
    """Work out what applying would do, without doing it. The digest returned must accompany the commit."""
    _authorize(actor, Action.IMPORT_MANAGE, now)
    with rls_transaction(SYSTEM_CONTEXT):
        batch = _locked(batch_id)
        if not batch.is_open():
            raise ConflictError(f"This import is already {batch.status}.")
        if not batch.row_count:
            raise ConflictError("This import has no rows yet.")
        planned, digest = _plan(batch, _target(batch.kind), lock=False)
        _save_plan(planned)
        batch.previewed(digest, now)
    return batch


def _take_turns(kind: str) -> None:
    """Two imports of one kind never apply together: each could miss the records the other creates."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"import:{kind}"])


@in_own_compartment
def commit_batch(actor: AppUser, batch_id: uuid.UUID, preview_digest: str, *, now: datetime) -> ImportBatch:
    """Apply every row or none. Repeating a commit that succeeded returns it unchanged."""
    decision = _authorize(actor, Action.IMPORT_COMMIT, now)
    with rls_transaction(SYSTEM_CONTEXT):
        batch = _locked(batch_id)
        if batch.uploaded_by_id == actor.pk:
            raise PermissionDeniedError(
                "Someone other than the uploader must apply an import.",
                details={"policy_id": f"{decision.policy_id}:two-people"},
            )
        if batch.status == Status.COMMITTED and batch.preview_digest == preview_digest:
            return batch
        if batch.status != Status.PREVIEWED:
            raise ConflictError(f"This import is {batch.status}; preview it first.")
        refuse_own_appointee(actor, batch.uploaded_by, Action.IMPORT_COMMIT, now=now)
        require_still_trusted(batch.uploaded_by)
        _take_turns(batch.kind)
        target = _target(batch.kind)
        planned, digest = _plan(batch, target, lock=True)
        if digest != batch.preview_digest or digest != preview_digest:
            raise ConflictError("The import or the records it changes have changed since the preview. Preview again.")
        if any(row.action == RowAction.INVALID for row in planned):
            raise ConflictError("Some rows are not valid. Correct them in a new import.")
        _apply(actor, batch, target, planned, now)
        batch.status = Status.COMMITTED
        batch.committed_by = actor
        batch.closed_at = now
        batch.save(update_fields=["status", "committed_by", "closed_at"])
        counts = Counter(row.action.value for row in planned)
        _audit(batch, "import.commit", actor, decision, {**counts, "digest": digest, "applied": _applied(planned)})
    return batch


def _apply(actor: AppUser, batch: ImportBatch, target: ImportTarget, planned: list[PlannedRow], now: datetime) -> None:
    identities = []
    for row in planned:
        if row.parsed is None or row.action == RowAction.UNCHANGED:
            continue
        if row.action == RowAction.CREATE or row.target_id is None:
            row.target_id = target.create(actor, row.parsed, row.references, now)
        else:
            target.update(actor, row.target_id, row.parsed, row.references, now)
        if row.action != RowAction.UPDATE:
            identities.append(
                SourceIdentity(
                    kind=batch.kind,
                    source=batch.source,
                    key_digest=key_digest(batch.kind, batch.source, row.parsed.source_key),
                    target_id=row.target_id,
                    batch=batch,
                    created_at=now,
                )
            )
    SourceIdentity.objects.bulk_create(identities)
    _update_waiting_digests(batch, [row.parsed.source_key for row in planned if row.parsed])
    _save_plan(planned)


def _update_waiting_digests(batch: ImportBatch, keys: Sequence[str]) -> None:
    """Rows staged before a key change carry a digest made with the older key. Without the digest these people
    are now known by, an erasure or a legal hold would miss them."""
    older = {
        _digest(secret, batch.kind, batch.source, key): key
        for secret in settings.SOURCE_KEY_DIGEST_KEYS[1:]
        for key in keys
    }
    if not older:
        return
    known = _identities(batch.kind, batch.source, set(keys))
    waiting = list(ImportRow.objects.select_for_update().filter(key_digest__in=older).order_by("pk"))
    for row in waiting:
        row.key_digest = known[older[row.key_digest]].key_digest
    ImportRow.objects.bulk_update(waiting, ["key_digest"], batch_size=500)


def _applied(planned: list[PlannedRow]) -> str:
    """Digest of which row became which record. The rows keep the detail; the audit event fixes it."""
    lines = (f"{row.record.row_number}:{row.action.value}:{row.target_id}\n" for row in planned)
    return hashlib.sha256("".join(lines).encode("ascii")).hexdigest()


@in_own_compartment
def discard_batch(actor: AppUser, batch_id: uuid.UUID, *, now: datetime) -> ImportBatch:
    decision = _authorize(actor, Action.IMPORT_MANAGE, now)
    with rls_transaction(SYSTEM_CONTEXT):
        batch = _locked(batch_id)
        if batch.status == Status.DISCARDED:
            return batch
        if not batch.is_open():
            raise ConflictError(f"This import is already {batch.status}.")
        batch.status = Status.DISCARDED
        batch.closed_at = now
        batch.save(update_fields=["status", "closed_at"])
        _audit(batch, "import.discard", actor, decision, {})
    return batch


@in_own_compartment
def get_batch(actor: AppUser, batch_id: uuid.UUID, *, now: datetime) -> ImportBatch:
    _authorize(actor, Action.IMPORT_MANAGE, now)
    with rls_transaction(SYSTEM_CONTEXT):
        batch = ImportBatch.objects.filter(pk=batch_id).first()
    if batch is None:
        raise NotFoundError("Import not found.")
    return batch


@in_own_compartment
def list_batches(actor: AppUser, page: Page, *, now: datetime) -> OffsetPage[ImportBatch]:
    _authorize(actor, Action.IMPORT_MANAGE, now)
    with rls_transaction(SYSTEM_CONTEXT):
        return page.of(ImportBatch.objects.order_by("-created_at", "-id"))


@in_own_compartment
def list_rows(
    actor: AppUser, batch_id: uuid.UUID, page: Page, *, now: datetime, action: str = ""
) -> OffsetPage[ImportRow]:
    batch = get_batch(actor, batch_id, now=now)
    rows = ImportRow.objects.filter(batch=batch, **({"action": action} if action else {}))
    with rls_transaction(SYSTEM_CONTEXT):
        return page.of(rows.order_by("row_number"))


@in_own_compartment
def record_rows_read(actor: AppUser, batch_id: uuid.UUID, page: Page, count: int, *, now: datetime) -> None:
    """The read budget forgets after a day; a review of someone's reading needs longer."""
    decision = _authorize(actor, Action.IMPORT_MANAGE, now)
    record_audit_event(
        action="import.read_rows",
        resource_type="import_batch",
        resource_id=str(batch_id),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={"offset": page.offset, "rows": count},
    )


def row_counts(batch_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    """How many rows of each import end in each action."""
    counts: dict[uuid.UUID, dict[str, int]] = {}
    with rls_transaction(SYSTEM_CONTEXT):
        rows = ImportRow.objects.filter(batch__in=batch_ids).order_by()
        for batch_id, action, count in rows.values_list("batch_id", "action").annotate(count=Count("pk")):
            counts.setdefault(batch_id, {})[action] = count
    return counts


def _discard_abandoned(batch: ImportBatch, now: datetime) -> None:
    batch.status = Status.DISCARDED
    batch.closed_at = now
    record_audit_event(
        action="import.discard",
        resource_type="import_batch",
        resource_id=str(batch.pk),
        outcome="success",
        actor_role="system",
        metadata={"kind": batch.kind, "source": batch.source, "rows": batch.row_count},
    )


def clear_old_rows(*, now: datetime, before: datetime, held: Callable[[], Collection[Subject]]) -> int:
    """Drop the uploaded values of imports closed, or left open, since ``before``. What each row became
    stays on record. Rows about the people ``held`` answers with, found as an erasure would find them, stay
    whole until their legal hold ends. It is asked in every transaction, and its answer must hold until that ends."""
    old = Q(closed_at__lt=before) | Q(closed_at__isnull=True, created_at__lt=before)
    cleared = 0
    with rls_transaction(SYSTEM_CONTEXT):
        batch_ids = list(ImportBatch.objects.filter(old, cleared_at__isnull=True).values_list("pk", flat=True))
    for batch_id in batch_ids:
        with rls_transaction(SYSTEM_CONTEXT):
            held_people = held()
            batch = ImportBatch.objects.select_for_update().filter(old, pk=batch_id, cleared_at__isnull=True).first()
            if batch is None:
                continue
            rows = ImportRow.objects.filter(batch=batch).exclude(values={})
            kept = {
                pk for subject in held_people for pk in rows_about(subject, within=rows).values_list("pk", flat=True)
            }
            cleared += rows.exclude(pk__in=kept).update(values={}, errors=[], source_key="")
            if not kept:
                batch.cleared_at = now
            if batch.is_open():
                _discard_abandoned(batch, now)
            batch.save(update_fields=["status", "closed_at", "cleared_at"])
    return cleared
