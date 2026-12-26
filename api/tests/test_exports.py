"""Exports: who gets which rows, when a second person is needed, and what is in the file."""

from __future__ import annotations

import base64
import csv
import io
import json
import uuid
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pikepdf
import pytest
from django.core.management import call_command
from django.db import DatabaseError, IntegrityError, transaction
from django.test import Client
from django.utils import timezone

from apps.exports.domain.cells import csv_cell, neutralize, without_missing_accents
from apps.exports.domain.datasets import (
    Column,
    Reach,
    Row,
    RowScope,
    Sensitivity,
    register_dataset,
    unregister_dataset,
)
from apps.exports.models import Export, ExportFormat, ExportRows
from apps.exports.services import downloads as export_downloads
from apps.exports.services import generation, requests
from apps.exports.services.rendering import FORMATS, Sheet
from apps.identity.api import decorators
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, UserSession
from apps.platform.domain.errors import PermissionDeniedError, PreconditionFailedError
from apps.platform.models import AuditEvent, OutboxMessage
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction
from apps.platform.services.sensitive_reads import SensitiveRead, register_sensitive_read_guard
from tests.conftest import choose, grant, post, register_scope, sign_in
from tests.file_world import ORGANIZATION, People, people

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]
PURPOSE = "Annual report to the board"


@pytest.fixture
def dataset() -> Iterator[People]:
    with people() as rows:
        yield rows


def ask(client: Client, **fields: object) -> Any:
    return post(client, "/api/v1/exports", {"dataset": "test-people", "format": "csv", "purpose": PURPOSE, **fields})


def decide(client: Client, export_id: str, verb: str = "approve") -> Any:
    return post(client, f"/api/v1/exports/{export_id}/{verb}", {"note": "Checked"})


def fetch(client: Client, export_id: str) -> Any:
    return client.post(f"/api/v1/exports/{export_id}/download", {}, content_type="application/json")


def _write() -> None:
    call_command("process_files", "--once")


def _records(content: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(content.decode("utf-8-sig"), newline="")))


def test_a_small_export_is_written_and_downloaded(make_user: MakeUser, dataset: People) -> None:
    dataset.fill(3)
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    made = ask(client)
    assert made.status_code == 201
    body = made.json()
    assert (body["status"], body["approval_required"], body["row_count"]) == ("queued", False, 3)
    assert body["columns"] == ["Name", "Balance"], "sensitive columns are left out unless named"
    assert fetch(client, body["id"]).status_code == 409
    _write()
    response = fetch(client, body["id"])
    assert response.status_code == 200
    content = b"".join(response.streaming_content)
    assert _records(content) == [["Name", "Balance"], ["Person 0", "0"], ["Person 1", "1"], ["Person 2", "2"]]
    assert response["Content-Disposition"].startswith('attachment; filename="test-people-')
    assert response["Content-Security-Policy"] == "sandbox; default-src 'none'"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert set(response["Cache-Control"].split(", ")) == {"private", "no-store"}
    with rls_transaction(SYSTEM_CONTEXT):
        assert not ExportRows.objects.exists(), "the rows are forgotten once the file exists"
        actions = list(
            AuditEvent.objects.filter(resource_type="export").order_by("sequence").values_list("action", flat=True)
        )
        assert "Person" not in repr(list(AuditEvent.objects.values_list("metadata", flat=True)))
    assert actions == ["export.request", "export.write", "export.download"]
    assert client.get(f"/api/v1/exports/{body['id']}").json()["download_count"] == 1


def test_creating_and_downloading_need_a_fresh_second_factor(make_user: MakeUser, dataset: People) -> None:
    dataset.fill(1)
    user = make_user(Role.RECORDS_STEWARD)
    export_id = ask(sign_in(user)).json()["id"]
    _write()
    stale = sign_in(user, step_up=False)
    UserSession.objects.filter(user=user).update(mfa_verified_at=None)
    for response in (ask(stale), fetch(stale, export_id), decide(stale, export_id)):
        assert (response.status_code, response.json()["error"]["code"]) == (403, "step_up_required")


@pytest.mark.parametrize(("rows", "held"), [(100, False), (101, True)])
def test_the_limit_is_one_hundred_people(make_user: MakeUser, dataset: People, rows: int, held: bool) -> None:
    dataset.fill(rows)
    body = ask(sign_in(make_user(Role.RECORDS_STEWARD))).json()
    assert body["approval_required"] is held
    assert body["status"] == ("awaiting_approval" if held else "queued")


def test_a_row_about_several_people_counts_each_of_them(make_user: MakeUser, dataset: People) -> None:
    scope = RowScope(ScopeType.ORGANIZATION)
    family = frozenset(f"child:{n}" for n in range(51))
    dataset.found = [Row(scope, ("Family", 1, "", ""), frozenset(f"{n}:{c}" for c in family)) for n in range(2)]
    body = ask(sign_in(make_user(Role.RECORDS_STEWARD))).json()
    assert (body["row_count"], body["personal_records"], body["approval_required"]) == (2, 102, True)


def test_splitting_a_large_export_does_not_avoid_approval(make_user: MakeUser, dataset: People) -> None:
    user, other = make_user(Role.RECORDS_STEWARD), make_user(Role.RECORDS_STEWARD)
    start = timezone.now()

    def held(person: AppUser, hours: float) -> bool:
        request = requests.ExportRequest("test-people", ExportFormat.CSV, PURPOSE)
        return requests.request_export(person, request, now=start + timedelta(hours=hours)).approval_required

    dataset.fill(60)
    assert held(user, 0) is False
    assert held(user, 0) is True
    dataset.found = dataset.found[:40]
    assert held(user, 1) is False
    dataset.found = dataset.found[:1]
    assert held(user, 23.9) is True
    assert held(user, 24.1) is False, "the first no longer counts"
    assert held(other, 1) is False


@pytest.mark.parametrize("column", ["health", "concern"])
def test_a_sensitive_field_always_needs_a_second_person(make_user: MakeUser, dataset: People, column: str) -> None:
    dataset.fill(1)
    user = make_user()
    grant(user, Role.RECORDS_STEWARD, sensitivity_tier="safeguarding", has_safeguarding_grant=True)
    body = ask(sign_in(user), columns=["name", column]).json()
    assert (body["approval_required"], body["status"]) == (True, "awaiting_approval")


def test_a_sensitive_field_needs_clearance_to_ask_and_to_approve(make_user: MakeUser, dataset: People) -> None:
    dataset.fill(1)
    plain, cleared = make_user(Role.RECORDS_STEWARD), make_user()
    grant(cleared, Role.RECORDS_STEWARD, sensitivity_tier="safeguarding", has_safeguarding_grant=True)
    refused = ask(sign_in(plain), columns=["concern"])
    assert refused.status_code == 400
    assert "within your access" in refused.json()["error"]["message"]
    export_id = ask(sign_in(cleared), columns=["concern"]).json()["id"]
    client = sign_in(plain)
    assert client.get("/api/v1/exports/approvals").json()["items"] == []
    assert decide(client, export_id).status_code == 404


def test_someone_else_approves_and_only_the_requester_downloads(make_user: MakeUser, dataset: People) -> None:
    dataset.fill(101)
    requester, approver = sign_in(make_user(Role.RECORDS_STEWARD)), sign_in(make_user(Role.LEADERSHIP_COORDINATOR))
    export_id = ask(requester).json()["id"]
    _write()
    assert fetch(requester, export_id).status_code == 409
    waiting = approver.get("/api/v1/exports/approvals").json()["items"]
    assert [item["id"] for item in waiting] == [export_id]
    assert decide(approver, export_id).json()["status"] == "queued"
    assert decide(approver, export_id, "decline").status_code == 409
    _write()
    assert fetch(requester, export_id).status_code == 200
    assert fetch(approver, export_id).status_code == 404
    with rls_transaction(SYSTEM_CONTEXT):
        assert set(OutboxMessage.objects.values_list("event_type", flat=True)) == {
            "exports.approval_needed",
            "exports.decided",
        }


def test_nobody_approves_their_own_export(make_user: MakeUser, dataset: People) -> None:
    dataset.fill(101)
    user = make_user(Role.LEADERSHIP_COORDINATOR)
    client = sign_in(user)
    export_id = ask(client).json()["id"]
    assert client.get("/api/v1/exports/approvals").json()["items"] == []
    for verb in ("approve", "decline"):
        assert decide(client, export_id, verb).status_code == 403
    with rls_transaction(SYSTEM_CONTEXT):
        export = Export.objects.get(pk=export_id)
        with pytest.raises(PermissionDeniedError):
            export.approve(user, "note", timezone.now())
        for field in ("approved_by", "declined_by"):
            with pytest.raises(IntegrityError, match="no_self_decision"), transaction.atomic():
                Export.objects.filter(pk=export_id).update(**{field: user})
        with pytest.raises(IntegrityError, match="not_written_before_approval"), transaction.atomic():
            Export.objects.filter(pk=export_id).update(status="queued")
        with pytest.raises(DatabaseError, match=r"needs_approval|append-only"), transaction.atomic():
            Export.objects.filter(pk=export_id).update(approval_required=False)


def test_a_declined_export_forgets_its_rows(make_user: MakeUser, dataset: People) -> None:
    dataset.fill(101)
    export_id = ask(sign_in(make_user(Role.RECORDS_STEWARD))).json()["id"]
    assert decide(sign_in(make_user(Role.SYSTEM_ADMIN)), export_id, "decline").json()["status"] == "declined"
    with rls_transaction(SYSTEM_CONTEXT):
        assert not ExportRows.objects.exists()


def test_what_was_approved_is_what_is_written(make_user: MakeUser, dataset: People) -> None:
    dataset.fill(101)
    requester = sign_in(make_user(Role.RECORDS_STEWARD))
    export_id = ask(requester).json()["id"]
    dataset.fill(400, prefix="Later")
    decide(sign_in(make_user(Role.SYSTEM_ADMIN)), export_id)
    _write()
    content = b"".join(fetch(requester, export_id).streaming_content)
    assert len(_records(content)) == 102
    assert b"Later" not in content


def test_rows_outside_the_persons_schools_never_leave(make_user: MakeUser, dataset: People) -> None:
    school, other = register_scope(ScopeType.SCHOOL, "Alpha High"), register_scope(ScopeType.SCHOOL, "Beta High")
    own, foreign = RowScope(ScopeType.SCHOOL, school.pk), RowScope(ScopeType.SCHOOL, other.pk)
    dataset.fill(2, own, "Own")
    dataset.fill(2, foreign, "Foreign")
    dataset.fill(2, prefix="Everywhere")
    user = make_user()
    grant(user, Role.SCHOLARSHIP_COORDINATOR, ScopeType.SCHOOL, scope_id=school.pk, scope_ref="Alpha High")
    client = sign_in(user)
    body = ask(client).json()
    assert body["row_count"] == 2
    assert dataset.reaches[-1].scopes == frozenset({own})
    _write()
    content = b"".join(fetch(client, body["id"]).streaming_content)
    assert b"Own" in content
    assert b"Foreign" not in content
    assert b"Everywhere" not in content


def test_an_approver_sees_only_exports_they_could_open(make_user: MakeUser, dataset: People) -> None:
    school, other = register_scope(ScopeType.SCHOOL, "Alpha High"), register_scope(ScopeType.SCHOOL, "Beta High")
    dataset.fill(60, RowScope(ScopeType.SCHOOL, school.pk), "A")
    dataset.fill(60, RowScope(ScopeType.SCHOOL, other.pk), "B")
    export_id = ask(sign_in(make_user(Role.RECORDS_STEWARD))).json()["id"]
    partial = make_user()
    grant(partial, Role.RECORDS_STEWARD, ScopeType.SCHOOL, scope_id=school.pk, scope_ref="Alpha High")
    client = sign_in(partial)
    assert client.get("/api/v1/exports/approvals").json()["items"] == []
    assert decide(client, export_id).status_code == 404
    second = grant(partial, Role.RECORDS_STEWARD, ScopeType.SCHOOL, scope_id=other.pk, scope_ref="Beta High")
    # A grant for each school opens neither export: only one of them counts at a time.
    assert choose(client, second).get("/api/v1/exports/approvals").json()["items"] == []
    choose(client, grant(partial, Role.RECORDS_STEWARD))
    assert len(client.get("/api/v1/exports/approvals").json()["items"]) == 1
    assert decide(client, export_id).status_code == 200


def test_both_the_export_and_the_reading_must_be_allowed_where_the_rows_are(
    make_user: MakeUser, dataset: People
) -> None:
    event = register_scope(ScopeType.EVENT, "Camp")
    retreat = register_scope(ScopeType.RETREAT_DAY, "Week one", parent=event)
    school = register_scope(ScopeType.SCHOOL, "Alpha High")
    dataset.read_action = Action.PUBLICATION_PREPARE
    for scope in (RowScope(ScopeType.EVENT, event.pk), RowScope(ScopeType.SCHOOL, school.pk)):
        dataset.fill(2, scope, "Hidden")
    dataset.fill(3, RowScope(ScopeType.RETREAT_DAY, retreat.pk), "Shared")
    user = make_user()
    whole_event = {"scope_id": event.pk, "scope_ref": "Camp", "include_descendants": True}
    # The coordinator may export here but not read, and the editor may read but not export.
    exporter = grant(user, Role.SCHOLARSHIP_COORDINATOR, ScopeType.EVENT, **whole_event)
    reader = grant(user, Role.CONTENT_EDITOR, ScopeType.SCHOOL, scope_id=school.pk, scope_ref="Alpha High")
    both = grant(user, Role.RECORDS_STEWARD, ScopeType.RETREAT_DAY, scope_id=retreat.pk, scope_ref="Week one")
    client = sign_in(user)
    assert ask(choose(client, exporter)).status_code == 400
    assert ask(choose(client, reader)).status_code == 403
    assert ask(choose(client, both)).json()["row_count"] == 3
    reach = dataset.reaches[-1]
    assert (reach.everything, reach.scopes) == (False, frozenset({RowScope(ScopeType.RETREAT_DAY, retreat.pk)}))
    assert not reach.events_with_retreats


def test_a_grant_without_clearance_adds_nothing_to_the_reach(make_user: MakeUser, dataset: People) -> None:
    school = register_scope(ScopeType.SCHOOL, "Alpha High")
    dataset.fill(1, RowScope(ScopeType.SCHOOL, school.pk))
    user = make_user()
    grant(user, Role.SCHOLARSHIP_COORDINATOR, ScopeType.SCHOOL, scope_id=school.pk, scope_ref="Alpha High")
    refused = ask(sign_in(user), columns=["concern"])
    assert refused.status_code == 400
    assert dataset.reaches == [Reach(everything=False)]


def test_rows_left_out_do_not_count_towards_the_limit(
    make_user: MakeUser, dataset: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(requests, "MAX_PDF_ROWS", 3)
    school, other = register_scope(ScopeType.SCHOOL, "Alpha High"), register_scope(ScopeType.SCHOOL, "Beta High")
    dataset.fill(50, RowScope(ScopeType.SCHOOL, other.pk), "Foreign")
    dataset.fill(3, RowScope(ScopeType.SCHOOL, school.pk), "Own")
    user = make_user()
    grant(user, Role.SCHOLARSHIP_COORDINATOR, ScopeType.SCHOOL, scope_id=school.pk, scope_ref="Alpha High")
    client = sign_in(user)
    made = ask(client, format="pdf")
    assert (made.status_code, made.json()["row_count"]) == (201, 3)
    dataset.fill(1, RowScope(ScopeType.SCHOOL, school.pk), "More")
    refused = ask(client, format="pdf")
    assert refused.status_code == 400
    assert "more than 3 rows" in refused.json()["error"]["message"]
    assert "50" not in refused.json()["error"]["message"]


def test_a_wide_export_cannot_be_a_pdf(make_user: MakeUser, dataset: People) -> None:
    dataset.columns = tuple(Column(f"c{n}", f"C{n}", Sensitivity.PERSONAL) for n in range(13))
    dataset.found = [Row(ORGANIZATION, tuple(range(13)), frozenset({"p"}))]
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    refused = ask(client, format="pdf")
    assert refused.status_code == 400
    assert "CSV or JSON" in refused.json()["error"]["message"]
    assert ask(client, format="csv").status_code == 201
    assert ask(client, format="pdf", columns=[f"c{n}" for n in range(12)]).status_code == 201


@pytest.mark.parametrize("key", ["", "Upper", "a b", "../x", "-start", "a" * 65, "end\n"])
def test_a_dataset_needs_a_plain_key(key: str) -> None:
    with pytest.raises(ValueError, match="dataset key"):
        register_dataset(People(key=key))


def test_downloads_are_limited_and_count_every_person(
    make_user: MakeUser, dataset: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset.fill(40)
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    export_id = ask(client).json()["id"]
    seen: list[SensitiveRead] = []
    previous = register_sensitive_read_guard(seen.append)
    monkeypatch.setattr(decorators, "check_rate_limit", lambda key, limit, window: check_rate_limit(key, 3, window))
    try:
        assert fetch(client, export_id).status_code == 409, "not written yet"
        _write()
        assert [fetch(client, export_id).status_code for _ in range(3)] == [200, 200, 429]
    finally:
        register_sensitive_read_guard(previous)
    assert [(read.record_ids, read.records) for read in seen] == [((export_id,), 40)] * 2


def test_a_refused_read_is_neither_counted_nor_recorded(make_user: MakeUser, dataset: People) -> None:
    dataset.fill(1)
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    export_id = ask(client).json()["id"]
    _write()

    def refuse(read: SensitiveRead) -> None:
        raise PreconditionFailedError("Confirm it is you.")

    previous = register_sensitive_read_guard(refuse)
    try:
        assert fetch(client, export_id).status_code == PreconditionFailedError.status_code
    finally:
        register_sensitive_read_guard(previous)
    with rls_transaction(SYSTEM_CONTEXT):
        assert Export.objects.get(pk=export_id).download_count == 0
        assert not AuditEvent.objects.filter(action="export.download", outcome="success").exists()


def test_an_export_that_expires_while_it_is_opened_is_refused(
    make_user: MakeUser, dataset: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset.fill(1)
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    export_id = ask(client).json()["id"]
    _write()

    def expire_first(context: ActorContext) -> Any:
        with rls_transaction(SYSTEM_CONTEXT):
            Export.objects.filter(pk=export_id).update(expires_at=timezone.now())
        return rls_transaction(context)

    monkeypatch.setattr(export_downloads, "rls_transaction", expire_first)
    assert fetch(client, export_id).status_code == 409


def test_access_is_judged_again_at_download(make_user: MakeUser, dataset: People) -> None:
    dataset.fill(1)
    user = make_user(Role.RECORDS_STEWARD)
    client = sign_in(user)
    export_id = ask(client).json()["id"]
    _write()
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=user).update(revoked_at=timezone.now())
    grant(user, Role.CONTENT_EDITOR)
    assert fetch(client, export_id).status_code == 403
    with rls_transaction(SYSTEM_CONTEXT):
        assert AuditEvent.objects.filter(action="export.download", outcome="denied").count() == 1


def test_a_file_expires_after_a_day_and_is_removed(make_user: MakeUser, dataset: People, private_files: Path) -> None:
    dataset.fill(1)
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    export_id = ask(client).json()["id"]
    _write()
    assert len([path for path in private_files.rglob("*") if path.is_file()]) == 1
    with rls_transaction(SYSTEM_CONTEXT):
        Export.objects.filter(pk=export_id).update(expires_at=timezone.now())
    assert fetch(client, export_id).status_code == 409
    _write()
    assert client.get(f"/api/v1/exports/{export_id}").json()["status"] == "expired"
    assert [path for path in private_files.rglob("*") if path.is_file()] == []


def test_a_failed_write_is_retried(make_user: MakeUser, dataset: People, monkeypatch: pytest.MonkeyPatch) -> None:
    dataset.fill(1)
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    export_id = ask(client).json()["id"]
    with monkeypatch.context() as patch:
        patch.setattr(generation, "_sheet", _raise)
        assert generation.process_next(timezone.now())
    assert client.get(f"/api/v1/exports/{export_id}").json()["status"] == "queued"
    assert generation.process_next(timezone.now() + timedelta(hours=2))
    assert client.get(f"/api/v1/exports/{export_id}").json()["status"] == "ready"


def _raise(*args: object) -> None:
    raise RuntimeError("cannot draw")


@pytest.mark.parametrize(
    "fields",
    [
        {"purpose": "short"},
        {"columns": ["name", "name"]},
        {"columns": ["password"]},
        {"format": "doc"},
        {"format": "word"},
        {"extra": 1},
    ],
)
def test_an_unclear_request_is_refused(make_user: MakeUser, dataset: People, fields: dict[str, object]) -> None:
    dataset.fill(1)
    assert ask(sign_in(make_user(Role.RECORDS_STEWARD)), **fields).status_code == 400


def test_unknown_datasets_and_roles_without_export_are_refused(make_user: MakeUser, dataset: People) -> None:
    steward = sign_in(make_user(Role.RECORDS_STEWARD))
    assert ask(steward, dataset="nothing").status_code == 404
    assert steward.get(f"/api/v1/exports/{uuid.uuid4()}").status_code == 404
    offered = steward.get("/api/v1/exports/datasets").json()["items"]
    assert {item["key"] for item in offered} >= {"test-people", "public-counts"}
    outsider = sign_in(make_user(Role.CONTENT_EDITOR))
    assert ask(outsider).status_code == 403
    assert outsider.get("/api/v1/exports/datasets").status_code == 403
    assert outsider.get("/api/v1/exports/approvals").status_code == 403


def test_a_withdrawn_dataset_can_no_longer_be_downloaded(make_user: MakeUser, dataset: People) -> None:
    dataset.fill(1)
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    export_id = ask(client).json()["id"]
    _write()
    unregister_dataset(dataset.key)
    assert fetch(client, export_id).status_code == 403


@pytest.mark.parametrize(
    "text",
    [
        "=1+1",
        "+1",
        "-1",
        "@SUM(A1)",
        "\t=1",
        "\r=1",
        "\n=1",
        "\tplain",
        "   =1",
        "\u00a0=1",
        "\ufeff=1",
        "\u200b\u202e=1",
        "\uff1d1",
        "\x00=1",
        "|cmd",
        "%0A",
        "\u2066=1+1",
        "\u2069\u2060=1",
        "\uff5ccmd",
        "\uff05=1",
    ],
)
def test_text_that_would_run_in_a_spreadsheet_is_marked(text: str) -> None:
    assert neutralize(text).startswith("'")
    row = next(csv.reader(io.StringIO(_csv([[text]]), newline="")))
    assert row[0].startswith("'")


def test_formulas_after_a_line_break_are_marked_too() -> None:
    assert neutralize("ok\r\n=1") == "ok\r\n'=1"
    assert neutralize("ok\n  @x") == "ok\n'  @x"


def _csv(rows: list[list[Any]]) -> str:
    sheet = Sheet(title="t", subtitle="s", header=["a"], rows=rows)
    return FORMATS[ExportFormat.CSV].write(sheet).decode("utf-8-sig").split("\r\n", 1)[1]


def test_numbers_and_ordinary_text_stay_as_they_are() -> None:
    assert [csv_cell(value) for value in (-5, Decimal("-1.50"), -0.5, None, date(2026, 1, 2))] == [
        "-5",
        "-1.50",
        "-0.5",
        "",
        "2026-01-02",
    ]
    assert neutralize("Wanjikũ O'Neill - 5") == "Wanjikũ O'Neill - 5"


def test_quotes_commas_and_line_breaks_survive_a_round_trip() -> None:
    value = 'He said "hi", then\r\nleft'
    text = _csv([[value]])
    assert text == '"He said ""hi"", then\r\nleft"\r\n'
    assert next(csv.reader(io.StringIO(text, newline=""))) == [value]


def test_json_keeps_types_and_accents() -> None:
    sheet = Sheet("t", "s", ["name", "amount", "n"], [["Njeri ĩ", Decimal("10.50"), -3]])
    content = FORMATS[ExportFormat.JSON].write(sheet)
    assert json.loads(content) == [{"name": "Njeri ĩ", "amount": "10.50", "n": -3}]
    assert "ĩ" in content.decode()


def test_markup_in_a_pdf_cell_is_drawn_and_never_followed(tmp_path: Path) -> None:
    secret = tmp_path / "secret.png"
    hostile = [f'<img src="{secret.as_uri()}"/>', '<a href="javascript:x">x</a>', "<b>&", "Wanjikũ\nsecond", "x" * 4000]
    content = FORMATS[ExportFormat.PDF].write(Sheet("<i>T", "s", ["a"], [[value] for value in hostile]))
    with pikepdf.open(io.BytesIO(content)) as pdf:
        assert all("/Annots" not in page and "/XObject" not in page.get("/Resources", {}) for page in pdf.pages)
        assert "/OpenAction" not in pdf.Root
        assert "/Names" not in pdf.Root


def test_control_characters_and_long_text_do_not_stop_a_pdf() -> None:
    controls = "a\x0bb\x0cc\x1cd\x1de\x1ef\x1fg\x00h\ud800i\r\nj\rk"
    rows = [[controls, "x" * 5000], ["word " * 2000, "a\n" * 3000]]
    content = FORMATS[ExportFormat.PDF].write(Sheet("T\x0b", "s\x1c", ["a\x0c", "b" * 300], rows))
    with pikepdf.open(io.BytesIO(content)) as pdf:
        assert len(pdf.pages) > 1


def test_a_pdf_cell_of_many_lines_is_cut_before_it_takes_too_long() -> None:
    lines, blank = "\n".join(str(n) for n in range(400)), "\n" * 1_000
    content = FORMATS[ExportFormat.PDF].write(Sheet("T", "s", ["a", "b"], [[lines, blank], [f"x{blank}y", "z"]]))
    with pikepdf.open(io.BytesIO(content)) as pdf:
        assert len(pdf.pages) == 1


def test_only_text_a_pdf_can_hold_is_drawn() -> None:
    drawable = frozenset(map(ord, "abc"))
    assert without_missing_accents("a\x0bb\r\nc\r\t \x1ca\x00\x85b", drawable) == ("a\nb\nc\n\t  a\nb", False)


def test_a_dataset_that_returns_broken_rows_is_an_error_and_not_a_partial_export(
    make_user: MakeUser, dataset: People
) -> None:
    dataset.found = [Row(RowScope(ScopeType.ORGANIZATION), ("only one",))]
    with pytest.raises(ValueError, match="does not match"):
        requests.request_export(
            make_user(Role.RECORDS_STEWARD), requests.ExportRequest("test-people", ExportFormat.CSV, PURPOSE)
        )


def test_refused_requests_count_towards_the_limit(
    make_user: MakeUser, dataset: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decorators, "check_rate_limit", lambda key, limit, window: check_rate_limit(key, 2, window))
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    assert [ask(client).status_code for _ in range(3)] == [400, 400, 429]


def test_the_approval_list_says_nothing_about_exports_left_out(make_user: MakeUser, dataset: People) -> None:
    school, other = register_scope(ScopeType.SCHOOL, "Alpha High"), register_scope(ScopeType.SCHOOL, "Beta High")
    requester = sign_in(make_user(Role.RECORDS_STEWARD))
    asked = []
    for scope in (school, other, school):
        dataset.found.clear()
        dataset.fill(101, RowScope(ScopeType.SCHOOL, scope.pk))
        asked.append(ask(requester).json()["id"])
    partial = make_user()
    grant(partial, Role.RECORDS_STEWARD, ScopeType.SCHOOL, scope_id=school.pk, scope_ref="Alpha High")
    client, seen, cursor = sign_in(partial), [], ""
    for _ in range(4):
        query = {"limit": "1", **({"cursor": cursor} if cursor else {})}
        page = client.get("/api/v1/exports/approvals", query).json()
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
        assert asked[1] not in base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("latin-1")
    assert seen == [asked[0], asked[2]]
    assert client.get("/api/v1/exports/approvals", {"cursor": "made-up"}).status_code == 400


def test_a_semicolon_cannot_start_a_new_cell() -> None:
    """Spreadsheets in many regions split on semicolons, so every cell is quoted."""
    assert _csv([["Asha;=1+1", 5]]).splitlines()[-1] == '"Asha;=1+1","5"'
