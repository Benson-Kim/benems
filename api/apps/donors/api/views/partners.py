from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.donors.api import schemas as s
from apps.donors.domain.values import PartnerKind, ProgrammeKind
from apps.donors.models import DonorFundedProgrammeLink, DonorPartner, DonorProgrammeMilestone
from apps.donors.services import partners
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import ArchiveRequest, disclose, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.domain.errors import NotFoundError
from apps.platform.domain.money import Currency
from apps.platform.http.etag import if_match

TAG = "Donors"


def _donor(row: DonorPartner) -> s.DonorResponse:
    return s.DonorResponse(
        id=row.pk,
        version=row.version,
        partner_code=row.partner_code,
        display_name=row.display_name,
        partner_kind=PartnerKind(row.partner_kind),
        contact_email=row.contact_email,
        phone=row.phone,
        country_code=row.country_code,
        billing_address=row.billing_address,
        notes=row.notes,
        allow_named_sponsorship=row.allow_named_sponsorship,
        sponsorship_policy_id=row.sponsorship_policy_id,
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _respond(row: DonorPartner, status: int = 200) -> JsonResponse:
    return versioned_response(_donor(row), row.version, status)


def _milestone(row: DonorProgrammeMilestone) -> s.MilestoneResponse:
    return s.MilestoneResponse(
        id=row.pk, title=row.title, summary=row.summary, due_on=row.due_on, reached_on=row.reached_on
    )


def programme_of(row: DonorFundedProgrammeLink) -> s.FundedProgrammeResponse:
    milestones = sorted(row.milestones.all(), key=lambda item: (item.created_at, item.pk))
    return s.FundedProgrammeResponse(
        id=row.pk,
        programme_kind=ProgrammeKind(row.programme_kind),
        programme_public_title=row.programme_public_title,
        currency=Currency(row.currency),
        committed_minor=row.committed_minor,
        active_from=row.active_from,
        active_until=row.active_until,
        milestones=[_milestone(item) for item in milestones],
    )


def _read(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
    donor = partners.get_donor(current_user(request), kept_id, now=timezone.now())
    disclose(request, partners.DONOR, [donor.pk])
    return _respond(donor)


def _read_programme(request: HttpRequest, kept_id: uuid.UUID, /, **path: object) -> JsonResponse:
    found = partners.list_funded_programmes(current_user(request), uuid.UUID(str(path["donor_id"])), now=timezone.now())
    for link in found:
        if link.pk == kept_id:
            return respond(programme_of(link))
    raise NotFoundError("This donor does not fund that programme.")


def _read_milestone(request: HttpRequest, kept_id: uuid.UUID, /, **path: object) -> JsonResponse:
    found = partners.list_funded_programmes(current_user(request), uuid.UUID(str(path["donor_id"])), now=timezone.now())
    for link in found:
        for milestone in link.milestones.all():
            if milestone.pk == kept_id:
                return respond(_milestone(milestone))
    raise NotFoundError("Milestone not found.")


@reads(Action.DONOR_VIEW, EndpointSpec("listDonors", "Donors, newest first", TAG, s.DonorPage, query=CursorQuery))
def list_donors(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = partners.list_donors(current_user(request), cursor=query.cursor, limit=query.limit, now=timezone.now())
    disclose(request, partners.DONOR, [row.pk for row in page.items])
    return respond(s.DonorPage(items=[_donor(row) for row in page.items], next_cursor=page.next_cursor))


@reads(Action.DONOR_VIEW, EndpointSpec("getDonor", "One donor", TAG, s.DonorResponse, errors=(404,)), etag=True)
def get_donor(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    return _read(request, donor_id)


@writes(
    Action.DONOR_MANAGE,
    EndpointSpec(
        "createDonor",
        "Record a donor. Nobody can sign in for them until access is given.",
        TAG,
        s.DonorResponse,
        status=201,
        request=s.DonorCreate,
        errors=(409,),
    ),
    recall=_read,
)
def create_donor(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.DonorCreate)
    details = partners.DonorDetails(**{**dict(body), "contact_email": body.contact_email or ""})
    return _respond(partners.create_donor(current_user(request), details, now=timezone.now()), 201)


@writes(
    Action.DONOR_MANAGE,
    EndpointSpec(
        "updateDonor", "Correct a donor's details", TAG, s.DonorResponse, request=s.DonorUpdate, errors=(404, 409)
    ),
    recall=_read,
    versioned=True,
)
def update_donor(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.DonorUpdate).sent()
    if "contact_email" in changes:
        changes["contact_email"] = changes["contact_email"] or ""
    return _respond(
        partners.update_donor(current_user(request), donor_id, changes, if_match(request), now=timezone.now())
    )


@writes(
    Action.DONOR_MANAGE,
    EndpointSpec(
        "archiveDonor",
        "Close a donor's portal. Their people's access must have ended first.",
        TAG,
        s.DonorResponse,
        request=ArchiveRequest,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
)
def archive_donor(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    return _respond(
        partners.archive_donor(current_user(request), donor_id, reason, if_match(request), now=timezone.now())
    )


@writes(
    Action.DONOR_MANAGE,
    EndpointSpec(
        "setNamedSponsorship",
        "Allow a donor named sponsorship under an approved policy, or stop it",
        TAG,
        s.DonorResponse,
        request=s.NamedSponsorshipUpdate,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
    step_up=True,
)
def set_named_sponsorship(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    policy_id = parse_body(request, s.NamedSponsorshipUpdate).policy_id
    return _respond(
        partners.set_named_sponsorship(
            current_user(request), donor_id, policy_id, if_match(request), now=timezone.now()
        )
    )


@reads(
    Action.DONOR_VIEW,
    EndpointSpec(
        "listFundedProgrammes", "What a donor funds, with news about it", TAG, s.FundedProgrammeList, errors=(404,)
    ),
    sensitive=False,
)
def list_funded_programmes(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    found = partners.list_funded_programmes(current_user(request), donor_id, now=timezone.now())
    return respond(s.FundedProgrammeList(items=[programme_of(link) for link in found]))


@writes(
    Action.DONOR_MANAGE,
    EndpointSpec(
        "fundProgramme",
        "Record that a donor funds a programme",
        TAG,
        s.FundedProgrammeResponse,
        status=201,
        request=s.FundedProgrammeCreate,
        errors=(404, 409),
    ),
    recall=_read_programme,
)
def fund_programme(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    funding = partners.Funding(**dict(parse_body(request, s.FundedProgrammeCreate)))
    link = partners.fund_programme(current_user(request), donor_id, funding, now=timezone.now())
    return respond(programme_of(link), status=201)


@writes(
    Action.DONOR_MANAGE,
    EndpointSpec(
        "endFunding",
        "Set the last day a donor funds a programme",
        TAG,
        s.FundedProgrammeResponse,
        request=s.FundingEnd,
        errors=(404,),
    ),
    recall=_read_programme,
)
def end_funding(request: HttpRequest, donor_id: uuid.UUID, programme_id: uuid.UUID) -> JsonResponse:
    last_day = parse_body(request, s.FundingEnd).active_until
    link = partners.end_funding(current_user(request), donor_id, programme_id, last_day, now=timezone.now())
    return respond(programme_of(link))


@writes(
    Action.DONOR_MANAGE,
    EndpointSpec(
        "addMilestone",
        "Tell a donor news about a programme as a whole",
        TAG,
        s.MilestoneResponse,
        status=201,
        request=s.MilestoneCreate,
        errors=(404, 409),
    ),
    recall=_read_milestone,
)
def add_milestone(request: HttpRequest, donor_id: uuid.UUID, programme_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.MilestoneCreate)
    milestone = partners.add_milestone(current_user(request), donor_id, programme_id, **dict(body), now=timezone.now())
    return respond(_milestone(milestone), status=201)


@writes(
    Action.DONOR_MANAGE,
    EndpointSpec(
        "reachMilestone",
        "Mark a milestone as reached",
        TAG,
        s.MilestoneResponse,
        request=s.MilestoneReached,
        errors=(404, 409),
    ),
    recall=_read_milestone,
)
def reach_milestone(request: HttpRequest, donor_id: uuid.UUID, milestone_id: uuid.UUID) -> JsonResponse:
    day = parse_body(request, s.MilestoneReached).reached_on
    return respond(
        _milestone(partners.reach_milestone(current_user(request), donor_id, milestone_id, day, now=timezone.now()))
    )
