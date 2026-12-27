"""Named sponsorship: an adult agrees, two staff members agree on a few words, and one donor reads them.

Everything that changes who may read a card first takes the person's own lock, so an answer and a card can never
pass each other. Nothing here touches a scholarship: agreeing, refusing and taking back change nothing else.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db.models import BooleanField, Func, Q, QuerySet, UUIDField, Value
from django.db.models.functions import Cast
from django.utils import timezone

from apps.beneficiaries.domain.sponsorship import LONGEST_CONSENT, ShareField, SponsorshipConsentAction
from apps.beneficiaries.models import Beneficiary, BeneficiarySponsorshipConsent
from apps.beneficiaries.services.access import (
    authorize_on,
    find_beneficiary,
    hold_beneficiaries,
    lineage,
    lock_own_beneficiary,
    own_beneficiary,
    portal_decision,
)
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND, reveal, seal_text
from apps.donors.domain.values import holds_contact_details
from apps.donors.models import ApprovedSponsorshipCard, DonorFundedProgrammeLink, DonorPartner
from apps.donors.services import programmes
from apps.donors.services.access import authorize_staff, find_donor, lock_donor, record
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services.authorization import require_current
from apps.identity.services.locking import lock_accounts
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.locks import lock_subject
from apps.schools.services.access import acting_as

CARD = "sponsorship_card"
CONSENT = "sponsorship_consent"
NEWEST_FIRST = Keyset("donors.cards", ("-created_at", "-id"))
MAX_LISTED = 100
NO_CARD = "Sponsorship card not found."
NO_CONSENT = "This person has not agreed to anything with this donor."
NOT_OFFERED = "This donor does not offer named sponsorship to you."


class _LiveConsent(Func):
    """The consent a card may stand on now, or null: the one answer the database gives to everybody."""

    function = "app_live_sponsorship_consent"
    output_field = UUIDField()


_WORD = re.compile(r"[^\W\d_]{2,}")


@dataclass(frozen=True, slots=True)
class CardWords:
    display_first_name: str = ""
    programme_stage_label: str = ""
    approved_narrative: str = ""


def _plain(text: str) -> str:
    """Without accents or capitals, which people leave out when they type a name."""
    return "".join(sign for sign in unicodedata.normalize("NFKD", text) if not unicodedata.combining(sign)).casefold()


def _name_parts(text: str) -> set[str]:
    return set(_WORD.findall(_plain(text)))


def _code(text: str) -> str:
    return "".join(sign for sign in _plain(text) if sign.isalnum())


def says_who_it_is(words: CardWords, beneficiary: Beneficiary, agreed: Collection[str]) -> bool:
    """Whether any field holds a part of the name the person did not agree to share, or a code of theirs. All they
    can agree to is their first name."""
    said = " ".join((words.display_first_name, words.programme_stage_label, words.approved_narrative))
    records = Beneficiary.objects.filter(pk__in=lineage(beneficiary)).values_list("full_name", "kh_code")
    withheld = set().union(*(_name_parts(name) for name, _ in records))
    if ShareField.FIRST_NAME.value in agreed:
        withheld -= _name_parts(beneficiary.full_name.strip().partition(" ")[0])
    return not withheld.isdisjoint(_name_parts(said)) or any(_code(code) in _code(said) for _, code in records)


def _refuse_naming(words: CardWords, beneficiary: Beneficiary, consent: BeneficiarySponsorshipConsent) -> None:
    agreed = consent.granted_scopes_json
    if not says_who_it_is(words, beneficiary, agreed):
        return
    if ShareField.FIRST_NAME.value in agreed:
        raise ValidationError("Use only the person's first name, and leave out their record code.")
    raise ValidationError("This person did not agree to share their name. Leave out every part of it, and their code.")


@dataclass(frozen=True, slots=True)
class Offer:
    """A donor who may be told about the person, and the person's newest answer if there is one."""

    donor: DonorPartner
    answer: BeneficiarySponsorshipConsent | None
    is_live: bool


def live_consent(beneficiary_id: uuid.UUID, donor_id: uuid.UUID) -> uuid.UUID | None:
    person = Cast(Value(beneficiary_id), UUIDField())
    return DonorPartner.objects.filter(pk=donor_id).values_list(_LiveConsent(person, "id"), flat=True).first()


def _latest(beneficiary_id: uuid.UUID, donor_id: uuid.UUID) -> BeneficiarySponsorshipConsent | None:
    answers = BeneficiarySponsorshipConsent.objects.filter(beneficiary=beneficiary_id, donor_partner=donor_id)
    return answers.order_by("-created_at").first()


def _after(latest: BeneficiarySponsorshipConsent | None, now: datetime) -> datetime:
    """The order of the answers decides, and a request that waited for another began before it."""
    return now if latest is None else max(now, latest.created_at + timedelta(microseconds=1))


def _end_cards(cards: Iterable[ApprovedSponsorshipCard], now: datetime) -> int:
    ended = list(cards)
    for card in ended:
        card.withdraw(now)
    return len(ended)


def _lock_active_cards(beneficiary_id: uuid.UUID, donor_id: uuid.UUID) -> list[ApprovedSponsorshipCard]:
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "sponsorship cards")
    cards = ApprovedSponsorshipCard.objects.select_for_update(of=("self",)).filter(
        beneficiary=beneficiary_id, donor_partner=donor_id, revoked_at__isnull=True
    )
    return list(cards.order_by("pk"))


def _offered_to(beneficiary: Beneficiary, now: datetime) -> list[DonorPartner]:
    """Only donors who now fund something that reaches the person, so nobody browses a list of donors."""
    today = timezone.localdate(now)
    funding = DonorFundedProgrammeLink.objects.filter(
        programmes.funding_of(lineage(beneficiary)),
        Q(active_until__isnull=True) | Q(active_until__gte=today),
        active_from__lte=today,
    )
    donors = DonorPartner.objects.select_related("sponsorship_policy").filter(
        pk__in=funding.values("donor_partner"),
        allow_named_sponsorship=True,
        archived_at__isnull=True,
        sponsorship_policy__approved_at__isnull=False,
        sponsorship_policy__revoked_at__isnull=True,
    )
    return list(donors.order_by("display_name", "pk")[:MAX_LISTED])


def own_offers(user: AppUser, *, now: datetime) -> list[Offer]:
    """Donors the person may answer, and any they already answered, so that taking back never depends on an offer."""
    with acting_as(user):
        beneficiary = own_beneficiary(user, Action.PORTAL_SPONSORSHIP_CONSENT, now)
        with rls_transaction(SYSTEM_CONTEXT):
            answers: dict[uuid.UUID, BeneficiarySponsorshipConsent] = {}
            given = BeneficiarySponsorshipConsent.objects.filter(beneficiary=beneficiary).order_by("-created_at")
            for answer in given.select_related("donor_partner__sponsorship_policy", "policy")[:MAX_LISTED]:
                answers.setdefault(answer.donor_partner_id, answer)
            donors = {donor.pk: donor for donor in _offered_to(beneficiary, now)}
            for answer in answers.values():
                donors.setdefault(answer.donor_partner_id, answer.donor_partner)
            offers = [
                Offer(donor, answer, answer is not None and answer.pk == live_consent(beneficiary.pk, key))
                for key, donor in donors.items()
                for answer in [answers.get(key)]
            ]
        reveal([offer.answer for offer in offers if offer.answer is not None], "sealed_note")
        return offers


def grant_consent(
    user: AppUser,
    donor_id: uuid.UUID,
    *,
    policy_id: uuid.UUID,
    fields: Collection[ShareField],
    cross_border_acknowledged: bool,
    expires_at: datetime,
    note: str = "",
    now: datetime,
) -> BeneficiarySponsorshipConsent:
    """``policy_id`` is the policy the person read. Another one in force by now needs reading first."""
    if not cross_border_acknowledged:
        raise ValidationError("Confirm that you know the sponsor may read this outside your country.")
    if not fields:
        raise ValidationError("Choose at least one thing the sponsor may read.")
    if not now < expires_at <= now + LONGEST_CONSENT:
        raise ValidationError("Choose a last day within the next year.")
    with acting_as(user):
        found = own_beneficiary(user, Action.PORTAL_SPONSORSHIP_CONSENT, now)
        with rls_transaction(SYSTEM_CONTEXT):
            lock_subject(SUBJECT_KIND, found.pk)
            current = require_current(user, lock_accounts(user.pk).get(user.pk))
            donor = lock_donor(donor_id)
            beneficiary, decision = lock_own_beneficiary(current, Action.PORTAL_SPONSORSHIP_CONSENT, now)
            if beneficiary.pk != found.pk:
                raise ConflictError("Your record has just changed. Try again.")
            offered = next((item for item in _offered_to(beneficiary, now) if item.pk == donor.pk), None)
            if offered is None or offered.sponsorship_policy is None:
                raise NotFoundError(NOT_OFFERED)
            policy = offered.sponsorship_policy
            if policy.pk != policy_id:
                raise ConflictError("What this sponsor may be told has changed. Read it again before you answer.")
            if not policy.allowed_fields.issuperset(fields):
                raise ValidationError("This sponsor may not be told all of that.")
            _refuse_minor(beneficiary)
            _end_cards(_lock_active_cards(beneficiary.pk, donor.pk), now)
            given_at = _after(_latest(beneficiary.pk, donor.pk), now)
            consent = BeneficiarySponsorshipConsent.objects.create(
                beneficiary=beneficiary,
                donor_partner=donor,
                policy=policy,
                user=current,
                consent_action=SponsorshipConsentAction.GRANTED.value,
                cross_border_acknowledged=True,
                granted_scopes_json=sorted(field.value for field in set(fields)),
                sealed_note=seal_text(beneficiary.pk, note),
                expires_at=expires_at,
                created_at=given_at,
            )
            enqueue_outbox_event("sponsorship.consent_granted", {"consent_id": str(consent.pk)})
        record("sponsorship_consent.grant", CONSENT, consent.pk, user, decision, donor_id=str(donor.pk))
        reveal([consent], "sealed_note")
        return consent


def _refuse_minor(beneficiary: Beneficiary) -> None:
    is_minor = Beneficiary.objects.filter(pk=beneficiary.pk).values_list(
        Func("id", function="app_beneficiary_is_minor", output_field=BooleanField()), flat=True
    )
    if is_minor.first() is not False:
        raise ConflictError("Only an adult whose age has been confirmed can agree to this.")


def revoke_sponsorship_consent(
    user: AppUser, donor_id: uuid.UUID, *, note: str = "", now: datetime
) -> BeneficiarySponsorshipConsent:
    """Takes effect for everyone at the moment it commits. Asking twice is harmless."""
    with acting_as(user):
        found = own_beneficiary(user, Action.PORTAL_SPONSORSHIP_CONSENT, now)
        with rls_transaction(SYSTEM_CONTEXT):
            lock_subject(SUBJECT_KIND, found.pk)
            current = require_current(user, lock_accounts(user.pk).get(user.pk))
            donor = lock_donor(donor_id)
            beneficiary, decision = lock_own_beneficiary(current, Action.PORTAL_SPONSORSHIP_CONSENT, now)
            if beneficiary.pk != found.pk:
                raise ConflictError("Your record has just changed. Try again.")
            latest = _latest(beneficiary.pk, donor.pk)
            if latest is None:
                raise NotFoundError("You have not agreed to anything with this donor.")
            revoked, ended = _take_back(latest, now, note=note)
        record(
            "sponsorship_consent.revoke", CONSENT, revoked.pk, user, decision, donor_id=str(donor.pk), cards_ended=ended
        )
        reveal([revoked], "sealed_note")
        return revoked


def _take_back(
    latest: BeneficiarySponsorshipConsent, now: datetime, *, note: str = "", recorded_by: AppUser | None = None
) -> tuple[BeneficiarySponsorshipConsent, int]:
    """The answer that ends the consent, and how many cards ended with it. The caller holds the person and donor."""
    if latest.consent_action == SponsorshipConsentAction.REVOKED:
        return latest, 0
    ended = _end_cards(_lock_active_cards(latest.beneficiary_id, latest.donor_partner_id), now)
    revoked = BeneficiarySponsorshipConsent.objects.create(
        beneficiary_id=latest.beneficiary_id,
        donor_partner_id=latest.donor_partner_id,
        policy_id=latest.policy_id,
        user_id=latest.user_id,
        recorded_by=recorded_by,
        consent_action=SponsorshipConsentAction.REVOKED.value,
        sealed_note=seal_text(latest.beneficiary_id, note),
        created_at=_after(latest, now),
    )
    enqueue_outbox_event("sponsorship.consent_revoked", {"consent_id": str(revoked.pk)})
    return revoked, ended


def end_consent_on_request(
    actor: AppUser, donor_id: uuid.UUID, beneficiary_id: uuid.UUID, *, now: datetime
) -> BeneficiarySponsorshipConsent:
    """For someone who asks staff instead of answering in their own portal, or can no longer open it."""
    with acting_as(actor):
        found = find_beneficiary(actor, beneficiary_id, now)
        authorize_on(actor, Action.SPONSORSHIP_CARD_PREPARE, found, now)
        with rls_transaction(SYSTEM_CONTEXT):
            lock_subject(SUBJECT_KIND, found.pk)
            current = require_current(actor, lock_accounts(actor.pk).get(actor.pk))
            donor = lock_donor(donor_id)
            (beneficiary,) = hold_beneficiaries(found.pk)
            decision = authorize_on(current, Action.SPONSORSHIP_CARD_PREPARE, beneficiary, now)
            latest = _latest(beneficiary.pk, donor.pk)
            if latest is None:
                raise NotFoundError(NO_CONSENT)
            revoked, ended = _take_back(latest, now, recorded_by=current)
        record(
            "sponsorship_consent.end_on_request",
            CONSENT,
            revoked.pk,
            actor,
            decision,
            donor_id=str(donor.pk),
            cards_ended=ended,
        )
        return revoked


def find_consent(actor: AppUser, consent_id: uuid.UUID, *, now: datetime) -> BeneficiarySponsorshipConsent:
    """For staff, without the note the person sealed with it."""
    with acting_as(actor):
        authorize_staff(actor, Action.SPONSORSHIP_CARD_PREPARE, now)
        consent = BeneficiarySponsorshipConsent.objects.filter(pk=consent_id).first()
        if consent is None:
            raise NotFoundError(NO_CONSENT)
        return consent


def find_own_consent(user: AppUser, consent_id: uuid.UUID, *, now: datetime) -> BeneficiarySponsorshipConsent:
    with acting_as(user):
        portal_decision(user, Action.PORTAL_SPONSORSHIP_CONSENT, now)
        consent = BeneficiarySponsorshipConsent.objects.filter(pk=consent_id, user=user).first()
        if consent is None:
            raise NotFoundError("Your answer was not found.")
        reveal([consent], "sealed_note")
        return consent


def _live_for(donor_id: uuid.UUID) -> QuerySet[BeneficiarySponsorshipConsent]:
    return BeneficiarySponsorshipConsent.objects.filter(
        donor_partner=donor_id, pk=_LiveConsent("beneficiary_id", "donor_partner_id")
    )


def has_live_consent(donor_id: uuid.UUID) -> bool:
    """Run as the system, holding the donor."""
    return _live_for(donor_id).exists()


def list_consenting(actor: AppUser, donor_id: uuid.UUID, *, now: datetime) -> list[BeneficiarySponsorshipConsent]:
    """The adults a card can be prepared about for this donor, among the people the staff member may see."""
    with acting_as(actor):
        authorize_staff(actor, Action.SPONSORSHIP_CARD_PREPARE, now, deciding_on=donor_id)
        find_donor(donor_id)
        return list(_live_for(donor_id).select_related("beneficiary").order_by("-created_at", "pk")[:MAX_LISTED])


def prepare_card(
    actor: AppUser, donor_id: uuid.UUID, beneficiary_id: uuid.UUID, words: CardWords, *, now: datetime
) -> ApprovedSponsorshipCard:
    texts = (words.display_first_name, words.programme_stage_label, words.approved_narrative)
    if not any(texts):
        raise ValidationError("Write at least one part of the card.")
    if any(holds_contact_details(text) for text in texts):
        raise ValidationError("Leave out email addresses and long numbers: the sponsor reads this text.")
    with acting_as(actor):
        authorize_staff(actor, Action.SPONSORSHIP_CARD_PREPARE, now, deciding_on=donor_id)
        found = find_beneficiary(actor, beneficiary_id, now)
        authorize_on(actor, Action.SPONSORSHIP_CARD_PREPARE, found, now)
        with rls_transaction(SYSTEM_CONTEXT):
            lock_subject(SUBJECT_KIND, found.pk)
            current = require_current(actor, lock_accounts(actor.pk).get(actor.pk))
            donor = lock_donor(donor_id)
            (beneficiary,) = hold_beneficiaries(found.pk)
            decision = authorize_on(current, Action.SPONSORSHIP_CARD_PREPARE, beneficiary, now)
            consent = _require_live_consent(beneficiary.pk, donor.pk)
            _refuse_naming(words, beneficiary, consent)
            if _lock_active_cards(beneficiary.pk, donor.pk):
                raise ConflictError("There is already a card for this person and donor. Withdraw it first.")
            card = ApprovedSponsorshipCard(
                donor_partner=donor,
                beneficiary=beneficiary,
                consent=consent,
                display_first_name=words.display_first_name,
                programme_stage_label=words.programme_stage_label,
                approved_narrative=words.approved_narrative,
                prepared_by=current,
                created_at=now,
            )
            if card.shows_more_than(consent.granted_scopes_json):
                raise ValidationError("The card says more than this person agreed to share.")
            card.save(force_insert=True)
        record("sponsorship_card.prepare", CARD, card.pk, actor, decision, donor_id=str(donor.pk))
        return card


def _require_live_consent(beneficiary_id: uuid.UUID, donor_id: uuid.UUID) -> BeneficiarySponsorshipConsent:
    consent_id = live_consent(beneficiary_id, donor_id)
    if consent_id is None:
        raise ConflictError("This person's consent for this donor is not in force.")
    return BeneficiarySponsorshipConsent.objects.get(pk=consent_id)


def _find_card(donor_id: uuid.UUID, card_id: uuid.UUID) -> ApprovedSponsorshipCard:
    cards = ApprovedSponsorshipCard.objects.select_related("consent")
    card = cards.filter(pk=card_id, donor_partner=donor_id).first()
    if card is None:
        raise NotFoundError(NO_CARD)
    return card


def _lock_card(card_id: uuid.UUID) -> ApprovedSponsorshipCard:
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "sponsorship cards")
    return ApprovedSponsorshipCard.objects.select_related("consent").select_for_update(of=("self",)).get(pk=card_id)


def approve_card(actor: AppUser, donor_id: uuid.UUID, card_id: uuid.UUID, *, now: datetime) -> ApprovedSponsorshipCard:
    with acting_as(actor):
        authorize_staff(actor, Action.SPONSORSHIP_CARD_APPROVE, now, deciding_on=donor_id)
        found = _find_card(donor_id, card_id)
        authorize_on(actor, Action.SPONSORSHIP_CARD_APPROVE, find_beneficiary(actor, found.beneficiary_id, now), now)
        with rls_transaction(SYSTEM_CONTEXT):
            lock_subject(SUBJECT_KIND, found.beneficiary_id)
            current = require_current(actor, lock_accounts(actor.pk).get(actor.pk))
            lock_donor(donor_id)
            (beneficiary,) = hold_beneficiaries(found.beneficiary_id)
            decision = authorize_on(current, Action.SPONSORSHIP_CARD_APPROVE, beneficiary, now)
            card = _lock_card(card_id)
            consent = _require_live_consent(beneficiary.pk, donor_id)
            if card.consent_id != consent.pk:
                raise ConflictError("This card was written under an older answer. Prepare a new one.")
            words = CardWords(card.display_first_name, card.programme_stage_label, card.approved_narrative)
            _refuse_naming(words, beneficiary, consent)
            card.approve(current, now)
        record("sponsorship_card.approve", CARD, card.pk, actor, decision, donor_id=str(donor_id))
        return card


def withdraw_card(actor: AppUser, donor_id: uuid.UUID, card_id: uuid.UUID, *, now: datetime) -> ApprovedSponsorshipCard:
    with acting_as(actor):
        found = _find_card(donor_id, card_id)
        subject = find_beneficiary(actor, found.beneficiary_id, now)
        decision = authorize_on(actor, Action.SPONSORSHIP_CARD_PREPARE, subject, now)
        with rls_transaction(SYSTEM_CONTEXT):
            lock_subject(SUBJECT_KIND, found.beneficiary_id)
            card = _lock_card(card_id)
            if card.revoked_at is None:
                _end_cards([card], now)
        record("sponsorship_card.withdraw", CARD, card.pk, actor, decision, donor_id=str(donor_id))
        return card


def list_cards(
    actor: AppUser, donor_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> CursorPage[ApprovedSponsorshipCard]:
    with acting_as(actor):
        authorize_staff(actor, Action.SPONSORSHIP_CARD_PREPARE, now)
        find_donor(donor_id)
        rows = ApprovedSponsorshipCard.objects.select_related("consent").filter(donor_partner=donor_id)
        return cursor_page(rows, NEWEST_FIRST, cursor=cursor, limit=limit)


def find_card(actor: AppUser, card_id: uuid.UUID, action: Action, *, now: datetime) -> ApprovedSponsorshipCard:
    """For someone who may still do ``action``."""
    with acting_as(actor):
        authorize_staff(actor, action, now)
        card = ApprovedSponsorshipCard.objects.select_related("consent").filter(pk=card_id).first()
        if card is None:
            raise NotFoundError(NO_CARD)
        return card


def readable_cards() -> Q:
    """Cards their donor may read at this moment."""
    return Q(
        published_at__isnull=False,
        revoked_at__isnull=True,
        consent=_LiveConsent("beneficiary_id", "donor_partner_id"),
    )
