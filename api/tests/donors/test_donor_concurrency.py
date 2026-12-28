"""Closing a donor and giving someone access to it cannot both succeed."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from django.utils import timezone

from apps.donors.domain.values import ProgrammeKind
from apps.donors.models import DonorImpactSnapshot
from apps.donors.services.access import lock_donor
from apps.donors.services.snapshots import prepare_snapshot
from apps.identity.domain.roles import Role
from apps.identity.models import RoleGrant
from apps.identity.services.invitations import accept_invitation
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.publications.services.snapshots import lock_publications
from tests.concurrency import blocked
from tests.conftest import GOOD_PASSWORD
from tests.donors.support import funds, new_donor, students, supported
from tests.donors.test_donor_access import _close, _give, _offer
from tests.people import staff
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


def test_an_invitation_waits_for_a_donor_that_is_being_closed() -> None:
    donor, admin = new_donor(), administrator()
    offer = _offer(donor, admin)
    with rls_transaction(SYSTEM_CONTEXT):
        lock_donor(donor.pk).archive(admin, "Closed", timezone.now())
        result = blocked(lambda: accept_invitation(offer.token, GOOD_PASSWORD))
    assert isinstance(result(), ValidationError)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not RoleGrant.objects.filter(scope_id=donor.pk).exists()


def test_a_donor_does_not_close_while_an_invitation_is_being_accepted() -> None:
    donor = new_donor()
    offer = _offer(donor, administrator())
    with rls_transaction(SYSTEM_CONTEXT):
        accept_invitation(offer.token, GOOD_PASSWORD)
        result = blocked(lambda: _close(donor))
    assert isinstance(result(), ConflictError)
    with rls_transaction(SYSTEM_CONTEXT):
        assert RoleGrant.objects.filter(scope_id=donor.pk).exists()


def test_figures_for_two_donors_prepared_at_once_are_compared() -> None:
    people, writer = students(11), staff(Role.RECORDS_STEWARD)

    def ready(count: int) -> Callable[[], DonorImpactSnapshot]:
        donor, (event, _) = new_donor(), supported(people[:count])
        link = funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk)
        return lambda: prepare_snapshot(writer, donor.pk, link.pk, now=timezone.now())

    first, second = ready(10), ready(11)
    with rls_transaction(SYSTEM_CONTEXT):
        lock_publications()
        result = blocked(second)
        assert first().figures["total"] == 10
    assert isinstance(result(), ConflictError)
