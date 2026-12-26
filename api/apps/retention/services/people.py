"""Finding every record of one person, and locking them all."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import replace

from apps.platform.services.personal_data import Subject, registry
from apps.retention.services.locks import lock_subject

MERGED = "merged_id"
RECORD = "record_id"


def same_person(subject_kind: str, subject_id: uuid.UUID, recorded: Iterable[Mapping[str, str]] = ()) -> Subject:
    """With the merged records and the records about them that the database knows, and those ``recorded`` with an
    erasure, which a backup may lack or not connect to them."""
    recorded = list(recorded)
    merged = frozenset(uuid.UUID(item[MERGED]) for item in recorded if MERGED in item)
    records = frozenset(uuid.UUID(item[RECORD]) for item in recorded if RECORD in item)
    subject = registry.load_subject(subject_kind, subject_id) or registry.recognise(subject_kind, subject_id, records)
    return replace(subject, merged=subject.merged | merged, records=subject.records | records)


def lock_records(subject: Subject) -> None:
    for one in subject.every_id():
        lock_subject(subject.kind, one)


def lock_person(subject_kind: str, subject_id: uuid.UUID) -> Subject:
    """Joining two records takes these locks too, so one joined while this waited is loaded and locked as well."""
    subject = same_person(subject_kind, subject_id)
    while True:
        lock_records(subject)
        current = same_person(subject_kind, subject_id)
        if current.every_id() == subject.every_id():
            return current
        subject = current
