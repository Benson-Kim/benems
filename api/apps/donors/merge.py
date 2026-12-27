from __future__ import annotations

from apps.beneficiaries.models import Beneficiary, BeneficiarySponsorshipConsent
from apps.donors.models import ApprovedSponsorshipCard
from apps.donors.services.sponsorship import live_consent
from apps.platform.domain.errors import ConflictError


def require_no_open_sponsorship(source: Beneficiary, target: Beneficiary) -> None:
    """Consent belongs to one record and is never carried to another, so it ends before records are joined. The
    answers already ended stay where they were given."""
    answered = BeneficiarySponsorshipConsent.objects.filter(beneficiary=source)
    donors = answered.order_by().values_list("donor_partner", flat=True).distinct()
    if any(live_consent(source.pk, donor_id) for donor_id in donors) or (
        ApprovedSponsorshipCard.objects.filter(beneficiary=source, revoked_at__isnull=True).exists()
    ):
        raise ConflictError("The duplicate has a named sponsorship. End it before the records are joined.")
