"""A repeated write about donors answers the same, does nothing twice and leaves only an id behind."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.donors.domain.values import ProgrammeKind
from apps.donors.models import DonorPartner
from apps.identity.api.decorators import IDEMPOTENT, RECALLS
from apps.identity.domain.roles import Role
from apps.platform.models import IdempotencyRecord
from apps.platform.services.personal_data import registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from config.routes import api_routes
from tests.donors.support import custodian_pair, new_sponsorship, students, supported
from tests.people import send, signed_in, staff
from tests.test_retried_writes import Twice, stored

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz, pytest.mark.usefixtures("application_role")]
REMARK = "Prefers letters to calls"


def test_every_write_about_donors_answers_a_retry_the_same_and_stores_only_an_id() -> None:
    event, _ = supported(students(9))
    today = timezone.localdate()
    keeper, second = (Twice(signed_in(staff(Role.LEADERSHIP_COORDINATOR))) for _ in range(2))
    proposer, approver = (Twice(signed_in(person)) for person in custodian_pair())

    donor = keeper("donors", {"display_name": "Example Trust", "partner_kind": "foundation", "notes": REMARK})
    one = f"donors/{donor['id']}"
    keeper(one, {"country_code": "KE"}, version=1, method="patch")
    policy = proposer(
        "donors/named-sponsorship-policies",
        {
            "code": "NS-AGAIN",
            "label": "Adults only",
            "dpia_reference_code": "IMPACT-7",
            "legal_basis_summary": "Explicit consent.",
            "allowed_fields": ["first_name"],
        },
    )
    approver(f"donors/named-sponsorship-policies/{policy['id']}/approve", {})
    keeper(f"{one}/named-sponsorship", {"policy_id": policy["id"]}, version=2)

    link = keeper(
        f"{one}/funded-programmes",
        {
            "programme_kind": ProgrammeKind.PROGRAMME_EVENT.value,
            "programme_id": str(event.pk),
            "programme_public_title": "College support",
            "currency": "USD",
            "committed_minor": 500_000,
            "active_from": today.isoformat(),
        },
    )
    programme = f"{one}/funded-programmes/{link['id']}"
    milestone = keeper(f"{programme}/milestones", {"title": "Fees paid", "summary": REMARK})
    keeper(f"{one}/milestones/{milestone['id']}/reach", {"reached_on": today.isoformat()})
    for author, decision in ((second, "publish"), (keeper, "discard")):
        snapshot = keeper(f"{one}/impact-snapshots", {"funded_programme_id": link["id"]})
        author(f"{one}/impact-snapshots/{snapshot['id']}/{decision}", {})
    keeper(f"{programme}/end", {"active_until": (today + timedelta(days=1)).isoformat()})
    approver(f"donors/named-sponsorship-policies/{policy['id']}/end", {})
    keeper(f"{one}/archive", {"reason": REMARK}, version=3)

    world = new_sponsorship()
    own, writer, checker = (Twice(signed_in(who)) for who in (world.user, world.writer, world.checker))
    own(
        "portal/sponsorship-consents",
        {
            "donor_id": str(world.donor.pk),
            "policy_id": str(world.policy.pk),
            "fields": ["narrative"],
            "cross_border_acknowledged": True,
            "expires_at": (timezone.now() + timedelta(days=30)).isoformat(),
            "note": REMARK,
        },
    )
    cards = f"donors/{world.donor.pk}/sponsorship-cards"
    card = writer(cards, {"beneficiary_id": str(world.person.pk), "approved_narrative": "Studies nursing."})
    checker(f"{cards}/{card['id']}/approve", {})
    writer(f"{cards}/{card['id']}/withdraw", {})
    own("portal/sponsorship-consents/revoke", {"donor_id": str(world.donor.pk)})

    world.agree(note=REMARK)
    writer(f"donors/{world.donor.pk}/consenting-adults/{world.person.pk}/end", {})

    writes = {
        f"{route.name}:{method}": getattr(view, RECALLS, False)
        for route in api_routes()
        for method, view in route.methods.items()
        if view.__module__.startswith("apps.donors.") and getattr(view, IDEMPOTENT, False)
    }
    assert all(writes.values()), writes
    people = (keeper, second, proposer, approver, own, writer, checker)
    assert set().union(*(person.used for person in people)) == set(writes)
    bodies = stored()
    assert all(set(body) <= {"id"} for body in bodies), bodies
    assert REMARK not in json.dumps(bodies)
    with rls_transaction(SYSTEM_CONTEXT):
        assert DonorPartner.objects.filter(display_name="Example Trust").count() == 1


def test_erasing_an_adult_clears_the_requests_with_which_they_agreed_and_ended_it() -> None:
    world = new_sponsorship()
    client, path = signed_in(world.user), "/api/v1/portal/sponsorship-consents"
    agreement = {
        "donor_id": str(world.donor.pk),
        "policy_id": str(world.policy.pk),
        "fields": ["narrative"],
        "cross_border_acknowledged": True,
        "expires_at": (timezone.now() + timedelta(days=30)).isoformat(),
        "note": REMARK,
    }
    agreed = send(client, path, agreement)
    ended = send(client, f"{path}/revoke", {"donor_id": str(world.donor.pk), "note": REMARK})
    assert (agreed.status_code, ended.status_code) == (201, 200), (agreed.content, ended.content)
    with rls_transaction(SYSTEM_CONTEXT):
        kept = IdempotencyRecord.objects.filter(path__startswith=path)
        assert {row.response_body["id"] for row in kept} == {agreed.json()["id"], ended.json()["id"]}
        subject = registry.load_subject("beneficiary", world.person.pk)
        assert subject is not None
        registry.erase(subject)
        assert [(row.response_body, row.request_hash) for row in kept.all()] == [({"erased": True}, "")] * 2
