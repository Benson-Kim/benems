"""Copies of restore controls in a store outside the database.

A control and the change it describes commit together; the copy follows. A control that exists only in
the database is lost with it, so the copy is attempted at once and retried by a scheduled command.
Copies carry ids, types, digests and times only: the store cannot be redacted, so no free text goes there.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from django.db import transaction
from django.utils import timezone

from apps.platform.models import RestoreTombstone
from apps.platform.services.durable_store import DurableStore, restore_control_store
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger("apps.platform.restore_controls")

FORMAT = "benems.restore-control.v1"
KEY_PREFIX = "restore-controls/v1/"


def control_key(control: RestoreTombstone) -> str:
    return f"{KEY_PREFIX}{control.pk}.json"


def _to_bytes(control: RestoreTombstone) -> bytes:
    body = {
        "format": FORMAT,
        "id": str(control.pk),
        "control_type": control.control_type,
        "target_id": str(control.target_id),
        "target_kind": control.target_kind,
        "applied_at": control.applied_at.isoformat(),
        "details": control.details,
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _from_bytes(raw: bytes, control_id: uuid.UUID) -> RestoreTombstone:
    """``control_id`` comes from the object's name, which nobody can reuse. A copy that names another control
    would otherwise be read again at every import, or hide the control it was stored as."""
    body = json.loads(raw)
    if body["format"] != FORMAT or body["control_type"] not in RestoreTombstone.ControlType.values:
        raise ValueError("Unknown restore control format.")
    if uuid.UUID(body["id"]) != control_id:
        raise ValueError("This copy holds another control than the one it is named for.")
    return RestoreTombstone(
        id=control_id,
        control_type=body["control_type"],
        target_id=uuid.UUID(body["target_id"]),
        target_kind=body["target_kind"],
        applied_at=datetime.fromisoformat(body["applied_at"]),
        details=body["details"],
    )


def export_control(control: RestoreTombstone, store: DurableStore, *, now: datetime) -> None:
    store.put_once(control_key(control), _to_bytes(control))
    with rls_transaction(SYSTEM_CONTEXT):
        RestoreTombstone.objects.filter(pk=control.pk, exported_at__isnull=True).update(exported_at=now)


def _export_quietly(control: RestoreTombstone) -> None:
    try:
        store = restore_control_store()
        if store is not None:
            export_control(control, store, now=timezone.now())
    except Exception:
        logger.exception("Restore control not copied yet", extra={"control_id": str(control.pk)})


def export_after_commit(control: RestoreTombstone) -> None:
    transaction.on_commit(partial(_export_quietly, control))


def export_pending_controls(store: DurableStore, *, now: datetime) -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        pending = list(RestoreTombstone.objects.filter(exported_at__isnull=True).order_by("applied_at", "id"))
    for control in pending:
        export_control(control, store, now=now)
    return len(pending)


@dataclass(frozen=True, slots=True)
class CopiesRead:
    found: frozenset[uuid.UUID]
    added: int


def import_controls(store: DurableStore, *, now: datetime) -> CopiesRead:
    """Add the controls this database lacks. An unreadable copy stops the import rather than being skipped.

    The store is read outside any transaction: the server ends one that sits idle for a few seconds."""
    with rls_transaction(SYSTEM_CONTEXT):
        known = set(RestoreTombstone.objects.values_list("pk", flat=True))
    found, missing = set(), []
    for key in store.keys(KEY_PREFIX):
        control_id = uuid.UUID(key.removeprefix(KEY_PREFIX).removesuffix(".json"))
        found.add(control_id)
        if control_id not in known:
            control = _from_bytes(store.read(key), control_id)
            control.exported_at = now
            missing.append(control)
    with rls_transaction(SYSTEM_CONTEXT):
        RestoreTombstone.objects.bulk_create(missing, ignore_conflicts=True, batch_size=500)
    return CopiesRead(found=frozenset(found), added=len(missing))
