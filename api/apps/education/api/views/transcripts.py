from __future__ import annotations

import uuid
from typing import Any

from django.http import HttpRequest, JsonResponse

from apps.education.api import schemas as s
from apps.education.api.views.staff_notes import staff_note
from apps.education.models import AcademicPeriod, TranscriptStatus, TranscriptSubmission
from apps.education.services import submissions
from apps.education.services.files import StoredFile
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import disclose, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match

TAG = "transcripts"


def _own_transcript_fields(row: TranscriptSubmission) -> dict[str, Any]:
    return {
        "id": row.id,
        "version": row.version,
        "institution": row.institution,
        "year": row.year,
        "period": AcademicPeriod(row.period),
        "file_name": row.file_name,
        "file_size": row.file_size,
        "file_type": row.file_type,
        "document_id": row.document_id,
        "uploaded_on": row.uploaded_on,
        "status": TranscriptStatus(row.status),
        "return_reason": row.return_reason,
    }


def _transcript(row: TranscriptSubmission) -> s.TranscriptResponse:
    return s.TranscriptResponse(
        **_own_transcript_fields(row), beneficiary_id=row.beneficiary_id, reviewed_by_id=row.reviewed_by_id
    )


def _respond_transcript(row: TranscriptSubmission) -> JsonResponse:
    return versioned_response(_transcript(row), row.version)


@reads(
    Action.TRANSCRIPT_VIEW,
    EndpointSpec(
        "listTranscripts",
        "Transcripts in your schools, newest first.",
        TAG,
        s.TranscriptPage,
        query=s.TranscriptQuery,
        errors=(404,),
    ),
)
def list_transcripts(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.TranscriptQuery)
    page = submissions.list_transcripts(
        current_user(request),
        beneficiary_id=query.beneficiary_id,
        status=query.status,
        cursor=query.cursor,
        limit=query.limit,
    )
    disclose(request, "transcript", [row.pk for row in page.items])
    return respond(s.TranscriptPage(items=[_transcript(row) for row in page.items], next_cursor=page.next_cursor))


def _read(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
    row = submissions.get_transcript(current_user(request), kept_id)
    disclose(request, "transcript", [row.pk])
    return _respond_transcript(row)


@reads(
    Action.TRANSCRIPT_VIEW,
    EndpointSpec("getTranscript", "One transcript.", TAG, s.TranscriptResponse, errors=(404,)),
    etag=True,
)
def get_transcript(request: HttpRequest, transcript_id: uuid.UUID) -> JsonResponse:
    return _read(request, transcript_id)


@writes(
    Action.TRANSCRIPT_REVIEW,
    EndpointSpec(
        "verifyTranscript",
        "Accept a transcript.",
        TAG,
        s.TranscriptResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
)
def verify_transcript(request: HttpRequest, transcript_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    row = submissions.review_transcript(current_user(request), transcript_id, if_match(request))
    return _respond_transcript(row)


@writes(
    Action.TRANSCRIPT_REVIEW,
    EndpointSpec(
        "returnTranscript",
        "Send a transcript back to the graduate with a reason they can read. An accepted one can go back too.",
        TAG,
        s.TranscriptResponse,
        request=s.ReturnToGraduate,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
)
def return_transcript(request: HttpRequest, transcript_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, s.ReturnToGraduate).reason
    row = submissions.review_transcript(current_user(request), transcript_id, if_match(request), return_reason=reason)
    return _respond_transcript(row)


@reads(
    Action.TRANSCRIPT_VIEW,
    EndpointSpec(
        "listTranscriptNotes",
        "Staff remarks about a transcript, newest first. Graduates never see them.",
        TAG,
        s.StaffNotePage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_transcript_notes(request: HttpRequest, transcript_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = submissions.list_transcript_notes(
        current_user(request), transcript_id, cursor=query.cursor, limit=query.limit
    )
    disclose(request, "transcript_note", [row.pk for row in page.items])
    return respond(s.StaffNotePage(items=[staff_note(row) for row in page.items], next_cursor=page.next_cursor))


def _read_note(request: HttpRequest, note_id: uuid.UUID, /, transcript_id: uuid.UUID) -> JsonResponse:
    note = submissions.get_transcript_note(current_user(request), transcript_id, note_id)
    disclose(request, "transcript_note", [note.pk])
    return respond(staff_note(note))


@writes(
    Action.TRANSCRIPT_REVIEW,
    EndpointSpec(
        "addTranscriptNote",
        "Add a staff remark about a transcript.",
        TAG,
        s.StaffNoteResponse,
        status=201,
        request=s.StaffNoteCreate,
        errors=(404, 409),
    ),
    recall=_read_note,
)
def add_transcript_note(request: HttpRequest, transcript_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.StaffNoteCreate).body
    note = submissions.add_transcript_note(current_user(request), transcript_id, body)
    return respond(staff_note(note), 201)


@reads(
    Action.PORTAL_TRANSCRIPT_UPLOAD,
    EndpointSpec(
        "listOwnTranscripts",
        "The signed-in graduate's transcripts, newest first.",
        TAG,
        s.OwnTranscriptPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_own_transcripts(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = submissions.list_own_transcripts(current_user(request), cursor=query.cursor, limit=query.limit)
    disclose(request, "transcript", [row.pk for row in page.items])
    items = [s.OwnTranscriptResponse(**_own_transcript_fields(row)) for row in page.items]
    return respond(s.OwnTranscriptPage(items=items, next_cursor=page.next_cursor))


def _respond_own(row: TranscriptSubmission, status: int = 200) -> JsonResponse:
    return versioned_response(s.OwnTranscriptResponse(**_own_transcript_fields(row)), row.version, status)


def _read_own(request: HttpRequest, transcript_id: uuid.UUID, /) -> JsonResponse:
    row = submissions.get_own_transcript(current_user(request), transcript_id)
    disclose(request, "transcript", [row.pk])
    return _respond_own(row)


@writes(
    Action.PORTAL_TRANSCRIPT_UPLOAD,
    EndpointSpec(
        "submitOwnTranscript",
        "Send a transcript for one period. A returned one can be sent again.",
        TAG,
        s.OwnTranscriptResponse,
        status=201,
        request=s.TranscriptSubmit,
        errors=(404, 409),
    ),
    recall=_read_own,
)
def submit_own_transcript(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.TranscriptSubmit)
    details = submissions.TranscriptDetails(
        institution=body.institution,
        year=body.year,
        period=body.period,
        file=StoredFile(body.file.name, body.file.size, body.file.content_type) if body.file else None,
        document_id=body.document_id,
    )
    return _respond_own(submissions.submit_own_transcript(current_user(request), details), 201)
