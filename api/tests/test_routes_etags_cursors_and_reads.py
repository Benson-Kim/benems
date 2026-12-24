"""Shared API plumbing: the route registry, ETag preconditions, cursor paging and the sensitive-read hook."""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.http import HttpRequest, HttpResponse, HttpResponseBase, JsonResponse
from django.test import RequestFactory
from django.urls import resolve
from django.utils import timezone

from apps.identity.api.decorators import idempotent_endpoint
from apps.identity.api.openapi import build_openapi_spec
from apps.identity.api.routing import EndpointSpec, Route, endpoint
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AccessRequest, AppUser, ScopeNode
from apps.platform.domain.errors import (
    ConflictError,
    PreconditionFailedError,
    PreconditionRequiredError,
    ValidationError,
)
from apps.platform.http import middleware
from apps.platform.http.etag import etag_for, if_match, parse_if_match, require_if_match, sends_etag, with_etag
from apps.platform.models import IdempotencyRecord
from apps.platform.services import sensitive_reads
from apps.platform.services.paging import MAX_PAGE_SIZE, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from apps.platform.services.shared_cache import UnreadableCacheValueError, decode_value, encode_value
from config import routes


def test_every_registered_route_is_served_at_its_documented_path() -> None:
    for route in routes.api_routes():
        concrete = re.sub(r"\{\w+_id\}", lambda _: str(uuid.uuid4()), route.openapi_path)
        assert resolve(concrete).url_name == route.name


def test_a_path_claimed_twice_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes, "ROUTE_MODULES", ("apps.identity.api.urls", "apps.identity.api.urls"))
    with pytest.raises(ValueError, match="registered by both"):
        routes.api_routes()


def test_an_etag_is_strong_and_made_from_the_version() -> None:
    assert etag_for(0) == '"0"'
    assert etag_for(41) == '"41"'
    for bad in (-1, True, "3"):
        with pytest.raises(ValueError, match="non-negative"):
            etag_for(bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("header", [None, "", "   ", "*"])
def test_a_missing_or_wildcard_if_match_is_a_428(header: str | None) -> None:
    with pytest.raises(PreconditionRequiredError) as caught:
        parse_if_match(header)
    assert (caught.value.status_code, caught.value.code) == (428, "precondition_required")


def test_if_match_accepts_the_current_version_only() -> None:
    parse_if_match('"7"').check(7)
    parse_if_match(' "6" , "7" ').check(7)
    with pytest.raises(PreconditionFailedError) as caught:
        parse_if_match('"6"').check(7)
    assert caught.value.status_code == 412


def test_a_weak_tag_never_satisfies_if_match() -> None:
    with pytest.raises(PreconditionFailedError):
        parse_if_match('W/"7"').check(7)


@pytest.mark.parametrize("header", ["7", '"7', '"7" "8"', '"a\x00"', '"' + "9" * 1100 + '"'])
def test_a_malformed_if_match_is_a_400(header: str) -> None:
    with pytest.raises(ValidationError):
        parse_if_match(header)


def _versioned_view() -> Any:
    @endpoint(EndpointSpec("changeThing", "Change a thing.", "things", None, status=204))
    @require_if_match
    def change(request: HttpRequest) -> HttpResponseBase:
        if_match(request).check(3)
        return with_etag(HttpResponse(status=204), 4)

    return change


def test_the_if_match_decorator_refuses_before_the_view_runs() -> None:
    view = _versioned_view()
    factory = RequestFactory()
    with pytest.raises(PreconditionRequiredError):
        view(factory.post("/x"))
    with pytest.raises(PreconditionFailedError):
        view(factory.post("/x", headers={"If-Match": '"2"'}))
    response = view(factory.post("/x", headers={"If-Match": '"3"'}))
    assert response["ETag"] == '"4"'


def test_the_openapi_document_describes_if_match_and_etags() -> None:
    @endpoint(EndpointSpec("readThing", "Read a thing.", "things", None))
    @sends_etag
    def read(request: HttpRequest) -> HttpResponseBase:
        return HttpResponse()

    spec = build_openapi_spec((Route("things", "/api/v1/things", "things", {"GET": read, "POST": _versioned_view()}),))
    item = spec["paths"]["/api/v1/things"]
    header = next(p for p in item["post"]["parameters"] if p["name"] == "If-Match")
    assert header["in"] == "header"
    assert header["required"] is True
    assert {"412", "428"} <= set(item["post"]["responses"])
    assert "ETag" in item["post"]["responses"]["204"]["headers"]
    assert "ETag" in item["get"]["responses"]["200"]["headers"]
    assert "If-Match" not in {p["name"] for p in item["get"].get("parameters", [])}


NEWEST_FIRST = Keyset("scopes-newest", ("-created_at", "id"))


def _scopes(count: int) -> list[ScopeNode]:
    start = timezone.now() - timedelta(days=1)
    with rls_transaction(SYSTEM_CONTEXT):
        # Pairs share a timestamp, so the id alone must break the tie.
        return [
            ScopeNode.register(
                ScopeType.EVENT, f"Event {n}", parent=None, created_by=None, now=start + timedelta(minutes=n // 2)
            )
            for n in range(count)
        ]


def _walk(keyset: Keyset, limit: int) -> list[uuid.UUID]:
    seen: list[uuid.UUID] = []
    cursor: str | None = None
    while True:
        with rls_transaction(SYSTEM_CONTEXT):
            page = cursor_page(ScopeNode.objects.all(), keyset, cursor=cursor, limit=limit)
        seen.extend(node.pk for node in page.items)
        if page.next_cursor is None:
            return seen
        cursor = page.next_cursor


@pytest.mark.django_db
def test_walking_every_page_returns_every_row_once_in_order() -> None:
    nodes = _scopes(7)
    by_id = sorted(nodes, key=lambda n: n.pk)
    newest_first = sorted(by_id, key=lambda n: n.created_at, reverse=True)
    oldest_first = sorted(by_id, key=lambda n: n.created_at)
    assert _walk(NEWEST_FIRST, 3) == [n.pk for n in newest_first]
    assert _walk(Keyset("scopes-oldest", ("created_at", "id")), 2) == [n.pk for n in oldest_first]


@pytest.mark.django_db
def test_a_row_added_ahead_of_the_cursor_does_not_shift_the_next_page() -> None:
    _scopes(6)
    with rls_transaction(SYSTEM_CONTEXT):
        first = cursor_page(ScopeNode.objects.all(), NEWEST_FIRST, cursor=None, limit=3)
        expected_next = cursor_page(ScopeNode.objects.all(), NEWEST_FIRST, cursor=first.next_cursor, limit=3).items
        ScopeNode.register(ScopeType.EVENT, "Newest", parent=None, created_by=None, now=timezone.now())
        after = cursor_page(ScopeNode.objects.all(), NEWEST_FIRST, cursor=first.next_cursor, limit=3).items
    assert after == expected_next


@pytest.mark.django_db
def test_the_last_page_has_no_next_cursor() -> None:
    _scopes(3)
    with rls_transaction(SYSTEM_CONTEXT):
        page = cursor_page(ScopeNode.objects.all(), NEWEST_FIRST, cursor=None, limit=3)
    assert len(page.items) == 3
    assert page.next_cursor is None


@pytest.mark.django_db
def test_a_tampered_or_foreign_cursor_is_refused() -> None:
    _scopes(4)
    with rls_transaction(SYSTEM_CONTEXT):
        cursor = cursor_page(ScopeNode.objects.all(), NEWEST_FIRST, cursor=None, limit=2).next_cursor
        assert cursor is not None
        other_list = Keyset("grants-newest", NEWEST_FIRST.ordering)
        for keyset, value in (
            (NEWEST_FIRST, cursor[:-2] + ("A" if cursor[-2] != "A" else "B") + cursor[-1]),
            (NEWEST_FIRST, "not-a-cursor"),
            (NEWEST_FIRST, "x" * 1100),
            (other_list, cursor),
        ):
            with pytest.raises(ValidationError, match="cursor is not valid"):
                cursor_page(ScopeNode.objects.all(), keyset, cursor=value, limit=2)


@pytest.mark.django_db
@pytest.mark.parametrize("limit", [0, MAX_PAGE_SIZE + 1])
def test_the_page_size_is_bounded(limit: int) -> None:
    with pytest.raises(ValidationError, match="limit"), rls_transaction(SYSTEM_CONTEXT):
        cursor_page(ScopeNode.objects.all(), NEWEST_FIRST, cursor=None, limit=limit)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("ordering", "problem"),
    [
        (("parent_id", "id"), "non-null"),
        (("-created_at",), "unique"),
        (("created_at", "kind"), "unique"),
        ((), "no ordering"),
    ],
)
def test_a_keyset_that_cannot_give_a_total_order_is_refused(ordering: tuple[str, ...], problem: str) -> None:
    with pytest.raises(ValueError, match=problem), rls_transaction(SYSTEM_CONTEXT):
        cursor_page(ScopeNode.objects.all(), Keyset("bad", ordering), cursor=None, limit=5)


def test_the_cursor_query_is_bounded() -> None:
    assert CursorQuery.model_validate({}).cursor is None
    for bad in ({"limit": 0}, {"limit": MAX_PAGE_SIZE + 1}, {"cursor": ""}, {"cursor": "x" * 1025}, {"page": 2}):
        with pytest.raises(Exception, match="validation error"):
            CursorQuery.model_validate(bad)


@pytest.fixture
def restore_guard() -> Any:
    previous = sensitive_reads.register_sensitive_read_guard(None)
    yield
    sensitive_reads.register_sensitive_read_guard(previous)


def test_by_default_a_sensitive_read_does_nothing(restore_guard: None) -> None:
    sensitive_reads.guard_sensitive_read(actor_id=uuid.uuid4(), resource_type="beneficiary", record_ids=[uuid.uuid4()])


def test_an_installed_guard_receives_distinct_ids_only(restore_guard: None) -> None:
    received: list[sensitive_reads.SensitiveRead] = []
    sensitive_reads.register_sensitive_read_guard(received.append)
    actor, record = uuid.uuid4(), uuid.uuid4()
    moment = timezone.now()
    sensitive_reads.guard_sensitive_read(
        actor_id=actor, resource_type="beneficiary", record_ids=[record, "b-2", record], now=moment
    )
    assert received == [sensitive_reads.SensitiveRead(actor, "beneficiary", (str(record), "b-2"), moment, 2)]


def test_a_file_of_many_records_counts_as_all_of_them(restore_guard: None) -> None:
    received: list[sensitive_reads.SensitiveRead] = []
    sensitive_reads.register_sensitive_read_guard(received.append)
    actor = uuid.uuid4()
    sensitive_reads.guard_sensitive_read(actor_id=actor, resource_type="export", record_ids=["e-1"], records=250)
    assert [read.records for read in received] == [250]
    with pytest.raises(ValueError, match="at least one record"):
        sensitive_reads.guard_sensitive_read(actor_id=actor, resource_type="export", record_ids=["a", "b"], records=1)


def test_a_guard_can_refuse_the_read(restore_guard: None) -> None:
    def refuse(read: sensitive_reads.SensitiveRead) -> None:
        raise PreconditionFailedError("Budget spent.")

    previous = sensitive_reads.register_sensitive_read_guard(refuse)
    assert previous is not refuse
    with pytest.raises(PreconditionFailedError, match="Budget spent"):
        sensitive_reads.guard_sensitive_read(actor_id=uuid.uuid4(), resource_type="beneficiary", record_ids=[])


def test_a_sensitive_read_must_be_named_and_bounded(restore_guard: None) -> None:
    with pytest.raises(ValueError, match="resource type"):
        sensitive_reads.guard_sensitive_read(actor_id=uuid.uuid4(), resource_type="", record_ids=[])
    too_many = [str(n) for n in range(sensitive_reads.MAX_IDS_PER_READ + 1)]
    with pytest.raises(ValueError, match="at most"):
        sensitive_reads.guard_sensitive_read(actor_id=uuid.uuid4(), resource_type="beneficiary", record_ids=too_many)


def test_the_openapi_document_describes_binary_bodies_and_file_responses() -> None:
    @endpoint(
        EndpointSpec(
            "uploadFile",
            "Upload a file.",
            "files",
            None,
            request_media="application/octet-stream",
            response_media=("application/pdf",),
            errors=(411, 413, 415),
        )
    )
    def upload(request: HttpRequest) -> HttpResponseBase:
        return HttpResponse()

    operation = build_openapi_spec((Route("files", "/api/v1/files", "files", {"PUT": upload}),))["paths"][
        "/api/v1/files"
    ]["put"]
    binary = {"type": "string", "format": "binary"}
    assert operation["requestBody"]["content"] == {"application/octet-stream": {"schema": binary}}
    assert operation["responses"]["200"]["content"] == {"application/pdf": {"schema": binary}}
    assert {"400", "411", "413", "415"} <= set(operation["responses"])


@pytest.mark.django_db
def test_a_keyset_on_a_relation_must_name_its_column() -> None:
    with pytest.raises(ValueError, match="use the column requester_id"), rls_transaction(SYSTEM_CONTEXT):
        cursor_page(AccessRequest.objects.all(), Keyset("by-requester", ("requester", "id")), cursor=None, limit=5)


@pytest.mark.django_db
def test_a_cursor_for_a_long_non_ascii_sort_value_still_works() -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        for n in range(3):
            ScopeNode.register(ScopeType.EVENT, "Ŋ" * 120 + str(n), parent=None, created_by=None, now=timezone.now())
        by_name = Keyset("scopes-by-name", ("name", "id"))
        first = cursor_page(ScopeNode.objects.all(), by_name, cursor=None, limit=1)
        assert first.next_cursor is not None
        second = cursor_page(ScopeNode.objects.all(), by_name, cursor=first.next_cursor, limit=1)
    assert second.items[0].name.endswith("1")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "first",
    [
        with_etag(JsonResponse({"id": 1}, status=201), 4),
        with_etag(HttpResponse(status=204), 5),
        HttpResponse(status=204),
    ],
)
def test_a_replay_answers_like_the_first_response_until_it_is_erased(first: HttpResponse) -> None:
    user = AppUser.objects.create_user("editor@example.invalid")
    runs: list[HttpRequest] = []

    @idempotent_endpoint
    def view(request: HttpRequest) -> HttpResponse:
        runs.append(request)
        return first

    def send() -> HttpResponseBase:
        request = RequestFactory().post("/x", b"{}", content_type="application/json", headers={"Idempotency-Key": "k"})
        request.user = user
        setattr(request, middleware.ACTOR_CONTEXT_ATTR, actor_context_for_user(user))
        return view(request)

    original, replay = send(), send()
    assert isinstance(original, HttpResponse)
    assert isinstance(replay, HttpResponse)
    assert (len(runs), replay.headers["Idempotent-Replayed"]) == (1, "true")
    assert (replay.status_code, replay.content) == (original.status_code, original.content)
    assert replay.headers.get("ETag") == original.headers.get("ETag")

    IdempotencyRecord.objects.update(response_body={"erased": True})
    if original.status_code == 204:
        assert send().status_code == 204
    else:
        with pytest.raises(ConflictError, match="erased"):
            send()
    assert len(runs) == 1


@pytest.mark.parametrize("value", [None, True, "y", 1.5, [1735000000.25, 2], {"a": [1]}])
def test_a_cached_value_reads_back_the_same(value: object) -> None:
    assert decode_value(encode_value(value)) == value


@pytest.mark.parametrize("value", [(1, 2), {1: "a"}, b"x", object(), float("nan"), float("inf"), {1, 2}])
def test_a_value_json_would_change_is_not_cached(value: object) -> None:
    with pytest.raises(TypeError):
        encode_value(value)


@pytest.mark.parametrize("stored", ["", "{", "gASVBQAAAAAAAABLAS4=", "Infinity", "[" * 100_000])
def test_a_damaged_cache_entry_is_an_error_not_a_missing_key(stored: str) -> None:
    with pytest.raises(UnreadableCacheValueError) as caught:
        decode_value(stored)
    assert not stored or stored not in str(caught.value)
