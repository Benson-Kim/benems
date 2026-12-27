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
from apps.beneficiaries.services.records import unlink_account
from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.documents.services.access import Place
from apps.documents.services.uploads import register_document
from apps.donors.domain.values import ProgrammeKind
from apps.donors.models import (
    ApprovedSponsorshipCard,
    DonorPartner,
    NamedSponsorshipPolicy,
)
from apps.donors.services import partners, policies, portal, sponsorship
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import as_probe, context_of, grant, under
from tests.donors.support import (
    EVERYTHING,
    WORDS,
    Sponsorship,
    approved_policy,
    custodian_pair,
    donor_person,
    funds,
    new_donor,
    new_sponsorship,
    policy_details,
    report_for,
    students,
    supported,
)
from tests.people import give, new_account, new_beneficiary, new_graduate, new_school, staff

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


def test_taking_consent_back_ends_the_card_for_good() -> None:
    world = new_sponsorship()
    card = world.published()
    revoked = world.revoke(note="I changed my mind.")
    assert revoked.consent_action == SponsorshipConsentAction.REVOKED
    assert _seen_by_donor(world) == []
    with rls_transaction(SYSTEM_CONTEXT):
        assert ApprovedSponsorshipCard.objects.get(pk=card.pk).revoked_at is not None
    assert world.revoke().pk == revoked.pk
    world.agree()
    assert _seen_by_donor(world) == [], "an old card never comes back with a new consent"


def test_no_file_is_ever_added_to_a_card() -> None:
    world = new_sponsorship()
    keeper = staff(Role.LEADERSHIP_COORDINATOR)
    waiting = (world.agree(), world.card())[1]
    for card in (waiting, world.approve(waiting)):
        place = Place(Purpose.DONOR_REPORT, subject_type=sponsorship.CARD, subject_id=card.pk)
        with pytest.raises(NotFoundError):
            register_document(keeper, place, "Photo.pdf")


def test_a_donor_never_reads_the_row_of_a_file_kept_with_a_record() -> None:
    world = new_sponsorship()
    open_to_them = report_for(world.donor)
    report_for(world.donor, subject_type=sponsorship.CARD, subject_id=world.published().pk)
    with rls_transaction(context_of(world.contact)):
        assert [row.pk for row in Document.objects.all()] == [open_to_them.pk]


NAME_ONLY = [ShareField.FIRST_NAME]
STORY_ONLY = [ShareField.NARRATIVE]


@pytest.mark.parametrize(
    ("agreed", "words"),
    [
        (STORY_ONLY, {"approved_narrative": "Zawadi studies nursing."}),
        (STORY_ONLY, {"approved_narrative": "The Example family is proud."}),
        (EVERYTHING, {"display_first_name": "Example"}),
        (
            EVERYTHING,
            {"display_first_name": "Zawadi", "approved_narrative": "\u00c9xample's daughter studies nursing."},
        ),
        (EVERYTHING, {"programme_stage_label": "Second year, example"}),
        (NAME_ONLY, {"display_first_name": "ZAWADI EXAMPLE"}),
        (NAME_ONLY, {"display_first_name": "Zawadi Exam-ple"}),
    ],
)
def test_a_card_holds_no_part_of_the_name_that_was_not_agreed(agreed: Any, words: dict[str, str]) -> None:
    world = new_sponsorship()
    world.agree(fields=agreed)
    with pytest.raises(ValidationError, match="name"):
        world.card(sponsorship.CardWords(**words))


def test_a_card_holds_the_first_name_once_agreed() -> None:
    world = new_sponsorship()
    world.agree()
    said = sponsorship.CardWords("Zawadi", "", "Zawadi's marks rose, and she mentors two pupils.")
    assert world.approve(world.card(said)).published_at is not None


def test_a_card_never_holds_a_record_code_or_a_name_from_a_joined_record() -> None:
    world = new_sponsorship()
    world.agree()
    with rls_transaction(SYSTEM_CONTEXT):
        duplicate = new_beneficiary(world.person.school, "Zawadi Sample")
        Beneficiary.objects.filter(pk=duplicate.pk).update(
            merged_into=world.person.pk, archived_at=timezone.now(), archive_reason="Merged as a duplicate."
        )
    for code in (world.person.kh_code, world.person.kh_code.replace("-", " ").lower(), duplicate.kh_code):
        with pytest.raises(ValidationError, match="code"):
            world.card(sponsorship.CardWords("Zawadi", "", f"Record {code}."))
    with pytest.raises(ValidationError, match="name"):
        world.card(sponsorship.CardWords("Zawadi", "", "Of the Sample family."))


def test_a_card_is_checked_again_when_it_is_approved() -> None:
    world = new_sponsorship()
    world.agree()
    card = world.card(sponsorship.CardWords("Zawadi", "", "Lives with the Mfano family."))
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=world.person.pk).update(full_name="Zawadi Mfano")
    with pytest.raises(ValidationError, match="name"):
        world.approve(card)


@pytest.mark.parametrize(
    "change", [{"revoked_at": timezone.now()}, {"valid_until": timezone.now()}, {"valid_from": "later"}, None]
)
def test_a_card_closes_once_its_adult_can_no_longer_take_consent_back(change: dict[str, Any] | None) -> None:
    world = new_sponsorship()
    card = world.published()
    assert _seen_by_donor(world) == [card.pk]
    later = timezone.now() + timedelta(days=2)
    with rls_transaction(SYSTEM_CONTEXT):
        if change is None:
            AppUser.objects.filter(pk=world.user.pk).update(is_active=False)
        else:
            RoleGrant.objects.filter(user=world.user).update(
                **{key: later if value == "later" else value for key, value in change.items()}
            )
    assert _seen_by_donor(world) == []


def test_staff_end_a_consent_when_the_adult_asks_them_to() -> None:
    world = new_sponsorship()
    world.published()
    ended = sponsorship.end_consent_on_request(world.writer, world.donor.pk, world.person.pk, now=timezone.now())
    assert (ended.consent_action, ended.recorded_by_id) == (SponsorshipConsentAction.REVOKED, world.writer.pk)
    assert _seen_by_donor(world) == []
    [offer] = sponsorship.own_offers(world.user, now=timezone.now())
    assert offer.answer is not None
    assert (offer.answer.pk, offer.is_live) == (ended.pk, False)
    again = sponsorship.end_consent_on_request(world.checker, world.donor.pk, world.person.pk, now=timezone.now())
    assert again.pk == ended.pk


def test_staff_can_end_a_consent_that_would_come_back_with_the_access() -> None:
    world = new_sponsorship()
    card = world.published()
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=world.user.pk).update(is_active=False)
    now = timezone.now()
    [found] = sponsorship.list_consenting(world.writer, world.donor.pk, now=now)
    assert (found.consent.beneficiary_id, found.is_live) == (world.person.pk, False)
    sponsorship.end_consent_on_request(world.writer, world.donor.pk, world.person.pk, now=now)
    assert sponsorship.list_consenting(world.writer, world.donor.pk, now=now) == []
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=world.user.pk).update(is_active=True)
        assert ApprovedSponsorshipCard.objects.get(pk=card.pk).revoked_at
    assert _seen_by_donor(world) == []


def test_a_consent_under_a_policy_that_ended_is_not_listed() -> None:
    world = new_sponsorship()
    world.agree()
    policies.end_policy(custodian_pair()[0], world.policy.pk, now=timezone.now())
    assert sponsorship.list_consenting(world.writer, world.donor.pk, now=timezone.now()) == []


def test_a_consent_on_a_duplicate_never_counts_again() -> None:
    world = new_sponsorship()
    card, consent = world.published(), sponsorship.own_offers(world.user, now=timezone.now())[0].answer
    assert consent is not None
    with rls_transaction(SYSTEM_CONTEXT):
        kept = new_beneficiary(world.person.school)
        Beneficiary.objects.filter(pk=world.person.pk).update(
            merged_into=kept, user=None, archived_at=timezone.now(), archive_reason="Merged as a duplicate."
        )
        Beneficiary.objects.filter(pk=kept.pk).update(user=world.user)
        assert sponsorship.live_consent(world.person.pk, world.donor.pk) is None
        assert sponsorship.live_consent(kept.pk, world.donor.pk) is None
        assert not sponsorship.has_given_consent(world.donor.pk, timezone.now())
    assert card.pk not in _seen_by_donor(world)
    assert sponsorship.list_consenting(world.writer, world.donor.pk, now=timezone.now()) == []
    assert sponsorship.find_own_consent(world.user, consent.pk, now=timezone.now()).pk == consent.pk


def test_a_consent_that_ran_out_is_not_listed() -> None:
    world = new_sponsorship()
    consent = world.agree(expires_at=timezone.now() + timedelta(days=1))
    assert consent.expires_at is not None
    later = consent.expires_at + timedelta(seconds=1)
    assert sponsorship.list_consenting(world.writer, world.donor.pk, now=later) == []


def test_staff_of_the_school_read_the_end_they_recorded_again() -> None:
    world = new_sponsorship()
    world.agree()
    local, elsewhere = new_account("Of the school"), new_account("Of another school")
    with rls_transaction(SYSTEM_CONTEXT):
        here = give(local, Role.RECORDS_STEWARD, world.person.school)
    there = give(elsewhere, Role.RECORDS_STEWARD, new_school())
    now = timezone.now()
    with under(here):
        ended = sponsorship.end_consent_on_request(local, world.donor.pk, world.person.pk, now=now)
        assert sponsorship.find_consent(local, ended.pk, now=now).pk == ended.pk
    with under(there), pytest.raises(NotFoundError):
        sponsorship.find_consent(elsewhere, ended.pk, now=now)


def test_unlinking_the_account_closes_the_card_and_the_answers() -> None:
    world = new_sponsorship()
    world.published()
    now = timezone.now()
    [offer] = sponsorship.own_offers(world.user, now=now)
    consent = offer.answer
    assert consent is not None
    assert sponsorship.find_own_consent(world.user, consent.pk, now=now).pk == consent.pk
    with rls_transaction(SYSTEM_CONTEXT):
        version = Beneficiary.objects.get(pk=world.person.pk).version
    unlink_account(staff(Role.SYSTEM_ADMIN), world.person.pk, ExpectedVersion(version), now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        # Their access is over the school, so it stays, and opens nothing of this record.
        assert RoleGrant.objects.get(user=world.user).revoked_at is None
    assert _seen_by_donor(world) == []
    with pytest.raises(NotFoundError):
        sponsorship.find_own_consent(world.user, consent.pk, now=now)
    with rls_transaction(context_of(world.user)):
        assert not BeneficiarySponsorshipConsent.objects.exists()


def test_an_account_linked_later_reads_nothing_an_earlier_one_answered() -> None:
    world = new_sponsorship()
    world.agree(note="Only for the earlier account")
    later = new_account("Linked later")
    with rls_transaction(SYSTEM_CONTEXT):
        give(later, Role.GRADUATE, world.person.school)
        Beneficiary.objects.filter(pk=world.person.pk).update(user=later)
    now = timezone.now()
    [offer] = sponsorship.own_offers(later, now=now)
    assert (offer.answer, offer.is_live) == (None, False)
    with pytest.raises(NotFoundError):
        sponsorship.revoke_sponsorship_consent(later, world.donor.pk, now=now)


def test_nobody_agrees_for_an_adult() -> None:
    world = new_sponsorship()
    values = {
        "beneficiary": world.person,
        "donor_partner": world.donor,
        "policy": world.policy,
        "user": world.user,
        "consent_action": "GRANTED",
        "cross_border_acknowledged": True,
        "granted_scopes_json": ["first_name"],
        "expires_at": timezone.now() + timedelta(days=9),
    }
    with pytest.raises(DatabaseError, match="own_yes"), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
        BeneficiarySponsorshipConsent.objects.create(recorded_by=world.writer, **values)


def test_a_donor_keeps_its_name_while_adults_agree_to_it() -> None:
    world = new_sponsorship()
    world.agree()
    keeper = staff(Role.LEADERSHIP_COORDINATOR)

    def change(**changes: str) -> DonorPartner:
        return partners.update_donor(
            keeper, world.donor.pk, changes, ExpectedVersion(world.donor.version), now=timezone.now()
        )

    with pytest.raises(ConflictError, match="agreed"):
        change(display_name="Somebody Else")
    with rls_transaction(SYSTEM_CONTEXT):
        DonorPartner.objects.filter(pk=world.donor.pk).update(allow_named_sponsorship=False)
    with pytest.raises(ConflictError, match="agreed"):
        change(display_name="Somebody Else")
    world.revoke()
    assert change(display_name="Somebody Else").display_name == "Somebody Else"


@pytest.mark.parametrize(("since_days", "ended"), [(-1, False), (9, True)])
def test_only_a_donor_who_pays_now_is_offered(since_days: int, ended: bool) -> None:
    world, donor = new_sponsorship(), new_donor("Other Example")
    event, _ = supported([world.person])
    until = timezone.localdate() - timedelta(days=1) if ended else None
    funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk, since_days=since_days, until=until)
    keeper = staff(Role.LEADERSHIP_COORDINATOR)
    partners.set_named_sponsorship(
        keeper, donor.pk, world.policy.pk, ExpectedVersion(donor.version), now=timezone.now()
    )
    [offer] = sponsorship.own_offers(world.user, now=timezone.now())
    assert offer.donor.pk == world.donor.pk


def test_support_paid_on_a_joined_record_still_counts() -> None:
    world = new_sponsorship()
    donor = new_donor("Other Example")
    duplicate = students(1)[0]
    event, _ = supported([duplicate])
    funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk)
    keeper = staff(Role.LEADERSHIP_COORDINATOR)
    partners.set_named_sponsorship(
        keeper, donor.pk, world.policy.pk, ExpectedVersion(donor.version), now=timezone.now()
    )
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=duplicate.pk).update(
            merged_into=world.person.pk, archived_at=timezone.now(), archive_reason="Merged as a duplicate."
        )
    offered = {offer.donor.pk for offer in sponsorship.own_offers(world.user, now=timezone.now())}
    assert offered == {donor.pk, world.donor.pk}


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


def test_staff_without_reach_over_the_person_cannot_write_about_them() -> None:
    world = new_sponsorship()
    world.agree()
    liaison = staff(Role.SCHOOL_LIAISON, new_school())
    with pytest.raises((NotFoundError, PermissionDeniedError)):
        sponsorship.prepare_card(liaison, world.donor.pk, world.person.pk, WORDS, now=timezone.now())
    with as_probe(context_of(liaison)):
        assert not BeneficiarySponsorshipConsent.objects.exists()
