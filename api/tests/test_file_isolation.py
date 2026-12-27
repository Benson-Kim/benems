"""What the database itself refuses for files, exports and public figures, and what holds when requests race.
Needs the production database engine; row-level checks run as a role without special rights."""

from __future__ import annotations

import re
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta
from importlib import import_module
from typing import Any

import pytest
from django.apps import apps
from django.db import DatabaseError, IntegrityError, OperationalError, connection, connections, transaction
from django.utils import timezone

from apps.documents.domain.errors import DownloadRefusedError, UploadConflictError
from apps.documents.domain.purposes import PURPOSE_RULES, Purpose
from apps.documents.models import Document, DownloadToken
from apps.documents.services import downloads, uploads
from apps.documents.services.erasure import erase_files
from apps.documents.services.subjects import hold_subject
from apps.exports.models import Export, ExportFormat, ExportRows, ExportScope
from apps.exports.services import downloads as export_downloads
from apps.exports.services import generation, requests
from apps.filestore.models import DiscardedObject
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import ConflictError
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction
from apps.publications.domain.figures import EarlierFigures
from apps.publications.models import MembershipKey, PublicationSnapshot, SnapshotCohort
from apps.publications.services import membership, snapshots
from tests.conftest import as_probe, context_of, grant, register_scope
from tests.file_samples import plain_pdf
from tests.file_world import Graduates, People, Records, graduates, people, records

pytestmark = [pytest.mark.production_database, pytest.mark.django_db]
APPS = ("filestore", "documents", "exports", "publications")


@pytest.fixture(autouse=True)
def _production_database_only() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")


@pytest.fixture
def dataset() -> Iterator[People]:
    with people() as rows:
        yield rows


@pytest.fixture
def known() -> Iterator[Records]:
    with records() as entries:
        yield entries


@pytest.fixture
def source() -> Iterator[Graduates]:
    with graduates() as counted:
        yield counted


def _context(user: AppUser) -> ActorContext:
    return context_of(user)


def _user(*roles: Role) -> AppUser:
    user = AppUser.objects.create_user(f"{uuid.uuid4().hex}@example.invalid", must_enroll_mfa=False)
    for role in roles:
        grant(user, role)
    return user


def _document(owner: AppUser, **fields: Any) -> Document:
    values: dict[str, Any] = {
        "status": "available",
        "purpose": "report_card",
        "scope_type": "ORGANIZATION",
        "file_name": "x",
    }
    values |= {"kind": "pdf", "output_key": f"clean/{uuid.uuid4()}", "clean_size": 1, "available_at": timezone.now()}
    with rls_transaction(SYSTEM_CONTEXT):
        return Document.objects.create(created_by=owner, **{**values, **fields})


def _export(owner: AppUser) -> Export:
    with rls_transaction(SYSTEM_CONTEXT):
        export = Export.objects.create(
            dataset="d",
            dataset_label="D",
            columns=[],
            format="csv",
            purpose="p",
            sensitivity="personal",
            row_count=1,
            personal_records=1,
            approval_required=False,
            requested_by=owner,
            status="failed",
            expires_at=timezone.now() + timedelta(days=1),
        )
        ExportRows.objects.create(export=export, rows=[["Asha"]])
        ExportScope.objects.create(export=export, scope_type="ORGANIZATION")
    return export


def test_every_table_is_behind_forced_row_security() -> None:
    tables = {model._meta.db_table for name in APPS for model in apps.get_app_config(name).get_models()}
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT relname FROM pg_class WHERE relname = ANY (%s) AND relrowsecurity AND relforcerowsecurity",
            [sorted(tables)],
        )
        protected = {row[0] for row in cursor.fetchall()}
        cursor.execute(
            "SELECT tablename, policyname, coalesce(qual, '') || coalesce(with_check, '') FROM pg_policies"
            " WHERE tablename = ANY (%s)",
            [sorted(tables)],
        )
        policies = cursor.fetchall()
    assert len(tables) == 9
    assert protected == tables
    assert {table for table, _, _ in policies} == tables
    for _, policy, rule in policies:
        assert any(name in rule for name in ("app_actor_id", "app_is_system", "app_has_org_grant")), policy


def test_the_database_lets_in_exactly_the_roles_the_policy_names() -> None:
    documents = import_module("apps.documents.migrations.0006_committee_and_partner_scopes")
    publications = import_module("apps.publications.migrations.0002_row_security")
    wanted = {
        purpose.value: tuple(sorted(role.value for role in RULES[rule.action].roles))
        for purpose, rule in PURPOSE_RULES.items()
    }
    donors = import_module("apps.documents.migrations.0007_donor_reports")
    reports = tuple(sorted((*donors.DONOR_STAFF, *donors.DONOR)))
    assert wanted == {**documents.PURPOSE_READERS, Purpose.DONOR_REPORT.value: reports}
    staff = RULES[Action.PUBLICATION_PREPARE].roles | RULES[Action.PUBLICATION_PUBLISH].roles
    assert tuple(sorted(role.value for role in staff)) == publications.DRAFT_READERS
    assert {kind.value for kind in ScopeType} == {"ORGANIZATION", *documents.SCOPED_KINDS}


def test_the_rule_in_force_covers_every_purpose() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT qual FROM pg_policies WHERE policyname = 'documents_document_reader'")
        [(rule,)] = cursor.fetchall()
    assert set(re.findall(r"purpose\)?(?:::text)? = '(\w+)'", rule)) == {purpose.value for purpose in Purpose}


def test_documents_are_visible_by_role_scope_and_purpose(probe_role: str) -> None:
    alpha, beta = register_scope(ScopeType.SCHOOL, "Alpha High"), register_scope(ScopeType.SCHOOL, "Beta High")
    steward, liaison, nobody = _user(Role.RECORDS_STEWARD), _user(), _user()
    grant(liaison, Role.SCHOOL_LIAISON, ScopeType.SCHOOL, scope_id=alpha.pk, scope_ref="Alpha High")
    own = _document(steward, scope_type="SCHOOL", scope_id=alpha.pk)
    foreign = _document(steward, scope_type="SCHOOL", scope_id=beta.pk)
    wide = _document(steward)
    receipt = _document(steward, purpose="receipt", scope_type="SCHOOL", scope_id=alpha.pk)
    seen = {}
    for name, user in (("steward", steward), ("liaison", liaison), ("nobody", nobody)):
        with as_probe(_context(user)):
            seen[name] = set(Document.objects.values_list("pk", flat=True))
            assert Document.objects.update(file_name="changed") == 0
            assert Document.objects.all().delete()[0] == 0
    assert seen == {"steward": {own.pk, foreign.pk, wide.pk}, "liaison": {own.pk}, "nobody": set()}
    with as_probe(None):
        assert not Document.objects.exists()
    with as_probe(_context(steward)), pytest.raises(DatabaseError), transaction.atomic():
        Document.objects.create(created_by=steward, purpose="report_card", scope_type="ORGANIZATION", file_name="x")
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=liaison).update(revoked_at=timezone.now())
    with as_probe(_context(liaison)):
        assert not Document.objects.exists()
    assert receipt.pk not in seen["steward"]


def test_a_token_belongs_to_one_person_in_the_database_too(probe_role: str) -> None:
    alice, bob = _user(Role.RECORDS_STEWARD), _user(Role.RECORDS_STEWARD)
    document = _document(alice)
    downloads.issue_token(alice, "s" * 64, document.pk)
    with as_probe(_context(bob)):
        assert not DownloadToken.objects.exists()
        assert DownloadToken.objects.update(consumed_at=timezone.now()) == 0
        with pytest.raises(DatabaseError), transaction.atomic():
            DownloadToken.objects.create(
                token_hash="f" * 64,
                actor=alice,
                session_key_hash="s" * 64,
                document=document,
                expires_at=timezone.now() + timedelta(seconds=30),
            )
    with as_probe(_context(alice)):
        assert DownloadToken.objects.filter(consumed_at=None).update(consumed_at=timezone.now()) == 1


def test_a_token_cannot_be_made_to_live_longer() -> None:
    alice = _user(Role.RECORDS_STEWARD)
    downloads.issue_token(alice, "s" * 64, _document(alice).pk)
    with pytest.raises(DatabaseError), rls_transaction(SYSTEM_CONTEXT):
        DownloadToken.objects.update(expires_at=timezone.now() + timedelta(hours=1))


def test_exports_are_visible_only_to_whoever_asked(probe_role: str) -> None:
    alice, admin = _user(Role.RECORDS_STEWARD), _user(Role.SYSTEM_ADMIN)
    export = _export(alice)
    with as_probe(_context(alice)):
        assert list(Export.objects.values_list("pk", flat=True)) == [export.pk]
        assert Export.objects.update(personal_records=0) == 0
        assert not ExportRows.objects.exists()
        assert not ExportScope.objects.exists()
    with as_probe(_context(admin)):
        assert not Export.objects.exists()
    with as_probe(None):
        assert not Export.objects.exists()


def test_drafts_members_and_the_key_stay_hidden(probe_role: str) -> None:
    editor, reader = _user(Role.CONTENT_EDITOR), _user(Role.EVENT_COORDINATOR)
    approver = _user(Role.CONTENT_APPROVER)
    with graduates() as source:
        source.set(a=20)
        published = snapshots.prepare_figures(editor, source.key)
        snapshots.publish_figures(approver, published.pk)
        draft = snapshots.prepare_figures(editor, source.key)
    visible = {}
    for name, user in (("editor", editor), ("reader", reader)):
        with as_probe(_context(user)):
            visible[name] = set(PublicationSnapshot.objects.values_list("pk", flat=True))
            assert not SnapshotCohort.objects.exists()
            assert not MembershipKey.objects.exists()
            assert not DiscardedObject.objects.exists()
            assert PublicationSnapshot.objects.update(title="changed") == 0
    assert visible == {"editor": {published.pk, draft.pk}, "reader": {published.pk}}
    with as_probe(None):
        assert not PublicationSnapshot.objects.exists()


@pytest.fixture
def kept(source: Graduates) -> dict[str, Any]:
    """One of each row the database protects: a published, a discarded and a waiting snapshot, and an export."""
    editor, approver = _user(Role.CONTENT_EDITOR), _user(Role.CONTENT_APPROVER)
    source.set(a=20)
    published = snapshots.prepare_figures(editor, source.key)
    snapshots.publish_figures(approver, published.pk)
    discarded = snapshots.prepare_figures(editor, source.key)
    snapshots.discard_figures(editor, discarded.pk)
    waiting = snapshots.prepare_figures(editor, source.key)
    export = _export(editor)
    with rls_transaction(SYSTEM_CONTEXT):
        Export.objects.filter(pk=export.pk).update(
            declined_by=approver, decided_at=timezone.now(), decision_note="Checked"
        )
    return {"published": published.pk, "discarded": discarded.pk, "waiting": waiting.pk, "export": export.pk}


def _refused(table: str, statement: str, *values: Any) -> None:
    refused = pytest.raises(DatabaseError, match=f"{table} is append-only")
    with refused as caught, rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute(statement, values)
    assert getattr(caught.value.__cause__, "sqlstate", None) == "42501"


KEPT_TABLES = (
    "publications_snapshotcohort",
    "publications_publicationsnapshot",
    "publications_membershipkey",
    "exports_export",
)


@pytest.mark.parametrize("table", KEPT_TABLES)
def test_even_the_system_cannot_remove_a_kept_row(
    served_as_probe: Callable[[], None], kept: dict[str, Any], table: str
) -> None:
    served_as_probe()
    _refused(table, f"DELETE FROM {table}")  # noqa: S608 (a fixed table name)


@pytest.mark.parametrize("table", KEPT_TABLES)
def test_even_the_system_cannot_empty_a_kept_table(
    probe_role: str, served_as_probe: Callable[[], None], kept: dict[str, Any], table: str
) -> None:
    with connection.cursor() as cursor:
        cursor.execute(f"GRANT TRUNCATE ON ALL TABLES IN SCHEMA public TO {probe_role}")
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        for name in KEPT_TABLES:
            cursor.execute(f"ALTER TABLE {name} ENABLE TRIGGER {name}_no_truncate")
    served_as_probe()
    # Every table that refers to it is named, since the engine refuses the statement itself otherwise.
    others = {"exports_export": ", exports_exportrows, exports_exportscope"}
    others["publications_publicationsnapshot"] = ", publications_snapshotcohort"
    refused = pytest.raises(DatabaseError, match="append-only")
    with refused, rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute(f"TRUNCATE {table}{others.get(table, '')}")


def test_even_the_system_cannot_rewrite_who_was_counted(
    served_as_probe: Callable[[], None], kept: dict[str, Any]
) -> None:
    served_as_probe()
    _refused("publications_snapshotcohort", "UPDATE publications_snapshotcohort SET members = '{}'")


@pytest.mark.parametrize("name", ["published", "discarded"])
@pytest.mark.parametrize("change", ["title = 'Changed'", "figures = '{}'", "status = 'draft'"])
def test_even_the_system_cannot_rewrite_finished_figures(
    served_as_probe: Callable[[], None], kept: dict[str, Any], name: str, change: str
) -> None:
    served_as_probe()
    table = "publications_publicationsnapshot"
    _refused(table, f"UPDATE {table} SET {change} WHERE id = %s", kept[name])  # noqa: S608 (fixed text)


def test_a_waiting_draft_can_still_be_discarded(served_as_probe: Callable[[], None], kept: dict[str, Any]) -> None:
    served_as_probe()
    with rls_transaction(SYSTEM_CONTEXT):
        assert PublicationSnapshot.objects.filter(pk=kept["waiting"]).update(status="discarded") == 1


def test_the_key_can_only_be_sealed_again(served_as_probe: Callable[[], None], kept: dict[str, Any]) -> None:
    served_as_probe()
    _refused(
        "publications_membershipkey", "UPDATE publications_membershipkey SET created_at = now() + interval '1 day'"
    )
    with rls_transaction(SYSTEM_CONTEXT):
        assert MembershipKey.objects.update(sealed_key="sealed again") == 1


@pytest.mark.parametrize(
    "change",
    [
        "requested_by_id = declined_by_id",
        "created_at = created_at - interval '2 days'",
        "dataset = 'other'",
        "purpose = 'other'",
        "personal_records = 0",
        "row_count = 2",
        "sensitivity = 'none'",
        "approval_required = NOT approval_required",
        "declined_by_id = NULL",
        "decided_at = now() + interval '1 day'",
        "decision_note = ''",
    ],
)
def test_even_the_system_cannot_rewrite_a_request_or_its_decision(
    served_as_probe: Callable[[], None], kept: dict[str, Any], change: str
) -> None:
    served_as_probe()
    _refused("exports_export", f"UPDATE exports_export SET {change}")  # noqa: S608 (fixed text)


def test_an_approval_cannot_be_moved_to_someone_else(served_as_probe: Callable[[], None], dataset: People) -> None:
    dataset.fill(101)
    export = requests.request_export(
        _user(Role.RECORDS_STEWARD), requests.ExportRequest("test-people", ExportFormat.CSV, "Annual report")
    )
    requests.approve_export(_user(Role.SYSTEM_ADMIN), export.pk, "Checked")
    other = _user(Role.SYSTEM_ADMIN)
    served_as_probe()
    _refused("exports_export", "UPDATE exports_export SET approved_by_id = %s", other.pk)


def test_the_file_of_an_export_can_still_come_and_go(served_as_probe: Callable[[], None], kept: dict[str, Any]) -> None:
    served_as_probe()
    with rls_transaction(SYSTEM_CONTEXT):
        found = Export.objects.filter(pk=kept["export"])
        assert found.update(output_key=f"exports/{uuid.uuid4()}", download_count=3, attempts=2) == 1
        assert found.update(output_key="") == 1


@pytest.mark.parametrize(
    ("model", "field", "area"),
    [(Document, "output_key", "quarantine"), (Document, "quarantine_key", "clean"), (Export, "output_key", "clean")],
)
def test_a_file_key_belongs_to_its_own_area(model: Any, field: str, area: str) -> None:
    owner = _user()
    row: Any = _document(owner) if model is Document else _export(owner)
    with pytest.raises(IntegrityError, match="_area"), rls_transaction(SYSTEM_CONTEXT):
        model.objects.filter(pk=row.pk).update(**{field: f"{area}/{uuid.uuid4()}"})


def test_a_long_search_does_not_lose_its_connection(source: Graduates, monkeypatch: pytest.MonkeyPatch) -> None:
    source.set(a=20)
    seen: list[str] = []

    def allowed() -> str:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_setting('idle_in_transaction_session_timeout')")
            return str(cursor.fetchone()[0])

    def search(recalled: membership.Recalled) -> list[EarlierFigures]:
        seen.append(allowed())
        return []

    monkeypatch.setattr(membership, "earlier_figures", search)
    snapshots.prepare_figures(_user(Role.CONTENT_EDITOR), source.key)
    assert seen == ["1min"]


def _together(count: int, work: Callable[[int], str]) -> list[str]:
    barrier = threading.Barrier(count)
    outcomes: list[str] = []
    lock = threading.Lock()

    def run(index: int) -> None:
        barrier.wait()
        try:
            result = work(index)
        except Exception as exc:
            result = type(exc).__name__
        finally:
            connections.close_all()
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=run, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return sorted(outcomes)


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_of_simultaneous_uses_of_one_token_exactly_one_wins() -> None:
    alice = _user(Role.RECORDS_STEWARD)
    document = _document(alice)
    issued = downloads.issue_token(alice, "s" * 64, document.pk)

    def use(_: int) -> str:
        downloads.redeem_token(alice, "s" * 64, document.pk, issued.token)
        return "opened"

    assert _together(6, use) == [DownloadRefusedError.__name__] * 5 + ["opened"]


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_simultaneous_exports_cannot_each_look_small(dataset: People) -> None:
    alice = _user(Role.RECORDS_STEWARD)
    dataset.fill(60)

    def ask(_: int) -> str:
        request = requests.ExportRequest("test-people", ExportFormat.CSV, "Annual report to the board")
        return str(requests.request_export(alice, request).approval_required)

    assert _together(4, ask) == ["False", "True", "True", "True"]


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_an_export_is_decided_once(dataset: People) -> None:
    dataset.fill(101)
    export = requests.request_export(
        _user(Role.RECORDS_STEWARD), requests.ExportRequest("test-people", ExportFormat.CSV, "Annual report")
    )
    deciders = [_user(Role.SYSTEM_ADMIN) for _ in range(4)]

    def decide(index: int) -> str:
        choice = requests.approve_export if index % 2 else requests.decline_export
        choice(deciders[index], export.pk, "Checked")
        return "decided"

    assert _together(4, decide) == [ConflictError.__name__] * 3 + ["decided"]


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_each_waiting_file_is_claimed_by_one_worker() -> None:
    alice = _user(Role.RECORDS_STEWARD)
    now = timezone.now()
    waiting = {
        str(_document(alice, status="queued", queued_at=now, next_attempt_at=now, quarantine_key="").pk)
        for _ in range(3)
    }

    def claim(_: int) -> str:
        with rls_transaction(SYSTEM_CONTEXT):
            job = Document.claim(timezone.now())
        return str(job.pk) if job else "none"

    outcomes = _together(5, claim)
    assert {outcome for outcome in outcomes if outcome != "none"} == waiting
    assert outcomes.count("none") == 2


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_two_uploads_of_one_document_do_not_mix() -> None:
    alice = _user(Role.RECORDS_STEWARD)
    document = _document(alice, status="awaiting_upload", kind="", output_key="", clean_size=None, available_at=None)

    class Body:
        def __init__(self) -> None:
            self._parts = [plain_pdf(), b""]

        def read(self, size: int, /) -> bytes:
            return self._parts.pop(0) if self._parts else b""

    def upload(_: int) -> str:
        uploads.receive_file(alice, document.pk, Body(), len(plain_pdf()))
        return "stored"

    assert _together(4, upload) == [UploadConflictError.__name__] * 3 + ["stored"]


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_of_two_drafts_published_at_once_only_one_goes_out(source: Graduates) -> None:
    editor, approvers = _user(Role.CONTENT_EDITOR), [_user(Role.CONTENT_APPROVER) for _ in range(2)]
    drafts = []
    for size in (30, 31):
        source.set(a=20, b=size)
        drafts.append(snapshots.prepare_figures(editor, source.key))

    def publish(index: int) -> str:
        snapshots.publish_figures(approvers[index], drafts[index].pk)
        return "published"

    assert _together(2, publish) == [ConflictError.__name__, "published"]


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_a_record_cannot_move_while_a_file_is_added_to_it() -> None:
    record, other = uuid.uuid4(), uuid.uuid4()

    def wait_for(subject_id: uuid.UUID) -> str:
        with rls_transaction(SYSTEM_CONTEXT):
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '200ms'")
            hold_subject("test_record", subject_id)
        return "held"

    with rls_transaction(SYSTEM_CONTEXT):
        hold_subject("test_record", record)
        assert _together(2, lambda index: wait_for((record, other)[index])) == [OperationalError.__name__, "held"]


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_a_file_is_either_opened_before_its_erasure_or_not_at_all(known: Records) -> None:
    alice = _user(Role.RECORDS_STEWARD)
    for _ in range(5):
        record = known.add(ScopeType.ORGANIZATION, None)
        document = _document(alice, subject_type="test_record", subject_id=record)
        issued = downloads.issue_token(alice, "s" * 64, document.pk)

        def act(
            index: int, document: Document = document, token: str = issued.token, record: uuid.UUID = record
        ) -> str:
            if index:
                with rls_transaction(SYSTEM_CONTEXT):
                    erase_files([record], now=timezone.now())
                return "erased"
            opened = downloads.redeem_token(alice, "s" * 64, document.pk, token)
            return "opened" if opened.output_key else "opened without a file"

        assert _together(2, act) in (["erased", "opened"], sorted([DownloadRefusedError.__name__, "erased"]))


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_an_export_withdrawn_while_it_is_opened_is_refused(dataset: People) -> None:
    alice = _user(Role.RECORDS_STEWARD)
    dataset.fill(1)
    request = requests.ExportRequest("test-people", ExportFormat.CSV, "Annual report to the board")
    export = requests.request_export(alice, request)
    generation.process_next(timezone.now())
    locked, started = threading.Event(), threading.Event()

    def act(index: int) -> str:
        if index:
            with rls_transaction(SYSTEM_CONTEXT):
                held = Export.objects.select_for_update().get(pk=export.pk)
                locked.set()
                started.wait(20)
                held.expires_at = timezone.now()
                held.save(update_fields=["expires_at"])
            return "withdrawn"
        locked.wait(20)
        started.set()
        export_downloads.open_export(alice, export.pk)
        return "opened"

    assert _together(2, act) == [ConflictError.__name__, "withdrawn"]
    with rls_transaction(SYSTEM_CONTEXT):
        assert Export.objects.get(pk=export.pk).download_count == 0
