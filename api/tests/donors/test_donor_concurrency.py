"""Closing a donor and giving someone access to it cannot both succeed."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.donors.services.access import lock_donor
from apps.identity.models import RoleGrant
from apps.platform.domain.errors import ConflictError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.concurrency import blocked
from tests.donors.support import new_donor
from tests.donors.test_donor_access import _give
from tests.workspaces.support import administrator, current

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]


def test_access_waits_for_a_donor_that_is_being_closed() -> None:
    donor, admin = new_donor(), administrator()
    with rls_transaction(SYSTEM_CONTEXT):
        lock_donor(donor.pk).archive(admin, "Closed", timezone.now())
        result = blocked(lambda: _give(donor, current(admin)))
    refused = result()
    assert isinstance(refused, ConflictError)
    assert "closed" in str(refused)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not RoleGrant.objects.filter(scope_id=donor.pk).exists()
