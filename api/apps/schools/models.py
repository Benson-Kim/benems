from __future__ import annotations

from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower, Trim, Upper

from apps.identity.models import ScopeNode
from apps.platform.records import ArchivableRecord, archive_state_is_consistent


class SchoolCategory(models.TextChoices):
    NATIONAL = "National", "National"
    EXTRA_COUNTY = "Extra-County", "Extra-County"
    COUNTY = "County", "County"
    SUB_COUNTY = "Sub-County", "Sub-County"
    COLLEGE = "College", "College"


class School(ArchivableRecord):
    """A school or college. Its key is also the key of its registered scope, so a grant's scope_id can be
    compared with any school_id column directly."""

    scope = models.OneToOneField(ScopeNode, on_delete=models.PROTECT, related_name="school")
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=128)
    county = models.CharField(max_length=64, blank=True)
    category = models.CharField(max_length=16, choices=SchoolCategory.choices)
    school_type = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(scope=F("id")), name="schools_school_key_is_scope_key"),
            models.CheckConstraint(condition=Q(version__gte=1), name="schools_school_version_positive"),
            models.CheckConstraint(
                condition=~Q(code="") & Q(code=Upper(Trim("code"))), name="schools_school_code_normalized"
            ),
            models.CheckConstraint(
                condition=~Q(name="") & Q(name=Trim("name")), name="schools_school_name_present_and_trimmed"
            ),
            models.CheckConstraint(
                condition=Q(category__in=["National", "Extra-County", "County", "Sub-County", "College"]),
                name="schools_school_known_category",
            ),
            archive_state_is_consistent("schools_school_archive_consistent"),
            models.UniqueConstraint("code", name="schools_school_unique_code"),
            models.UniqueConstraint(Lower("name"), name="schools_school_unique_name"),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.name}"
