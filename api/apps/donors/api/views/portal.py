from __future__ import annotations

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.documents.domain.filenames import download_name
from apps.documents.domain.kinds import FileKind
from apps.donors.api import schemas as s
from apps.donors.api.views.partners import programme_of
from apps.donors.api.views.snapshots import impact_of
from apps.donors.services import portal
from apps.donors.services.sponsorship import CARD
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import disclose, reads
from apps.identity.api.routing import EndpointSpec, respond
from apps.identity.domain.policy import Action
from apps.publications.api.views import public_figures_of
from apps.publications.domain.figures import THRESHOLD


@reads(
    Action.DONOR_PORTAL_VIEW,
    EndpointSpec(
        "getDonorOverview",
        "What your donation funds: news, figures about groups of five or more, and reports",
        "Donor portal",
        s.DonorOverview,
        errors=(404,),
    ),
)
def overview(request: HttpRequest) -> JsonResponse:
    found = portal.overview(current_user(request), now=timezone.now())
    disclose(request, CARD, [card.pk for card in found.cards])
    return respond(
        s.DonorOverview(
            partner_code=found.donor.partner_code,
            display_name=found.donor.display_name,
            smallest_group=THRESHOLD,
            programmes=[programme_of(link) for link in found.programmes],
            impact=[impact_of(row) for row in found.snapshots],
            public_figures=[public_figures_of(row) for row in found.public_figures],
            reports=[
                s.DonorReport(
                    id=row.pk, file_name=download_name(row.file_name, FileKind(row.kind)), created_at=row.created_at
                )
                for row in found.reports
            ],
            allow_named_sponsorship=found.donor.allow_named_sponsorship,
            sponsorship_cards=[
                s.SponsoredAdult(
                    id=card.pk,
                    display_first_name=card.display_first_name,
                    programme_stage_label=card.programme_stage_label,
                    approved_narrative=card.approved_narrative,
                    published_at=card.published_at,
                )
                for card in found.cards
                if card.published_at is not None
            ],
        )
    )
