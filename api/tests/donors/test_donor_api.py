"""The donor pages as a browser calls them: who may, what a repeated request does, and what the answer holds."""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.beneficiaries.domain.sponsorship import ShareField
from apps.documents.api import views
from apps.donors.domain.values import ProgrammeKind
from apps.donors.models import DonorImpactSnapshot, DonorPartner
from apps.donors.services import policies
from apps.filestore.responses import attachment
from apps.filestore.storage import Area, new_key, object_storage
from apps.identity.domain.roles import Role
from apps.identity.models import RoleGrant
from apps.identity.services.grants import revoke_role_grant
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import under
from tests.donors.support import (
    custodian_pair,
    donor_person,
    funds,
    new_donor,
    new_sponsorship,
    report_for,
    students,
    supported,
)
from tests.file_samples import plain_pdf
from tests.people import new_account, send, signed_in, staff
from tests.workspaces.support import administrator

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz, pytest.mark.usefixtures("application_role")]
DONORS = "/api/v1/donors"
PORTAL = "/api/v1/donor-portal/overview"
CONSENTS = "/api/v1/portal/sponsorship-consents"
POLICIES = f"{DONORS}/named-sponsorship-policies"
DETAILS = {"display_name": "Example Foundation", "partner_kind": "foundation", "contact_email": "a@example.invalid"}


def _ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.content
    return response.json()


def test_a_donor_is_recorded_once_and_changed_only_from_what_was_read() -> None:
    keeper, key = signed_in(staff(Role.LEADERSHIP_COORDINATOR)), str(uuid.uuid4())
    made = _ok(send(keeper, DONORS, DETAILS, key=key), 201)
    assert _ok(send(keeper, DONORS, DETAILS, key=key), 201)["id"] == made["id"]
    with rls_transaction(SYSTEM_CONTEXT):
        assert DonorPartner.objects.count() == 1
    path = f"{DONORS}/{made['id']}"
    changed = _ok(send(keeper, path, {"notes": "Prefers letters"}, version=1, method="patch"))
    assert (changed["version"], changed["display_name"]) == (2, "Example Foundation")
    assert send(keeper, path, {"notes": "Late"}, version=1, method="patch").status_code == 412
    assert _ok(keeper.get(DONORS))["items"][0]["partner_code"] == made["partner_code"]
    assert _ok(send(keeper, f"{path}/archive", {"reason": "Closed"}, version=2))["archived_at"]


def test_only_the_named_staff_open_donor_records() -> None:
    donor = new_donor()
    steward, reader = signed_in(staff(Role.RECORDS_STEWARD)), signed_in(staff(Role.CONTENT_EDITOR))
    assert _ok(steward.get(f"{DONORS}/{donor.pk}"))["notes"] == "Met at the gala"
    assert send(steward, DONORS, DETAILS).status_code == 403
    for path in (DONORS, f"{DONORS}/{donor.pk}", POLICIES, PORTAL):
        assert reader.get(path).status_code == 403


def test_figures_are_prepared_by_one_and_published_by_another_with_a_second_factor() -> None:
    donor = new_donor()
    event, _ = supported(students(9))
    link = funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk)
    preparer, person = signed_in(staff(Role.LEADERSHIP_COORDINATOR)), staff(Role.LEADERSHIP_COORDINATOR)
    path = f"{DONORS}/{donor.pk}/impact-snapshots"
    made = _ok(send(preparer, path, {"funded_programme_id": str(link.pk)}), 201)
    assert made["status"] == "draft"
    assert made["figures"]["total"] == {"label": "Total", "value": 9, "text": "9"}
    publish = f"{path}/{made['id']}/publish"
    assert send(preparer, publish).status_code == 403
    assert send(signed_in(person, step_up=False), publish).status_code == 403
    contact = signed_in(donor_person(donor))
    assert _ok(contact.get(PORTAL))["impact"] == []
    assert _ok(send(signed_in(person), publish))["status"] == "published"
    [seen] = _ok(contact.get(PORTAL))["impact"]
    assert seen["total"]["value"] == 9
    assert send(preparer, f"{path}/{made['id']}/discard").status_code == 409
    other = f"{DONORS}/{new_donor().pk}/impact-snapshots/{made['id']}/publish"
    assert send(signed_in(person), other).status_code == 404
    with rls_transaction(SYSTEM_CONTEXT):
        assert DonorImpactSnapshot.objects.count() == 1


def test_a_sponsorship_from_policy_to_card_to_taking_it_back() -> None:
    world = new_sponsorship()
    own, contact = signed_in(world.user), signed_in(world.contact)
    writer, checker = signed_in(world.writer), signed_in(world.checker)
    [offer] = _ok(own.get(CONSENTS))["items"]
    assert (offer["can_agree"], offer["is_live"], offer["answer"]) == (True, False, None)
    answer = {
        "donor_id": offer["donor_id"],
        "policy_id": offer["policy_id"],
        "fields": ["first_name", "narrative"],
        "cross_border_acknowledged": True,
        "expires_at": (timezone.now() + timedelta(days=30)).isoformat(),
    }
    assert send(own, CONSENTS, {**answer, "cross_border_acknowledged": False}).status_code == 400
    _ok(send(own, CONSENTS, answer), 201)
    cards = f"{DONORS}/{world.donor.pk}/sponsorship-cards"
    [adult] = _ok(writer.get(f"{DONORS}/{world.donor.pk}/consenting-adults"))["items"]
    assert adult["is_live"] is True
    words = {"beneficiary_id": adult["beneficiary_id"], "display_first_name": "Zawadi"}
    assert send(writer, cards, {**words, "programme_stage_label": "College"}).status_code == 400
    card = _ok(send(writer, cards, words), 201)
    assert _ok(contact.get(PORTAL))["sponsorship_cards"] == []
    assert _ok(send(checker, f"{cards}/{card['id']}/approve"))["status"] == "published"

    shown = _ok(contact.get(PORTAL))
    assert [item["display_first_name"] for item in shown["sponsorship_cards"]] == ["Zawadi"]
    text = json.dumps(shown)
    for hidden in (world.person.kh_code, world.person.full_name, str(world.person.pk), "Met at the gala"):
        assert hidden not in text

    _ok(send(own, f"{CONSENTS}/revoke", {"donor_id": offer["donor_id"]}))
    assert _ok(contact.get(PORTAL))["sponsorship_cards"] == []
    [offer] = _ok(own.get(CONSENTS))["items"]
    assert (offer["is_live"], offer["answer"]["consent_action"]) == (False, "REVOKED")
    assert offer["answer"]["ended_by_staff"] is False


@pytest.mark.parametrize("ending", ["the policy ends", "the donor closes"])
def test_an_answer_can_be_taken_back_after_the_offer_is_gone(ending: str) -> None:
    world = new_sponsorship()
    world.agree()
    own, now = signed_in(world.user), timezone.now()
    if ending == "the policy ends":
        policies.end_policy(custodian_pair()[0], world.policy.pk, now=now)
    else:
        with rls_transaction(SYSTEM_CONTEXT):
            DonorPartner.objects.filter(pk=world.donor.pk).update(archived_at=now, archive_reason="Closed")
    [offer] = _ok(own.get(CONSENTS))["items"]
    assert (offer["can_agree"], offer["is_live"], offer["answer"]["consent_action"]) == (False, False, "GRANTED")
    assert _ok(send(own, f"{CONSENTS}/revoke", {"donor_id": offer["donor_id"]}))["consent_action"] == "REVOKED"


def test_a_download_that_was_already_allowed_stops_when_access_ends(monkeypatch: Any) -> None:
    donor, admin = new_donor(), administrator()
    person = donor_person(donor)
    stored = object_storage().put(new_key(Area.CLEAN), [plain_pdf()], "application/pdf")
    contact, path = signed_in(person), f"/api/v1/documents/{report_for(donor, stored.key).pk}"

    def token() -> str:
        return str(_ok(send(contact, f"{path}/download-tokens", key=None), 201)["token"])

    waiting = token()
    opened = send(contact, f"{path}/download", {"token": token()}, key=None)
    assert opened.status_code == 200
    assert "no-store" in opened["Cache-Control"]
    assert b"".join(opened.streaming_content) == plain_pdf()

    ended = []

    def end_access_while_opening(*args: Any, **extra: Any) -> Any:
        with rls_transaction(SYSTEM_CONTEXT):
            held = RoleGrant.objects.get(user=person)
        with under(None):
            ended.append(revoke_role_grant(admin, held.pk, "They left"))
        return attachment(*args, **extra)

    monkeypatch.setattr(views, "attachment", end_access_while_opening)
    refused = send(contact, f"{path}/download", {"token": waiting}, key=None)
    assert refused.status_code == 403
    assert len(ended) == 1


def test_staff_see_what_was_agreed_and_end_a_consent_on_request() -> None:
    world = new_sponsorship()
    world.agree(fields=[ShareField.NARRATIVE])
    own = signed_in(world.user)
    writer, base = signed_in(world.writer), f"{DONORS}/{world.donor.pk}"
    card = {"beneficiary_id": str(world.person.pk), "approved_narrative": "Studies nursing."}
    made = _ok(send(writer, f"{base}/sponsorship-cards", card), 201)
    assert made["agreed_fields"] == ["narrative"]
    ended = _ok(send(writer, f"{base}/consenting-adults/{world.person.pk}/end"))
    assert set(ended) == {"id", "beneficiary_id", "ended_at"}
    assert _ok(writer.get(f"{base}/consenting-adults"))["items"] == []
    [offer] = _ok(own.get(CONSENTS))["items"]
    assert (offer["answer"]["consent_action"], offer["answer"]["ended_by_staff"]) == ("REVOKED", True)
    [card] = _ok(writer.get(f"{base}/sponsorship-cards"))["items"]
    assert card["status"] == "withdrawn"
    assert send(writer, f"{DONORS}/{new_donor().pk}/consenting-adults/{world.person.pk}/end").status_code == 404


def test_a_donor_reads_reports_and_never_adds_any() -> None:
    donor = new_donor()
    contact, keeper = signed_in(donor_person(donor)), signed_in(staff(Role.LEADERSHIP_COORDINATOR))
    place = {
        "purpose": "donor_report",
        "scope_type": "DONOR_PARTNER",
        "scope_id": str(donor.pk),
        "file_name": "Report.pdf",
    }
    assert send(contact, "/api/v1/documents", place).status_code == 403
    assert send(keeper, "/api/v1/documents", place).status_code == 201


def test_a_policy_needs_a_second_custodian() -> None:
    first, second = (signed_in(person) for person in custodian_pair())
    body = {
        "code": "NS-ADULTS",
        "label": "Adults only",
        "dpia_reference_code": "IMPACT-7",
        "legal_basis_summary": "Explicit consent.",
        "allowed_fields": ["first_name"],
    }
    made = _ok(send(first, POLICIES, body), 201)
    assert send(first, f"{POLICIES}/{made['id']}/approve").status_code == 403
    assert _ok(send(second, f"{POLICIES}/{made['id']}/approve"))["status"] == "in_force"
    assert send(second, f"{POLICIES}/{made['id']}/approve").status_code == 409
    assert _ok(send(first, f"{POLICIES}/{made['id']}/end"))["status"] == "ended"


def test_someone_without_access_gets_nothing() -> None:
    client = signed_in(new_account())
    for path in (DONORS, PORTAL, CONSENTS):
        assert client.get(path).status_code == 400, "no access was chosen, since there is none"
