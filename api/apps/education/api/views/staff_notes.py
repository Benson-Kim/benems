from __future__ import annotations

from apps.education.api import schemas as s
from apps.education.models import SurveyStaffNote, TranscriptStaffNote


def staff_note(row: SurveyStaffNote | TranscriptStaffNote) -> s.StaffNoteResponse:
    return s.StaffNoteResponse(
        id=row.id,
        body=row.body,
        author_id=row.author_id,
        author_name=row.author.display_name,
        created_at=row.created_at,
    )
