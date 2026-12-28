"""Everything a donor's own people see, read as them. The database leaves out the same rows by itself."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.donors.models import (
    ApprovedSponsorshipCard,
    DonorFundedProgrammeLink,
    DonorImpactSnapshot,
    DonorPartner,
)
from apps.donors.services.access import own_donor
from apps.donors.services.partners import funded_by
from apps.donors.services.sponsorship import readable_cards
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.publications.models import PublicationSnapshot
from apps.publications.services.snapshots import current_figures
from apps.schools.services.access import acting_as

MAX_LISTED = 100


@dataclass(frozen=True, slots=True)
class Overview:
    donor: DonorPartner
    programmes: list[DonorFundedProgrammeLink]
    snapshots: list[DonorImpactSnapshot]
    public_figures: list[PublicationSnapshot]
    reports: list[Document]
    cards: list[ApprovedSponsorshipCard]


def overview(user: AppUser, *, now: datetime) -> Overview:
    with acting_as(user):
        donor = own_donor(user, now)
        reports = Document.objects.filter(
            purpose=Purpose.DONOR_REPORT,
            scope_type=ScopeType.DONOR_PARTNER.value,
            scope_id=donor.pk,
            subject_id__isnull=True,
            status=Document.Status.AVAILABLE,
        )
        snapshots = DonorImpactSnapshot.objects.filter(
            donor_partner=donor.pk, status=DonorImpactSnapshot.Status.PUBLISHED
        )
        cards = ApprovedSponsorshipCard.objects.filter(readable_cards(), donor_partner=donor.pk)
        return Overview(
            donor=donor,
            programmes=funded_by(donor.pk),
            snapshots=list(snapshots.order_by("-published_at", "pk")[:MAX_LISTED]),
            public_figures=current_figures(),
            reports=list(reports.order_by("-created_at", "pk")[:MAX_LISTED]),
            cards=list(cards.order_by("-published_at", "pk")[:MAX_LISTED]) if donor.allow_named_sponsorship else [],
        )
