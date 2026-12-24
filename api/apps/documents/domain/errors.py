from __future__ import annotations

from apps.platform.domain.errors import ConflictError, DomainError, PermissionDeniedError


class LengthRequiredError(DomainError):
    status_code = 411
    code = "length_required"
    default_message = "Send the file with its size in the Content-Length header."


class FileTooLargeError(DomainError):
    status_code = 413
    code = "file_too_large"
    default_message = "The file is too large. The limit is 20 MB."


class UnsupportedFileError(DomainError):
    status_code = 415
    code = "unsupported_file"
    default_message = "Only PDF, JPEG, PNG and WebP files are accepted."


class IncompleteUploadError(DomainError):
    status_code = 400
    code = "incomplete_upload"
    default_message = "The file did not arrive completely. Try again."


class UploadConflictError(ConflictError):
    code = "upload_not_expected"
    default_message = "This document already has a file, or another upload is running."


class DownloadRefusedError(PermissionDeniedError):
    """The one answer for every token that cannot be used, so a caller learns nothing about why."""

    code = "download_refused"
    default_message = "This download is no longer available. Start it again."
