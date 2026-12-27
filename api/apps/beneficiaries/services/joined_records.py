"""Which records of people turned out to be one person."""

from __future__ import annotations

from collections.abc import Iterator

from apps.beneficiaries.models import Beneficiary


def person_id(beneficiary_id: object) -> str:
    """How a beneficiary is named among the people whom protected figures count."""
    return f"beneficiary:{beneficiary_id}"


def joined_records() -> Iterator[tuple[str, str]]:
    """Run as the system, since whoever prepares figures may not see every record."""
    pairs = Beneficiary.objects.filter(merged_into__isnull=False).values_list("pk", "merged_into")
    return ((person_id(old), person_id(kept)) for old, kept in pairs)
