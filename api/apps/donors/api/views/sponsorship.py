from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.beneficiaries.domain.sponsorship import ShareField, SponsorshipConsentAction
from apps.beneficiaries.models import BeneficiarySponsorshipConsent
from apps.donors.api import schemas as s
from apps.donors.models import ApprovedSponsorshipCard, NamedSponsorshipPolicy
from apps.donors.services import policies, sponsorship
from apps.identity.api.decorators import Recall, current_user
from apps.identity.api.endpoints import RateLimit, disclose, reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action

TAG = "Donors"
PORTAL = "Portal"
ANSWERS_PER_HOUR = 30
HOUR = 3600


def _policy(row: NamedSponsorshipPolicy) -> s.SponsorshipPolicyResponse:
    status = s.SponsorshipPolicyStatus.IN_FORCE if row.is_in_force else s.SponsorshipPolicyStatus.PROPOSED
    return s.SponsorshipPolicyResponse(
        id=row.pk,
        code=row.code,
        label=row.label,
        dpia_reference_code=row.dpia_reference_code,
        legal_basis_summary=row.legal_basis_summary,
        allowed_fields=sorted(row.allowed_fields),
        status=status if row.revoked_at is None else s.SponsorshipPolicyStatus.ENDED,
        proposed_by_id=row.proposed_by_id,
        approved_by_id=row.approved_by_id,
        approved_at=row.approved_at,
        revoked_at=row.revoked_at,
        created_at=row.created_at,
    )


def _card(row: ApprovedSponsorshipCard) -> s.CardResponse:
    status = s.CardStatus.WAITING if row.published_at is None else s.CardStatus.PUBLISHED
    return s.CardResponse(
        id=row.pk,
        beneficiary_id=row.beneficiary_id,
        status=status if row.revoked_at is None else s.CardStatus.WITHDRAWN,
        agreed_fields=[ShareField(name) for name in row.consent.granted_scopes_json],
        display_first_name=row.display_first_name,
        programme_stage_label=row.programme_stage_label,
        approved_narrative=row.approved_narrative,
        prepared_by_id=row.prepared_by_id,
        approved_by_id=row.approved_by_id,
        published_at=row.published_at,
        revoked_at=row.revoked_at,
        created_at=row.created_at,
    )


def _consent(row: BeneficiarySponsorshipConsent) -> s.ConsentResponse:
    return s.ConsentResponse(
        id=row.pk,
        donor_id=row.donor_partner_id,
        policy_id=row.policy_id,
        consent_action=SponsorshipConsentAction(row.consent_action),
        fields=[ShareField(name) for name in row.granted_scopes_json],
        note=row.sealed_note,
        expires_at=row.expires_at,
        created_at=row.created_at,
        ended_by_staff=row.recorded_by_id is not None,
    )


def _offer(offer: sponsorship.Offer) -> s.SponsorshipOffer:
    policy = offer.donor.sponsorship_policy
    can_agree = (
        policy is not None
        and policy.is_in_force
        and offer.donor.allow_named_sponsorship
        and offer.donor.archived_at is None
    )
    return s.SponsorshipOffer(
        donor_id=offer.donor.pk,
        donor_name=offer.donor.display_name,
        policy_id=policy.pk if policy and can_agree else None,
        legal_basis_summary=policy.legal_basis_summary if policy and can_agree else "",
        allowed_fields=sorted(policy.allowed_fields) if policy and can_agree else [],
        can_agree=can_agree,
        is_live=offer.is_live,
        answer=None if offer.answer is None else _consent(offer.answer),
    )


def _read_policy(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return respond(_policy(policies.find_policy(current_user(request), kept_id, now=timezone.now())))


def _recall_card(action: Action) -> Recall:
    def recall(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
        card = sponsorship.find_card(current_user(request), kept_id, action, now=timezone.now())
        disclose(request, sponsorship.CARD, [card.pk])
        return respond(_card(card))

    return recall


def _ended(row: BeneficiarySponsorshipConsent) -> s.EndedConsent:
    return s.EndedConsent(id=row.pk, beneficiary_id=row.beneficiary_id, ended_at=row.created_at)


def _read_ended(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
    consent = sponsorship.find_consent(current_user(request), kept_id, now=timezone.now())
    disclose(request, "beneficiary", [consent.beneficiary_id])
    return respond(_ended(consent))


def _read_consent(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
    consent = sponsorship.find_own_consent(current_user(request), kept_id, now=timezone.now())
    disclose(request, sponsorship.CONSENT, [consent.pk])
    return respond(_consent(consent))


@reads(
    Action.SPONSORSHIP_POLICY_VIEW,
    EndpointSpec(
        "listSponsorshipPolicies",
        "Policies that say what a sponsor may be told, newest first",
        TAG,
        s.SponsorshipPolicyPage,
        query=CursorQuery,
    ),
    sensitive=False,
)
def list_policies(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = policies.list_policies(current_user(request), cursor=query.cursor, limit=query.limit, now=timezone.now())
    return respond(s.SponsorshipPolicyPage(items=[_policy(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.SPONSORSHIP_POLICY_PROPOSE,
    EndpointSpec(
        "proposeSponsorshipPolicy",
        "Propose what sponsors may be told about adults. Another custodian must approve it.",
        TAG,
        s.SponsorshipPolicyResponse,
        status=201,
        request=s.SponsorshipPolicyCreate,
        errors=(409,),
    ),
    recall=_read_policy,
    step_up=True,
)
def propose_policy(request: HttpRequest) -> JsonResponse:
    details = policies.PolicyDetails(**dict(parse_body(request, s.SponsorshipPolicyCreate)))
    return respond(_policy(policies.propose_policy(current_user(request), details, now=timezone.now())), status=201)


@writes(
    Action.SPONSORSHIP_POLICY_APPROVE,
    EndpointSpec(
        "approveSponsorshipPolicy",
        "Approve a policy another custodian proposed",
        TAG,
        s.SponsorshipPolicyResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read_policy,
    step_up=True,
)
def approve_policy(request: HttpRequest, policy_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return respond(_policy(policies.approve_policy(current_user(request), policy_id, now=timezone.now())))


@writes(
    Action.SPONSORSHIP_POLICY_PROPOSE,
    EndpointSpec(
        "endSponsorshipPolicy",
        "End a policy at once. Every card under it stops showing, and it cannot be brought back.",
        TAG,
        s.SponsorshipPolicyResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read_policy,
    step_up=True,
)
def end_policy(request: HttpRequest, policy_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return respond(_policy(policies.end_policy(current_user(request), policy_id, now=timezone.now())))


@reads(
    Action.SPONSORSHIP_CARD_PREPARE,
    EndpointSpec(
        "listConsentingAdults",
        "Adults who agreed to this donor reading about them, among those you may see",
        TAG,
        s.ConsentingAdultList,
        errors=(404,),
    ),
)
def list_consenting(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    found = sponsorship.list_consenting(current_user(request), donor_id, now=timezone.now())
    disclose(request, "beneficiary", [given.consent.beneficiary_id for given in found])
    return respond(
        s.ConsentingAdultList(
            items=[
                s.ConsentingAdult(
                    beneficiary_id=row.beneficiary_id,
                    kh_code=row.beneficiary.kh_code,
                    full_name=row.beneficiary.full_name,
                    granted_fields=[ShareField(name) for name in row.granted_scopes_json],
                    expires_at=row.expires_at,
                    is_live=given.is_live,
                )
                for given in found
                for row in [given.consent]
                if row.expires_at is not None
            ]
        )
    )


@writes(
    Action.SPONSORSHIP_CARD_PREPARE,
    EndpointSpec(
        "endSponsorshipConsentOnRequest",
        "End an adult's consent because they asked staff to. Their cards for this donor end with it.",
        TAG,
        s.EndedConsent,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read_ended,
)
def end_consent_on_request(request: HttpRequest, donor_id: uuid.UUID, beneficiary_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    ended = sponsorship.end_consent_on_request(current_user(request), donor_id, beneficiary_id, now=timezone.now())
    return respond(_ended(ended))


@reads(
    Action.SPONSORSHIP_CARD_PREPARE,
    EndpointSpec(
        "listSponsorshipCards",
        "A donor's sponsorship cards, newest first",
        TAG,
        s.CardPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_cards(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = sponsorship.list_cards(
        current_user(request), donor_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    disclose(request, sponsorship.CARD, [row.pk for row in page.items])
    return respond(s.CardPage(items=[_card(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.SPONSORSHIP_CARD_PREPARE,
    EndpointSpec(
        "prepareSponsorshipCard",
        "Write what a donor will read about an adult who agreed to it. A second person must approve it.",
        TAG,
        s.CardResponse,
        status=201,
        request=s.CardCreate,
        errors=(404, 409),
    ),
    recall=_recall_card(Action.SPONSORSHIP_CARD_PREPARE),
)
def prepare_card(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.CardCreate)
    words = sponsorship.CardWords(body.display_first_name, body.programme_stage_label, body.approved_narrative)
    card = sponsorship.prepare_card(current_user(request), donor_id, body.beneficiary_id, words, now=timezone.now())
    return respond(_card(card), status=201)


@writes(
    Action.SPONSORSHIP_CARD_APPROVE,
    EndpointSpec(
        "approveSponsorshipCard",
        "Show a card to the donor. Takes someone other than whoever wrote it.",
        TAG,
        s.CardResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_recall_card(Action.SPONSORSHIP_CARD_APPROVE),
    step_up=True,
)
def approve_card(request: HttpRequest, donor_id: uuid.UUID, card_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return respond(_card(sponsorship.approve_card(current_user(request), donor_id, card_id, now=timezone.now())))


@writes(
    Action.SPONSORSHIP_CARD_PREPARE,
    EndpointSpec(
        "withdrawSponsorshipCard",
        "Take a card away from the donor for good",
        TAG,
        s.CardResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    recall=_recall_card(Action.SPONSORSHIP_CARD_PREPARE),
)
def withdraw_card(request: HttpRequest, donor_id: uuid.UUID, card_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return respond(_card(sponsorship.withdraw_card(current_user(request), donor_id, card_id, now=timezone.now())))


@reads(
    Action.PORTAL_SPONSORSHIP_CONSENT,
    EndpointSpec(
        "listOwnSponsorshipOffers",
        "Donors who may be told about you if you agree, and what you answered",
        PORTAL,
        s.SponsorshipOfferList,
        errors=(404,),
    ),
)
def list_own(request: HttpRequest) -> JsonResponse:
    offers = sponsorship.own_offers(current_user(request), now=timezone.now())
    disclose(request, sponsorship.CONSENT, [offer.answer.pk for offer in offers if offer.answer is not None])
    return respond(s.SponsorshipOfferList(items=[_offer(offer) for offer in offers]))


@writes(
    Action.PORTAL_SPONSORSHIP_CONSENT,
    EndpointSpec(
        "grantSponsorshipConsent",
        "Agree that one donor may read the parts you choose. You can take it back at any time.",
        PORTAL,
        s.ConsentResponse,
        status=201,
        request=s.ConsentGrant,
        errors=(404, 409, 429),
    ),
    recall=_read_consent,
    limit=RateLimit("sponsorship-consent", ANSWERS_PER_HOUR, HOUR),
)
def grant_consent(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ConsentGrant)
    consent = sponsorship.grant_consent(current_user(request), **dict(body), now=timezone.now())
    return respond(_consent(consent), status=201)


@writes(
    Action.PORTAL_SPONSORSHIP_CONSENT,
    EndpointSpec(
        "revokeSponsorshipConsent",
        "Take your agreement back. The donor stops seeing anything about you at once.",
        PORTAL,
        s.ConsentResponse,
        request=s.ConsentRevoke,
        errors=(404, 409),
    ),
    recall=_read_consent,
)
def revoke_consent(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ConsentRevoke)
    revoked = sponsorship.revoke_sponsorship_consent(
        current_user(request), body.donor_id, note=body.note, now=timezone.now()
    )
    return respond(_consent(revoked))
