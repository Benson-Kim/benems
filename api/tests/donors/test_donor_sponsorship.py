"""An adult decides what one donor reads about them, and can take it back at any moment."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.beneficiaries.domain.sponsorship import LONGEST_CONSENT, ShareField, SponsorshipConsentAction
from apps.beneficiaries.models import Beneficiary, BeneficiarySponsorshipConsent
from apps.beneficiaries.services import merges
from apps.documents.domain.errors import DownloadRefusedError
from apps.documents.models import Document, DownloadToken
from apps.documents.services import downloads
from apps.donors.models import ApprovedSponsorshipCard, DonorPartner, NamedSponsorshipPolicy
from apps.donors.services import partners, policies, portal, sponsorship
from apps.filestore.models import DiscardedObject
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.sessions import session_key_hash
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import as_probe, context_of, grant
from tests.donors.support import (
    WORDS,
    Sponsorship,
    approved_policy,
    custodian_pair,
    donor_person,
    new_donor,
    new_sponsorship,
    policy_details,
)
from tests.people import new_account, new_beneficiary, new_graduate, new_school, staff

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz, pytest.mark.usefixtures("application_role")]


def _seen_by_donor(world: Sponsorship) -> list[uuid.UUID]:
    with rls_transaction(context_of(world.contact)):
        return list(ApprovedSponsorshipCard.objects.values_list("pk", flat=True))


def _refused(world: Sponsorship, words: str, **card: Any) -> None:
    """Straight to the table, past every service, as the server's own code could write it."""
    values = {
        "donor_partner": world.donor,
        "beneficiary": world.person,
        "display_first_name": "Zawadi",
        "prepared_by": world.writer,
        **card,
    }
    with pytest.raises(DatabaseError, match=words), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
        ApprovedSponsorshipCard.objects.create(**values)


def test_a_donor_reads_a_card_only_after_consent_and_a_second_person() -> None:
    world = new_sponsorship()
    with pytest.raises(ConflictError, match="not in force"):
        world.card()
    consent = world.agree()
    assert consent.sealed_note == "Please do not mention my village."
    card = world.card()
    assert _seen_by_donor(world) == []
    with pytest.raises(PermissionDeniedError):
        sponsorship.approve_card(world.writer, world.donor.pk, card.pk, now=timezone.now())
    world.approve(card)
    [shown] = portal.overview(world.contact, now=timezone.now()).cards
    assert (shown.pk, shown.display_first_name) == (card.pk, "Zawadi")


def test_a_note_is_stored_sealed() -> None:
    world = new_sponsorship()
    world.agree()
    with rls_transaction(SYSTEM_CONTEXT):
        assert "village" not in BeneficiarySponsorshipConsent.objects.get().sealed_note


@pytest.mark.parametrize(
    "birth",
    [
        {"years": 17, "verified": True},
        {"years": None, "verified": False},
    ],
)
def test_nobody_under_age_or_of_unknown_age_is_ever_named(birth: dict[str, Any]) -> None:
    world = new_sponsorship()
    consent = world.agree()
    born = None if birth["years"] is None else timezone.localdate() - timedelta(days=365 * birth["years"])
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=world.person.pk).update(
            date_of_birth=born,
            birth_year=born.year if born else None,
            dob_verified_at=timezone.now() if birth["verified"] else None,
            dob_verified_by=world.writer if birth["verified"] else None,
            attained_majority_at=timezone.now() if birth["verified"] else None,
        )
    _refused(world, "only an adult is ever named", consent=consent)
    with pytest.raises(ConflictError):
        world.card()
    with pytest.raises(ConflictError, match="Only an adult"):
        world.agree()


def test_a_card_stops_showing_when_an_age_turns_out_to_be_wrong() -> None:
    world = new_sponsorship()
    card = world.published()
    assert _seen_by_donor(world) == [card.pk]
    born = timezone.localdate() - timedelta(days=365 * 16)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=world.person.pk).update(date_of_birth=born, birth_year=born.year)
    assert _seen_by_donor(world) == []


def test_the_database_refuses_a_card_without_everything_it_stands_on() -> None:
    world = new_sponsorship()
    consent = world.agree(fields=[ShareField.FIRST_NAME])
    _refused(world, "only what the person agreed to", consent=consent, approved_narrative="A story")
    _refused(
        world,
        "waits for a second person",
        consent=consent,
        approved_by=world.checker,
        published_at=timezone.now(),
    )
    world.revoke()
    _refused(world, "needs the consent in force", consent=consent)
    partners.set_named_sponsorship(
        staff(Role.LEADERSHIP_COORDINATOR),
        world.donor.pk,
        None,
        ExpectedVersion(world.donor.version),
        now=timezone.now(),
    )
    _refused(world, "no named sponsorship", consent=consent)


def test_a_policy_that_ended_hides_every_card_under_it() -> None:
    world = new_sponsorship()
    world.published()
    policies.end_policy(custodian_pair()[0], world.policy.pk, now=timezone.now())
    assert _seen_by_donor(world) == []


def test_a_consent_runs_out_by_itself() -> None:
    world = new_sponsorship()
    past = timezone.now() - timedelta(days=5)
    world.published()
    world.agree(now=past, expires_at=past + timedelta(days=60))
    with rls_transaction(SYSTEM_CONTEXT):
        assert sponsorship.live_consent(world.person.pk, world.donor.pk) is not None
    second = new_sponsorship()
    second.agree(now=past, expires_at=past + timedelta(days=1))
    with rls_transaction(SYSTEM_CONTEXT):
        assert sponsorship.live_consent(second.person.pk, second.donor.pk) is None


def test_taking_consent_back_ends_the_card_its_files_and_every_waiting_download() -> None:
    world = new_sponsorship()
    card = world.published()
    document = world.file_for(card, f"clean/{uuid.uuid4().hex}")
    session, now = session_key_hash("session"), timezone.now()
    waiting = downloads.issue_token(world.contact, session, document.pk, now=now)
    opened = downloads.issue_token(world.contact, session, document.pk, now=now)
    held = downloads.redeem_token(world.contact, session, document.pk, opened.token, now=now)
    downloads.require_still_open(world.contact, held, now=now)

    revoked = world.revoke(note="I changed my mind.")

    assert revoked.consent_action == SponsorshipConsentAction.REVOKED
    assert _seen_by_donor(world) == []
    with pytest.raises(DownloadRefusedError):
        downloads.redeem_token(world.contact, session, document.pk, waiting.token, now=now)
    with pytest.raises(DownloadRefusedError):
        downloads.require_still_open(world.contact, held, now=now)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not DownloadToken.objects.exists()
        assert not Document.objects.filter(pk=document.pk).exists()
        gone = DiscardedObject.objects.get(key=document.output_key)
        assert (gone.record_id, gone.scope_id) == (card.pk, world.donor.pk)
        assert ApprovedSponsorshipCard.objects.get(pk=card.pk).revoked_at is not None
    assert world.revoke().pk == revoked.pk
    world.agree()
    assert _seen_by_donor(world) == [], "an old card never comes back with a new consent"


def test_a_file_closes_with_the_consent_even_before_anyone_revokes() -> None:
    world = new_sponsorship()
    document = world.file_for(world.published(), f"clean/{uuid.uuid4().hex}")
    session, now = session_key_hash("session"), timezone.now()
    issued = downloads.issue_token(world.contact, session, document.pk, now=now)
    policies.end_policy(custodian_pair()[0], world.policy.pk, now=now)
    with pytest.raises(DownloadRefusedError):
        downloads.redeem_token(world.contact, session, document.pk, issued.token, now=now)


def test_an_answer_given_last_counts_last_whatever_the_clocks_say() -> None:
    world = new_sponsorship()
    consent = world.agree()
    revoked = world.revoke(now=consent.created_at - timedelta(seconds=30))
    assert revoked.created_at > consent.created_at
    with rls_transaction(SYSTEM_CONTEXT):
        assert sponsorship.live_consent(world.person.pk, world.donor.pk) is None


def test_consent_needs_every_part_of_the_question_answered() -> None:
    world = new_sponsorship()
    with pytest.raises(ValidationError, match="outside your country"):
        world.agree(cross_border_acknowledged=False)
    with pytest.raises(ValidationError, match="at least one"):
        world.agree(fields=[])
    with pytest.raises(ValidationError, match="next year"):
        world.agree(expires_at=timezone.now() + LONGEST_CONSENT + timedelta(days=1))
    with pytest.raises(ConflictError, match="has changed"):
        world.agree(policy_id=uuid.uuid4())


def test_nobody_answers_for_someone_else_or_to_a_donor_who_does_not_reach_them() -> None:
    world = new_sponsorship()
    stranger, _ = new_graduate(new_school())
    assert sponsorship.own_offers(stranger, now=timezone.now()) == []
    with pytest.raises(NotFoundError):
        sponsorship.grant_consent(
            stranger,
            world.donor.pk,
            policy_id=world.policy.pk,
            fields=[ShareField.FIRST_NAME],
            cross_border_acknowledged=True,
            expires_at=timezone.now() + timedelta(days=1),
            now=timezone.now(),
        )
    with pytest.raises(PermissionDeniedError):
        sponsorship.own_offers(world.contact, now=timezone.now())
    [offer] = sponsorship.own_offers(world.user, now=timezone.now())
    assert (offer.donor.pk, offer.answer, offer.is_live) == (world.donor.pk, None, False)


def test_another_donor_never_sees_the_card() -> None:
    world = new_sponsorship()
    world.published()
    other = donor_person(new_donor("Another Example"))
    with rls_transaction(context_of(other)):
        assert not ApprovedSponsorshipCard.objects.exists()
        assert not BeneficiarySponsorshipConsent.objects.exists()


def test_the_answers_can_never_be_changed() -> None:
    world = new_sponsorship()
    consent = world.agree()
    for change in (
        lambda: BeneficiarySponsorshipConsent.objects.filter(pk=consent.pk).update(consent_action="REVOKED"),
        lambda: BeneficiarySponsorshipConsent.objects.filter(pk=consent.pk).delete(),
    ):
        with pytest.raises(DatabaseError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
            change()


def test_a_policy_takes_two_settled_custodians() -> None:
    first, second = custodian_pair()
    policy = policies.propose_policy(first, policy_details(), now=timezone.now())
    with pytest.raises(PermissionDeniedError):
        policies.approve_policy(first, policy.pk, now=timezone.now())
    fresh = new_account("New custodian")
    grant(fresh, Role.SYSTEM_ADMIN, approved_by=first)
    with pytest.raises(PermissionDeniedError, match="seven days"):
        policies.approve_policy(fresh, policy.pk, now=timezone.now())
    keeper, donor = staff(Role.LEADERSHIP_COORDINATOR), new_donor()
    with pytest.raises(ConflictError, match="Two custodians"):
        partners.set_named_sponsorship(keeper, donor.pk, policy.pk, ExpectedVersion(donor.version), now=timezone.now())
    assert policies.approve_policy(second, policy.pk, now=timezone.now()).is_in_force


def test_the_database_keeps_minors_out_of_every_policy() -> None:
    policy = approved_policy()
    with pytest.raises(DatabaseError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
        NamedSponsorshipPolicy.objects.filter(pk=policy.pk).update(adult_only=False)
    donor = new_donor()
    with pytest.raises(DatabaseError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
        DonorPartner.objects.filter(pk=donor.pk).update(allow_named_sponsorship=True)


def test_a_duplicate_with_a_sponsorship_is_never_joined() -> None:
    world = new_sponsorship()
    world.published()
    with rls_transaction(SYSTEM_CONTEXT):
        target = new_beneficiary(world.person.school)
        source = Beneficiary.objects.get(pk=world.person.pk)

    def ask(by: AppUser) -> None:
        merges.request_merge(
            by, source.pk, target.pk, source_version=source.version, target_version=target.version, reason="Same"
        )

    with pytest.raises(ConflictError, match="named sponsorship"):
        ask(staff(Role.RECORDS_STEWARD))
    world.revoke()
    with pytest.raises(ConflictError, match="age was confirmed on the duplicate"):
        ask(staff(Role.RECORDS_STEWARD))


def test_words_that_reach_someone_are_refused() -> None:
    world = new_sponsorship()
    world.agree()
    for text in ("Write to zawadi@example.invalid", "Call 0700 000 000"):
        with pytest.raises(ValidationError, match="Leave out"):
            world.card(sponsorship.CardWords(approved_narrative=text))


def test_a_card_never_says_who_the_person_is() -> None:
    world = new_sponsorship()
    world.agree()
    first, last = world.person.full_name.split()
    for words in (
        sponsorship.CardWords(first, "", f"The {last.upper()} family is proud."),
        sponsorship.CardWords("", "", f"{last}, {first} studies nursing."),
        sponsorship.CardWords(first, f"Record {world.person.kh_code.lower()}"),
    ):
        with pytest.raises(ValidationError, match="only one of the person's names"):
            world.card(words)
    assert world.card(sponsorship.CardWords(first, "", f"{first} studies nursing.")).display_first_name == first


def test_staff_without_reach_over_the_person_cannot_write_about_them() -> None:
    world = new_sponsorship()
    world.agree()
    liaison = staff(Role.SCHOOL_LIAISON, new_school())
    with pytest.raises((NotFoundError, PermissionDeniedError)):
        sponsorship.prepare_card(liaison, world.donor.pk, world.person.pk, WORDS, now=timezone.now())
    with as_probe(context_of(liaison)):
        assert not BeneficiarySponsorshipConsent.objects.exists()
