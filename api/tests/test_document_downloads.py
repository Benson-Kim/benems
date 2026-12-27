"""Opening files: one token, one person, one session, one minute, one use."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.contrib.sessions.backends.db import SessionStore
from django.test import Client, RequestFactory
from django.utils import timezone

from apps.documents.api import views
from apps.documents.domain.errors import DownloadRefusedError
from apps.documents.models import Document, DownloadToken
from apps.documents.services import downloads
from apps.filestore import responses
from apps.filestore.responses import attachment
from apps.filestore.storage import Area, new_key, object_storage
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.sessions import session_key_hash
from apps.platform.domain.errors import AuthRequiredError, PreconditionFailedError
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import SensitiveRead, register_sensitive_read_guard
from tests.conftest import grant, sign_in
from tests.file_samples import plain_pdf

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]


def available(owner: AppUser, name: str = "Wanjikũ report") -> Document:
    stored = object_storage().put(new_key(Area.CLEAN), [plain_pdf()], "application/pdf")
    with rls_transaction(SYSTEM_CONTEXT):
        return Document.objects.create(
            status="available",
            purpose="report_card",
            scope_type="ORGANIZATION",
            file_name=name,
            kind="pdf",
            output_key=stored.key,
            clean_size=stored.size,
            available_at=timezone.now(),
            created_by=owner,
        )


def _token(client: Client, document: Document) -> str:
    response = client.post(f"/api/v1/documents/{document.pk}/download-tokens", {}, content_type="application/json")
    assert response.status_code == 201
    return str(response.json()["token"])


def _open(client: Client, document_id: object, token: str) -> Any:
    return client.post(f"/api/v1/documents/{document_id}/download", {"token": token}, content_type="application/json")


def _refusal(response: Any) -> dict[str, Any]:
    assert response.status_code == 403
    error: dict[str, Any] = response.json()["error"]
    assert error["code"] == "download_refused"
    return error


def test_a_download_is_an_attachment_no_browser_will_run_or_keep(make_user: MakeUser) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    client, document = sign_in(user), available(user)
    response = _open(client, document.pk, _token(client, document))
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == plain_pdf()
    assert response["Content-Type"] == "application/pdf"
    assert response["Content-Length"] == str(len(plain_pdf()))
    assert response["Content-Disposition"] == "attachment; filename*=utf-8''Wanjik%C5%A9%20report.pdf"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Content-Security-Policy"] == "sandbox; default-src 'none'"
    assert set(response["Cache-Control"].split(", ")) == {"private", "no-store"}
    with rls_transaction(SYSTEM_CONTEXT):
        event = AuditEvent.objects.get(action="document.download")
    assert (event.outcome, event.metadata) == ("success", {"purpose": "report_card"})


def test_every_unusable_token_gets_the_same_answer(make_user: MakeUser) -> None:
    owner, colleague = make_user(Role.RECORDS_STEWARD), make_user(Role.RECORDS_STEWARD)
    client, elsewhere, other = sign_in(owner), sign_in(owner), sign_in(colleague)
    document, second = available(owner), available(owner)
    used = _token(client, document)
    assert _open(client, document.pk, used).status_code == 200
    expired = _token(client, document)
    with rls_transaction(SYSTEM_CONTEXT):
        past = timezone.now() - timedelta(minutes=5)
        DownloadToken.objects.filter(consumed_at__isnull=True).update(
            created_at=past, expires_at=past + timedelta(seconds=60)
        )
    refusals = [
        _refusal(_open(client, document.pk, used)),
        _refusal(_open(client, document.pk, expired)),
        _refusal(_open(other, document.pk, _token(client, document))),
        _refusal(_open(elsewhere, document.pk, _token(client, document))),
        _refusal(_open(client, second.pk, _token(client, document))),
        _refusal(_open(client, uuid.uuid4(), _token(client, document))),
        _refusal(_open(client, document.pk, "x" * 43)),
    ]
    assert all(refusal == refusals[0] for refusal in refusals)
    with rls_transaction(SYSTEM_CONTEXT):
        denied = AuditEvent.objects.filter(action="document.download", outcome="denied").count()
    assert denied == len(refusals)


def test_a_token_lives_for_sixty_seconds(make_user: MakeUser) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    document, now = available(user), timezone.now()
    session = session_key_hash("session")
    for age, works in ((59.9, True), (60, False)):
        issued = downloads.issue_token(user, session, document.pk, now=now)
        later = now + timedelta(seconds=age)
        if works:
            assert downloads.redeem_token(user, session, document.pk, issued.token, now=later).pk == document.pk
        else:
            with pytest.raises(DownloadRefusedError):
                downloads.redeem_token(user, session, document.pk, issued.token, now=later)


def test_only_a_hash_of_the_token_is_stored(make_user: MakeUser) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    client, document = sign_in(user), available(user)
    token = _token(client, document)
    with rls_transaction(SYSTEM_CONTEXT):
        row = DownloadToken.objects.values().get()
        events = list(AuditEvent.objects.values_list("metadata", flat=True))
    assert token not in repr(row)
    assert token not in repr(events)


def test_access_is_checked_again_when_the_token_is_used(make_user: MakeUser) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    client, document = sign_in(user), available(user)
    token = _token(client, document)
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=user).update(revoked_at=timezone.now())
    grant(user, Role.CONTENT_EDITOR)
    _refusal(_open(client, document.pk, token))


@pytest.mark.parametrize("status", ["queued", "processing", "rejected", "failed"])
def test_only_a_checked_file_gets_a_token(make_user: MakeUser, status: str) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    client, document = sign_in(user), available(user)
    with rls_transaction(SYSTEM_CONTEXT):
        Document.objects.filter(pk=document.pk).update(
            status=status, refusal="malware_found" if status == "rejected" else ""
        )
    response = client.post(f"/api/v1/documents/{document.pk}/download-tokens", {}, content_type="application/json")
    assert response.status_code == 409


def test_a_missing_stored_file_is_an_error_and_not_an_empty_download(make_user: MakeUser) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    client, document = sign_in(user), available(user)
    token = _token(client, document)
    object_storage().delete(document.output_key)
    assert _open(client, document.pk, token).status_code == 503


def test_opening_a_file_is_reported_to_the_sensitive_read_guard(make_user: MakeUser) -> None:
    seen: list[SensitiveRead] = []
    previous = register_sensitive_read_guard(seen.append)
    try:
        user = make_user(Role.RECORDS_STEWARD)
        client, document = sign_in(user), available(user)
        _open(client, document.pk, _token(client, document))
    finally:
        register_sensitive_read_guard(previous)
    assert [(read.resource_type, read.record_ids) for read in seen] == [("document", (str(document.pk),))]


def test_guessing_tokens_is_limited_without_closing_real_downloads(
    make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(downloads, "REFUSALS_PER_HOUR", 3)
    owner = make_user(Role.RECORDS_STEWARD)
    client, document = sign_in(owner), available(owner)
    assert [_open(client, document.pk, "x" * 43).status_code for _ in range(4)] == [403, 403, 403, 429]
    assert _open(client, document.pk, _token(client, document)).status_code == 200


def test_a_refused_read_leaves_no_trace_and_the_token_works_after_the_check(make_user: MakeUser) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    client, document = sign_in(user), available(user)
    token = _token(client, document)

    def refuse(read: SensitiveRead) -> None:
        raise PreconditionFailedError("Confirm it is you.")

    previous = register_sensitive_read_guard(refuse)
    try:
        assert _open(client, document.pk, token).status_code == PreconditionFailedError.status_code
    finally:
        register_sensitive_read_guard(previous)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not AuditEvent.objects.filter(action="document.download").exists()
    assert _open(client, document.pk, token).status_code == 200


def test_a_file_withdrawn_after_its_token_was_given_is_not_opened(make_user: MakeUser) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    client, document = sign_in(user), available(user)
    token = _token(client, document)
    with rls_transaction(SYSTEM_CONTEXT):
        Document.objects.filter(pk=document.pk).update(status="failed")
    _refusal(_open(client, document.pk, token))
    with rls_transaction(SYSTEM_CONTEXT):
        Document.objects.filter(pk=document.pk).update(status="available")
    _refusal(_open(client, document.pk, token))


def test_a_request_without_a_session_gets_no_token(make_user: MakeUser, rf: RequestFactory) -> None:
    request = rf.post("/")
    request.session = SessionStore()
    with pytest.raises(AuthRequiredError):
        views._session_hash(request)


def test_an_unchecked_file_is_never_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    key = new_key(Area.QUARANTINE)
    with pytest.raises(ValueError, match="unchecked"):
        attachment(object_storage(), key, file_name="x.pdf", content_type="application/pdf", size=1)
    monkeypatch.setattr(responses, "area_of", lambda key: "an area nobody has decided about")
    with pytest.raises(ValueError, match="unchecked"):
        attachment(object_storage(), key, file_name="x.pdf", content_type="application/pdf", size=1)
