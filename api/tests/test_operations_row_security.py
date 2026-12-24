"""Every table of these apps is closed to people's own database context, whoever they are."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.apps import apps
from django.db import DatabaseError, connection, models, transaction
from django.utils import timezone
from psycopg import sql

from apps.detection.models import AuditSeal, ReadBudget, ReadMark, TrapHit, TrapRecord
from apps.detection.services import traps
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.grants import disable_user
from apps.identity.services.restore import record_tombstone
from apps.imports.domain import targets
from apps.imports.domain.rows import SchoolRow
from apps.imports.models import ImportBatch, ImportRow, SourceIdentity
from apps.imports.services import batches
from apps.platform.models import RestoreTombstone
from apps.platform.services.durable_store import FileStore
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.retention.models import AccountRelease, ErasureRequest, LegalHold, RestoreRun, SubjectKey
from apps.retention.services import releases
from apps.retention.services.erasure import decide_erasure, request_erasure, run_erasure
from apps.retention.services.legal_holds import place_hold, release_hold
from apps.retention.services.purge import purge_expired
from apps.retention.services.restore_runs import run_restore_drill
from tests.conftest import as_probe
from tests.import_targets import MemoryTarget

pytestmark = [pytest.mark.production_database, pytest.mark.django_db, pytest.mark.security_authz]
APPS = ("detection", "imports", "retention")
MakeUser = Callable[..., AppUser]


@pytest.fixture(autouse=True)
def _production_database_only() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")


def _models() -> list[type[models.Model]]:
    return [model for label in APPS for model in apps.get_app_config(label).get_models()]


def _one_of_each(user: AppUser, other: AppUser) -> None:
    now = timezone.now()
    person: dict[str, Any] = {"subject_kind": "user", "subject_id": user.pk}
    with rls_transaction(SYSTEM_CONTEXT):
        ReadBudget.objects.create(actor_id=user.pk, last_read_at=now)
        ReadMark.objects.create(actor_id=user.pk, record_id=uuid.uuid4(), last_read_at=now)
        trap = TrapRecord.objects.create(digest="d", placement="Decoy")
        TrapHit.objects.create(
            trap=trap, user_id=user.pk, session_key_hash="s", response="hold_account", occurred_at=now
        )
        AuditSeal.objects.create(
            lineage=1,
            batch_number=1,
            first_sequence=1,
            last_sequence=1,
            last_event_hash="0" * 64,
            manifest_sha256="0" * 64,
            envelope="{}",
        )
        batch = ImportBatch.objects.create(kind="school", source="register", uploaded_by=user)
        ImportRow.objects.create(batch=batch, row_number=1)
        SourceIdentity.objects.create(
            kind="school", source="register", key_digest="k", target_id=uuid.uuid4(), batch=batch
        )
        SubjectKey.objects.create(**person, sealed_key="x")
        LegalHold.objects.create(**person, reason="r", placed_at=now)
        ErasureRequest.objects.create(**person, reason="r", requested_by=user)
        AccountRelease.objects.create(user=other, requested_by=user, reason="r", expires_at=now + timedelta(hours=1))
        RestoreRun.objects.create(started_at=now, accounts_closed=0)


def test_row_security_is_enabled_and_forced_on_every_table() -> None:
    tables = {model._meta.db_table for model in _models()}
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT relname FROM pg_class WHERE relkind = 'r' AND relrowsecurity AND relforcerowsecurity"
            " AND relname = ANY(%s)",
            [sorted(tables)],
        )
        protected = {name for (name,) in cursor.fetchall()}
    assert protected == tables


def test_nobody_reads_or_changes_these_tables_in_their_own_context(probe_role: str, make_user: MakeUser) -> None:
    admin, other = make_user(Role.SYSTEM_ADMIN), make_user()
    _one_of_each(admin, other)
    for context in (actor_context_for_user(admin), actor_context_for_user(other), None):
        with as_probe(context):
            seen = {model.__name__: model._default_manager.count() for model in _models()}
            changed = {model.__name__: model._default_manager.all().delete()[0] for model in (ReadMark, RestoreRun)}
        assert set(seen.values()) == {0}, seen
        assert set(changed.values()) == {0}
        with as_probe(context), pytest.raises(DatabaseError), transaction.atomic():
            RestoreRun.objects.create(started_at=timezone.now(), accounts_closed=0)
    with as_probe(SYSTEM_CONTEXT):
        assert {model._default_manager.count() for model in _models()} == {1}


def test_the_services_work_without_owner_rights(probe_role: str, make_user: MakeUser, settings: Any) -> None:
    """Reads are counted from inside the reader's own context, which sees none of these tables."""
    user = make_user()
    with as_probe(actor_context_for_user(user)):
        guard_sensitive_read(actor_id=user.pk, resource_type="record", record_ids=[uuid.uuid4()])
        assert ReadMark.objects.count() == 0
    with as_probe(SYSTEM_CONTEXT):
        assert ReadMark.objects.filter(actor_id=user.pk).count() == 1


# The services from start to finish, as the application connects in production


Served = Callable[[], None]


def test_an_import_runs_without_owner_rights(
    make_user: MakeUser, served_as_probe: Served, settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(targets, "_TARGETS", {})
    settings.IMPORT_SOURCES = ["register"]
    schools = MemoryTarget("school", SchoolRow, {}, "name")
    targets.register_import_target(schools)
    steward, admin, now = make_user(Role.RECORDS_STEWARD), make_user(Role.SYSTEM_ADMIN), timezone.now()
    served_as_probe()
    batch = batches.create_batch(steward, "school", "register", now=now)
    row = {"source_key": "S-1", "name": "Example School", "county": "Nairobi", "category": "National"}
    batches.add_rows(steward, batch.pk, [row], now=now)
    batch = batches.preview_batch(steward, batch.pk, now=now)
    assert batches.commit_batch(admin, batch.pk, batch.preview_digest, now=now).status == "committed"
    assert len(schools.records) == 1


def test_a_trap_closes_an_account_and_two_custodians_reopen_it_without_owner_rights(
    make_user: MakeUser, served_as_probe: Served
) -> None:
    person, first, second = make_user(), make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN)
    now = timezone.now()
    served_as_probe()
    trap, _ = traps.create_trap("Decoy", now=now)
    hit = traps.record_hit(trap, person.pk, "s", linked=False, now=now, request_id="r")
    assert traps.handle_hit(hit.pk, now=now)
    later = now + timedelta(minutes=1)
    release = releases.request_release(first, person.pk, "Checked by phone", now=later, after_review=True)
    releases.decide_release(second, release.pk, approve=True, now=later)
    with rls_transaction(SYSTEM_CONTEXT):
        assert AppUser.objects.get(pk=person.pk).recovery_pending is False


def test_an_erasure_and_the_daily_clean_up_run_without_owner_rights(
    make_user: MakeUser, served_as_probe: Served, tmp_path: Path, settings: Any
) -> None:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path)
    person, first, second = make_user(), make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN)
    now = timezone.now()
    served_as_probe()
    hold = place_hold(first, "user", person.pk, "Court order", now=now)
    purge_expired(now=now)
    release_hold(second, hold.pk, now=now)
    disable_user(first, person.pk, "Left", now=now)
    request = request_erasure(first, "user", person.pk, "Asked in writing", now=now)
    decide_erasure(second, request.pk, approve=True, now=now)
    assert run_erasure(request.pk, FileStore(tmp_path), now=now).status == "completed"
    with rls_transaction(SYSTEM_CONTEXT):
        assert AppUser.objects.get(pk=person.pk).email.endswith("@erased.invalid")


def test_a_restore_drill_runs_without_owner_rights(
    make_user: MakeUser, served_as_probe: Served, tmp_path: Path, settings: Any
) -> None:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path)
    make_user(Role.SYSTEM_ADMIN)
    served_as_probe()
    assert run_restore_drill(FileStore(tmp_path), now=timezone.now()).open_accounts == 0


@pytest.mark.parametrize(
    "assignments",
    [
        "exported_at = now() + interval '1 day'",
        "exported_at = NULL",
        "reason = 'Another story'",
        "reason = '', target_id = gen_random_uuid()",
        "reason = '', control_type = 'account_released'",
        "reason = '', applied_at = now()",
        "replayed_at = now(), details = '[1]'",
    ],
)
def test_a_copied_restore_control_cannot_be_rewritten(served_as_probe: Served, assignments: str) -> None:
    served_as_probe()
    control = record_tombstone("account_held", uuid.uuid4(), "Typed", now=timezone.now())
    _set(control, "exported_at = now()")
    with pytest.raises(DatabaseError, match="append-only"):
        _set(control, assignments)


@pytest.mark.parametrize("other", ["target_id = gen_random_uuid()", "details = '[1]'", "reason = 'Another story'"])
def test_marking_a_control_as_copied_changes_nothing_else(served_as_probe: Served, other: str) -> None:
    served_as_probe()
    control = record_tombstone("account_held", uuid.uuid4(), "Typed", now=timezone.now())
    with pytest.raises(DatabaseError, match="append-only"):
        _set(control, f"exported_at = now(), {other}")


def test_an_erasure_may_empty_the_reason_of_a_copied_control(served_as_probe: Served) -> None:
    served_as_probe()
    control = record_tombstone("account_held", uuid.uuid4(), "Typed", now=timezone.now())
    _set(control, "exported_at = now()")
    _set(control, "reason = '', replayed_at = now()")
    with rls_transaction(SYSTEM_CONTEXT):
        assert RestoreTombstone.objects.get(pk=control.pk).reason == ""


def _set(control: RestoreTombstone, assignments: str) -> None:
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        statement = sql.SQL("UPDATE platform_restoretombstone SET {} WHERE id = %s").format(sql.SQL(assignments))
        cursor.execute(statement, [control.pk])
        assert cursor.rowcount == 1
