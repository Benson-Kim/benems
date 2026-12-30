"""Two runs at once never mail the same notice."""

from __future__ import annotations

import pytest
from django.core import mail
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.platform.models import OutboxMessage
from apps.platform.services.notices import send_due_notices
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.concurrency import together
from tests.conftest import MakeUser
from tests.test_notices import _invite

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]


def test_two_runs_at_once_share_the_queue(make_user: MakeUser) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    wanted = {f"person{number}@example.invalid" for number in range(8)}
    for email in wanted:
        _invite(admin, email)
    now = timezone.now()
    results = together(*[lambda: send_due_notices(now=now)] * 3)
    assert all(isinstance(result, dict) for result in results), results
    assert sorted(message.to[0] for message in mail.outbox) == sorted(wanted)
    with rls_transaction(SYSTEM_CONTEXT):
        assert OutboxMessage.objects.filter(status="sent").count() == len(wanted)
