"""Stand-ins for the apps that own records: one kind of record files can belong to, one set of rows to export
and one group of people to count."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from django.test import Client

from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.documents.services.subjects import SubjectScope, register_subject, unregister_subject
from apps.exports.domain.datasets import (
    Column,
    Reach,
    Row,
    RowScope,
    Sensitivity,
    register_dataset,
    unregister_dataset,
)
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import ScopeType
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.publications.domain.figures import Breakdown
from apps.publications.domain.sources import Person, register_source, unregister_source
from tests.conftest import post

ORGANIZATION = RowScope(ScopeType.ORGANIZATION)
RECORD_PURPOSES = set(Purpose) - {Purpose.SUPPORT_CASE}


@dataclass
class Records:
    """Record scopes by record id."""

    scopes: dict[uuid.UUID, SubjectScope] = field(default_factory=dict)

    def add(self, scope_type: ScopeType, scope_id: uuid.UUID | None) -> uuid.UUID:
        record_id = uuid.uuid4()
        self.scopes[record_id] = SubjectScope(scope_type, scope_id)
        return record_id


@contextmanager
def records() -> Iterator[Records]:
    known = Records()
    register_subject("test_record", known.scopes.get, RECORD_PURPOSES)
    try:
        yield known
    finally:
        unregister_subject("test_record")


@dataclass
class People:
    """A dataset of people whose rows a test sets directly."""

    found: list[Row] = field(default_factory=list)
    key: str = "test-people"
    label: str = "People"
    row_scope: str = "Everyone in reach"
    columns: tuple[Column, ...] = (
        Column("name", "Name", Sensitivity.PERSONAL),
        Column("balance", "Balance", Sensitivity.PERSONAL),
        Column("health", "Health", Sensitivity.SENSITIVE),
        Column("concern", "Concern", Sensitivity.SAFEGUARDING),
    )
    withheld: tuple[str, ...] = ("Contact details",)
    read_action: Action = Action.EXPORT_REQUEST
    row_sensitivity: Sensitivity = Sensitivity.PERSONAL
    reaches: list[Reach] = field(default_factory=list)

    def rows(self, reach: Reach) -> Iterable[Row]:
        self.reaches.append(reach)
        return iter(self.found)

    def fill(self, count: int, scope: RowScope = ORGANIZATION, prefix: str = "Person") -> None:
        self.found += [
            Row(scope, (f"{prefix} {n}", n, "well", "none"), frozenset({f"{prefix}:{n}"})) for n in range(count)
        ]


@contextmanager
def people() -> Iterator[People]:
    dataset = People()
    register_dataset(dataset)
    try:
        yield dataset
    finally:
        unregister_dataset(dataset.key)


@dataclass
class Graduates:
    groups: dict[str, tuple[str, ...]] = field(default_factory=dict)
    key: str = "test-graduates"
    title: str = "Graduates"
    coverage: str = "Everyone who completed the programme"
    definition_version: str = "1"
    breakdowns: tuple[Breakdown, ...] = (Breakdown("year", "By year", "Year of completion"),)

    def people(self) -> Iterable[Person]:
        return [Person(person, groups) for person, groups in self.groups.items()]

    def set(self, **sizes: int) -> None:
        self.groups = {f"{label}:{n}": (label,) for label, size in sizes.items() for n in range(size)}


@contextmanager
def graduates() -> Iterator[Graduates]:
    source = Graduates()
    register_source(source)
    try:
        yield source
    finally:
        unregister_source(source.key)


def send(client: Client, document_id: object, content: bytes, **extra: Any) -> Any:
    return client.put(
        f"/api/v1/documents/{document_id}/content", content, content_type="application/octet-stream", **extra
    )


def register(client: Client, **fields: object) -> Any:
    body = {"purpose": "report_card", "file_name": "Report.pdf", "scope_type": "ORGANIZATION", **fields}
    return post(client, "/api/v1/documents", body)


def stored_document(document_id: uuid.UUID | str) -> Document:
    with rls_transaction(SYSTEM_CONTEXT):
        return Document.objects.get(pk=document_id)
