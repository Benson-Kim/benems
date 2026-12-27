from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponseBase, JsonResponse
from django.utils import timezone

from apps.documents.api import schemas as s
from apps.documents.domain.errors import UnsupportedFileError
from apps.documents.domain.filenames import download_name
from apps.documents.domain.kinds import KIND_RULES, FileKind, Refusal
from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.documents.services import downloads, uploads
from apps.documents.services.access import Place, find_document, list_documents
from apps.filestore.responses import attachment
from apps.filestore.storage import object_storage
from apps.identity.api.decorators import current_user, idempotent_endpoint, rate_limited, require_authenticated
from apps.identity.api.endpoints import disclose
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.api.views.common import requester_key
from apps.identity.domain.roles import ScopeType
from apps.identity.services.sessions import session_key_hash
from apps.platform.domain.errors import AuthRequiredError

TAG = "Documents"
REGISTRATIONS_PER_HOUR = 120
# Leaves room for repeated attempts at each registered file, but not for filling the store with abandoned ones.
UPLOADS_PER_HOUR = 240
HOUR = 3600
UPLOAD_MEDIA = "application/octet-stream"


def _session_hash(request: HttpRequest) -> str:
    """A token is tied to this session, so a request without one gets none and can use none."""
    if not request.session.session_key:
        raise AuthRequiredError
    return session_key_hash(request.session.session_key)


def _document(document: Document) -> s.DocumentResponse:
    return s.DocumentResponse(
        id=document.id,
        purpose=Purpose(document.purpose),
        file_name=document.file_name,
        status=s.DocumentStatus(document.status),
        refusal=Refusal(document.refusal) if document.refusal else None,
        kind=FileKind(document.kind) if document.kind else None,
        size=document.clean_size,
        subject_type=document.subject_type,
        subject_id=document.subject_id,
        scope_type=ScopeType(document.scope_type),
        scope_id=document.scope_id,
        created_by_id=document.created_by_id,
        created_at=document.created_at,
        available_at=document.available_at,
    )


def _place(body: s.DocumentCreate | s.DocumentQuery) -> Place:
    return Place(
        purpose=body.purpose,
        scope_type=body.scope_type,
        scope_id=body.scope_id,
        subject_type=body.subject_type,
        subject_id=body.subject_id,
    )


@endpoint(
    EndpointSpec(
        "listDocuments",
        "List the files of one record or scope",
        TAG,
        s.DocumentList,
        query=s.DocumentQuery,
        errors=(403, 404),
    )
)
@require_authenticated
def index(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.DocumentQuery)
    page = list_documents(
        current_user(request), _place(query), now=timezone.now(), cursor=query.cursor, limit=query.limit
    )
    return respond(s.DocumentList(items=[_document(item) for item in page.items], next_cursor=page.next_cursor))


def _recall(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
    document, _decision = find_document(current_user(request), kept_id, timezone.now())
    disclose(request, "document", [document.pk])
    return respond(_document(document))


@endpoint(
    EndpointSpec(
        "createDocument",
        "Register a file before sending its content",
        TAG,
        s.DocumentResponse,
        status=201,
        request=s.DocumentCreate,
        errors=(404, 409, 428),
    )
)
@require_authenticated
@rate_limited("document-register", REGISTRATIONS_PER_HOUR, HOUR, requester_key)
@idempotent_endpoint(recall=_recall)
def create(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.DocumentCreate)
    document = uploads.register_document(current_user(request), _place(body), body.file_name)
    return respond(_document(document), status=201)


@endpoint(EndpointSpec("getDocument", "One file and the state of its check", TAG, s.DocumentResponse, errors=(404,)))
@require_authenticated
def detail(request: HttpRequest, document_id: uuid.UUID) -> JsonResponse:
    document, _ = find_document(current_user(request), document_id, timezone.now())
    return respond(_document(document))


@endpoint(
    EndpointSpec(
        "uploadDocumentContent",
        "Send the file's bytes; they are checked before anyone can open the file",
        TAG,
        s.DocumentResponse,
        status=202,
        request_media=UPLOAD_MEDIA,
        errors=(404, 409, 411, 413, 415, 503),
    )
)
@require_authenticated
@rate_limited("document-upload", UPLOADS_PER_HOUR, HOUR, requester_key)
def upload(request: HttpRequest, document_id: uuid.UUID) -> JsonResponse:
    size = uploads.declared_size(request.META.get("CONTENT_LENGTH") or "")
    if request.content_type != UPLOAD_MEDIA:
        raise UnsupportedFileError(f"Send the file as {UPLOAD_MEDIA}.")
    document = uploads.receive_file(current_user(request), document_id, request, size)
    return respond(_document(document), status=202)


@endpoint(
    EndpointSpec(
        "createDownloadToken",
        "Get a token that opens the file once, in this session, within a minute",
        TAG,
        s.DownloadTokenResponse,
        status=201,
        request=EmptyRequest,
        errors=(404, 409, 429),
    )
)
@require_authenticated
def create_download_token(request: HttpRequest, document_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    issued = downloads.issue_token(current_user(request), _session_hash(request), document_id)
    return respond(s.DownloadTokenResponse(token=issued.token, expires_at=issued.expires_at), status=201)


@endpoint(
    EndpointSpec(
        "downloadDocument",
        "Open the file with a download token",
        TAG,
        None,
        request=s.DownloadRequest,
        response_media=tuple(sorted(rule.mime for rule in KIND_RULES.values())),
        errors=(428, 429),
    )
)
@require_authenticated
def download(request: HttpRequest, document_id: uuid.UUID) -> HttpResponseBase:
    body = parse_body(request, s.DownloadRequest)
    reader = current_user(request)
    document = downloads.redeem_token(reader, _session_hash(request), document_id, body.token)
    kind = FileKind(document.kind)
    return attachment(
        object_storage(),
        document.output_key,
        file_name=download_name(document.file_name, kind),
        content_type=KIND_RULES[kind].mime,
        size=document.clean_size or 0,
        last_check=lambda: downloads.require_still_open(reader, document),
    )
