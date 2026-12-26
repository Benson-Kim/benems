"""A request repeated with its key takes effect once, whatever access the person has when they repeat it."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from functools import partial
from importlib import import_module
from typing import Any

import pytest
from django.apps import apps
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.utils import timezone

from apps.detection.models import TrapRecord
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.models import IdempotencyRecord
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.concurrency import together
from tests.conftest import change_account, choose, grant, post, sign_in

pytestmark = [pytest.mark.urls("tests.counted_urls"), pytest.mark.security_authz]

MakeUser = Callable[..., AppUser]
PATH = "/api/v1/counted"
REFUSED = (409, "idempotency_conflict")


def _two_ways_in(user: AppUser) -> tuple[Client, Client]:
    first = grant(user, Role.LEADERSHIP_COORDINATOR)
    second = grant(user, Role.SYSTEM_ADMIN, has_safeguarding_grant=True)
    return choose(sign_in(user), first), choose(sign_in(user), second)


def _runs() -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        return TrapRecord.objects.filter(placement="Counted").count()


def _refusal(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def _kept(user: AppUser, **values: Any) -> IdempotencyRecord:
    now = timezone.now()
    fields = {"key": "key-1", "method": "POST", "path": PATH, "request_hash": "0" * 64, "status_code": 201}
    with rls_transaction(SYSTEM_CONTEXT):
        return IdempotencyRecord.objects.create(
            actor_id=user.pk, **{**fields, "expires_at": now + timedelta(hours=1), **values}
        )


@pytest.mark.django_db
def test_a_repeat_under_another_grant_is_refused_and_does_nothing(make_user: MakeUser) -> None:
    one, other = _two_ways_in(make_user())
    key = uuid.uuid4().hex
    first = post(one, PATH, key=key)
    assert first.status_code == 201
    refused = post(other, PATH, key=key)
    assert _refusal(refused) == REFUSED
    assert first.json()["id"] not in refused.content.decode()
    assert "check whether it went through" in refused.json()["error"]["message"]
    # The person learns no more than from reusing a key with other details.
    assert refused.json()["error"] == post(one, PATH, {"other": "details"}, key=key).json()["error"]
    again = post(one, PATH, key=key)
    assert (again.json(), again.headers["Idempotent-Replayed"]) == (first.json(), "true")
    assert _runs() == 1


@pytest.mark.django_db
def test_a_repeat_after_the_persons_access_changed_is_refused(make_user: MakeUser) -> None:
    user, key = make_user(), uuid.uuid4().hex
    chosen = grant(user, Role.LEADERSHIP_COORDINATOR)
    assert post(choose(sign_in(user), chosen), PATH, key=key).status_code == 201
    change_account(user, authorization_revision=user.authorization_revision + 1)
    assert _refusal(post(choose(sign_in(user), chosen), PATH, key=key)) == REFUSED
    assert _runs() == 1


@pytest.mark.django_db
def test_two_people_may_use_the_same_key(make_user: MakeUser) -> None:
    clients = [sign_in(make_user(Role.RECORDS_STEWARD)) for _ in range(2)]
    assert [post(client, PATH, key="same").status_code for client in clients] == [201, 201]
    assert _runs() == 2


@pytest.mark.django_db
def test_an_expired_reply_under_another_grant_gives_up_its_key(make_user: MakeUser) -> None:
    user = make_user()
    _, client = _two_ways_in(user)
    old = _kept(user, active_grant_id=uuid.uuid4(), expires_at=timezone.now() - timedelta(minutes=1))
    assert post(client, PATH, key="key-1").status_code == 201
    with rls_transaction(SYSTEM_CONTEXT):
        assert IdempotencyRecord.objects.get(pk=old.pk).key.startswith("expired:")


@pytest.mark.django_db
def test_the_database_keeps_one_use_of_a_key_whatever_the_access(make_user: MakeUser) -> None:
    user = make_user()
    _kept(user, active_grant_id=uuid.uuid4())
    with pytest.raises(IntegrityError), transaction.atomic():
        _kept(user, active_grant_id=uuid.uuid4(), authorization_revision=9)


@pytest.mark.django_db(transaction=True)
@pytest.mark.security_race
@pytest.mark.production_database
def test_repeats_at_the_same_moment_under_two_grants_take_effect_once(make_user: MakeUser) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    one, other = _two_ways_in(make_user())
    for count in range(1, 6):
        key = uuid.uuid4().hex
        answers: list[Any] = together(*(partial(post, client, PATH, key=key) for client in (one, other)))
        assert not [answer for answer in answers if isinstance(answer, Exception)], answers
        assert sorted(answer.status_code for answer in answers) == [201, 409]
        assert _refusal(next(answer for answer in answers if answer.status_code == 409)) == REFUSED
        assert _runs() == count


@pytest.mark.django_db(transaction=True)
def test_keys_used_under_several_grants_stay_with_the_latest_use(make_user: MakeUser) -> None:
    user, other, now = make_user(), make_user(), timezone.now()
    step = import_module("apps.platform.migrations.0012_one_use_of_a_key_whatever_the_access")
    rule = next(
        constraint
        for constraint in IdempotencyRecord._meta.constraints
        if constraint.name == "platform_idempotency_unique_key"
    )
    with connection.schema_editor() as editor:
        editor.remove_constraint(IdempotencyRecord, rule)
    older, latest = (_kept(user, active_grant_id=uuid.uuid4(), created_at=now - timedelta(minutes=m)) for m in (5, 1))
    alone, elsewhere = _kept(other), _kept(user, path="/api/v1/elsewhere")
    with connection.schema_editor() as editor:
        step.forward(apps, editor)
        editor.add_constraint(IdempotencyRecord, rule)
    with rls_transaction(SYSTEM_CONTEXT):
        # An engine without a type for ids writes them without dashes.
        keys = {pk: key.replace("-", "") for pk, key in IdempotencyRecord.objects.values_list("pk", "key")}
    assert keys == {older.pk: f"expired:{older.pk.hex}", latest.pk: "key1", alone.pk: "key1", elsewhere.pk: "key1"}
