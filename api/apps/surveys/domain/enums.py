from __future__ import annotations

from enum import StrEnum


class VersionStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    RETIRED = "retired"


class CampaignMode(StrEnum):
    IDENTIFIED = "identified"
    ANONYMOUS = "anonymous"


class CampaignStatus(StrEnum):
    DRAFT = "draft"
    OPEN = "open"
    CLOSED = "closed"


class SurveyAssignmentStatus(StrEnum):
    ASSIGNED = "assigned"
    COMPLETED = "completed"
    # Taken back because the same person already has this survey under a record merged with theirs.
    WITHDRAWN = "withdrawn"
