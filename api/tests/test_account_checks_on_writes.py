"""What a stored response may be sent again to, and for."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.models import AppUser
from apps.platform.models import IdempotencyRecord
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from tests.conftest import as_probe, post, sign_in

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]

CLOSED = [{"is_active": False}, {"deactivated_at": timezone.now()}, {"recovery_pending": True}]


@pytest.mark.production_database
@pytest.mark.parametrize("change", CLOSED, ids=["inactive", "deactivated", "recovering"])
def test_stored_responses_are_hidden_from_a_closed_account(
    production_database: None, probe_role: str, make_user: MakeUser, change: dict[str, Any]
) -> None:
    user = make_user()
    ctx = actor_context_for_user(user)
    assert ctx is not None
    with rls_transaction(SYSTEM_CONTEXT):
        IdempotencyRecord.objects.create(
            actor_id=user.pk,
            key=uuid.uuid4().hex,
            method="POST",
            path="/x",
            request_hash="0" * 64,
            status_code=200,
            response_body={},
            expires_at=timezone.now() + timedelta(hours=1),
        )
    with as_probe(ctx):
        assert IdempotencyRecord.objects.count() == 1
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=user.pk).update(**change)
    with as_probe(ctx):
        assert IdempotencyRecord.objects.count() == 0


def test_the_same_key_with_another_query_is_a_different_request(make_user: MakeUser) -> None:
    client = sign_in(make_user())
    body = {
        "kind": "access",
        "reason": "I coordinate the Nakuru retreat this term.",
        "path": "/events/42",
        "refusal": "x",
    }
    key = uuid.uuid4().hex
    first = post(client, "/api/v1/access-requests?a=1", body, key=key)
    assert first.status_code == 201, first.content
    second = post(client, "/api/v1/access-requests?a=2", body, key=key)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "idempotency_conflict"
