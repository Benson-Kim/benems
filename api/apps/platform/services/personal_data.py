"""Which stored fields hold personal data, and what erasing a person does to each.

Every app declares its models in a ``personal_data`` module. Erasure refuses to start while any
installed model has a field nobody has classified, so a new column cannot be forgotten.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from django.apps import apps
from django.db import models
from django.db.models.functions import Cast

ERASED_TEXT = "[erased]"
# Declares rows for a person of any kind, for stores that mention people only by identifier.
ANY_KIND = "*"

_FREE_FORM_FIELDS = (
    models.CharField,
    models.TextField,
    models.JSONField,
    models.BinaryField,
    models.FileField,
    models.DateField,
    models.GenericIPAddressField,
)


@dataclass(frozen=True, slots=True)
class Subject:
    kind: str
    subject_id: uuid.UUID
    # Strings that name exactly this person, such as an email address or the id of a conversation with them.
    # Never a plain name, which would match other people's records.
    identifiers: frozenset[str] = frozenset()
    # Other records of the same person, such as duplicates merged into this one. They are erased with it, and a
    # legal hold on any of them stops the erasure.
    merged: frozenset[uuid.UUID] = frozenset()
    # Ids of records that are only about this person, such as an invitation sent to them. They are noted with an
    # erasure, since a backup may hold one without saying whose it is.
    records: frozenset[uuid.UUID] = frozenset()

    def every_id(self) -> list[uuid.UUID]:
        """In one fixed order, which is the order to lock them in."""
        return sorted({self.subject_id, *self.merged})

    def for_each_id(self) -> list[Subject]:
        """The same person once under each of their ids, in the order to lock them in."""
        return [replace(self, subject_id=one) for one in self.every_id()]

    def spelled_ids(self) -> list[str]:
        """Both spellings of each id, which is too long to occur inside anything else."""
        return [text for one in (self.subject_id, *sorted(self.records)) for text in (str(one), one.hex)]


def erased_if_set(name: str) -> Callable[[Any], str]:
    """Keeps an empty field empty, so records without a note do not gain one."""
    return lambda record: ERASED_TEXT if getattr(record, name) else ""


Rows = Callable[[Subject], models.QuerySet[Any]]
# Finds the identifiers that records about a person hold.
IdentifiersIn = Callable[[frozenset[uuid.UUID]], frozenset[str]]
# Finds the ids of one kind that belong to whoever signs in with an account.
IdsOfAccount = Callable[[uuid.UUID], frozenset[uuid.UUID]]


@dataclass(frozen=True, slots=True)
class PersonalData:
    """``rows`` finds a person's records by kind of person. ``erase`` maps a field to its replacement, a
    value or a function of the record. ``erase_for`` does the same for one kind of person, where a record says
    less about them, such as somebody else's record that links to them. ``keep`` maps a field to the reason it
    stays. ``erase_with`` does the erasing itself and returns how many records it covered, for records that hold
    more than their own row, such as a stored file."""

    model: str
    rows: Mapping[str, Rows] = field(default_factory=dict)
    erase: Mapping[str, Any] = field(default_factory=dict)
    erase_for: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    keep: Mapping[str, str] = field(default_factory=dict)
    delete_rows: bool = False
    erase_with: Callable[[Subject], int] | None = None

    def __post_init__(self) -> None:
        if (self.erase or self.delete_rows) and not self.rows:
            raise ValueError(f"{self.model} erases fields but never says whose rows they are.")


class PersonalDataRegistry:
    def __init__(self) -> None:
        self._declared: dict[str, PersonalData] = {}
        self._loaders: dict[str, Callable[[uuid.UUID], Subject | None]] = {}
        self._identifiers_in: dict[str, IdentifiersIn] = {}
        self._ids_of_account: dict[str, IdsOfAccount] = {}

    def declare(self, *declarations: PersonalData) -> None:
        for item in declarations:
            if item.model in self._declared:
                raise ValueError(f"{item.model} is declared twice.")
            self._declared[item.model] = item

    def subject_kind(
        self,
        kind: str,
        load: Callable[[uuid.UUID], Subject | None],
        identifiers_in: IdentifiersIn | None = None,
        ids_of_account: IdsOfAccount | None = None,
    ) -> None:
        """Without ``ids_of_account`` the kind's ids are those of the accounts themselves."""
        self._loaders[kind] = load
        if identifiers_in is not None:
            self._identifiers_in[kind] = identifiers_in
        if ids_of_account is not None:
            self._ids_of_account[kind] = ids_of_account

    def load_subject(self, kind: str, subject_id: uuid.UUID) -> Subject | None:
        loader = self._loaders.get(kind)
        return loader(subject_id) if loader else None

    def recognise(self, kind: str, subject_id: uuid.UUID, records: frozenset[uuid.UUID]) -> Subject:
        """Someone whose own record is missing, as far as the records about them tell who they are."""
        find = self._identifiers_in.get(kind)
        return Subject(kind, subject_id, find(records) if find else frozenset(), records=records)

    def knows(self, kind: str) -> bool:
        return kind in self._loaders

    def ids_of_account(self, kind: str, account_id: uuid.UUID) -> frozenset[uuid.UUID]:
        find = self._ids_of_account.get(kind)
        return find(account_id) if find else frozenset({account_id})

    def own_ids(self, account_id: uuid.UUID) -> dict[str, frozenset[uuid.UUID]]:
        """Every id under which the holder of an account is a subject, by kind."""
        return {kind: self.ids_of_account(kind, account_id) for kind in sorted(self._loaders)}

    def unclassified(self, app_labels: Iterable[str] | None = None) -> list[str]:
        """Free-form fields no declaration mentions, as app.Model.field."""
        chosen = set(app_labels) if app_labels is not None else None
        missing = []
        for model in apps.get_models():
            if chosen is not None and model._meta.app_label not in chosen:
                continue
            item = self._declared.get(model._meta.label)
            if item is not None and item.delete_rows:
                continue
            known = {*item.erase, *item.keep} if item else set()
            missing += [
                f"{model._meta.label}.{column.name}"
                for column in model._meta.local_fields
                if isinstance(column, _FREE_FORM_FIELDS)
                and not isinstance(column, models.DateTimeField)
                and not column.choices
                and column.name not in known
            ]
        return sorted(missing)

    def rows_of(self, model: type[models.Model], subject: Subject) -> models.QuerySet[Any]:
        """The records of one model that are about this person."""
        rows = self._declared[model._meta.label].rows
        find = rows.get(subject.kind) or rows.get(ANY_KIND)
        return find(subject) if find else model._default_manager.none()

    def erase(self, subject: Subject) -> dict[str, int]:
        """Apply every declaration to this person; returns how many records each one covered."""
        counts: dict[str, int] = {}
        for label, item in sorted(self._declared.items()):
            if item.erase_with is not None:
                counts[label] = item.erase_with(subject)
                continue
            find = item.rows.get(subject.kind) or item.rows.get(ANY_KIND)
            if find is None:
                continue
            rows = find(subject)
            if item.delete_rows:
                counts[label] = rows.count()
                rows.delete()
                continue
            count = 0
            replacements = item.erase_for.get(subject.kind, item.erase)
            for record in rows.select_for_update(of=("self",)):
                for name, value in replacements.items():
                    setattr(record, name, value(record) if callable(value) else value)
                record.save(update_fields=list(replacements))
                count += 1
            counts[label] = count
        return counts


registry = PersonalDataRegistry()


# What may stand next to an identifier inside a longer one, such as "mary.john@..." around "john@...".
_JOINS = r"\w.%+@-"
# JSON writes a line break or a tab as a backslash and a letter, which is no part of the word after it.
_ESCAPED = r"(?<=\\[bfnrt])|(?<=\\u[0-9a-fA-F]{4})"


def _whole(identifier: str) -> str:
    """Matches the identifier only where it stands alone. A full stop after it may end the sentence."""
    return rf"(?:(?<![{_JOINS}])|{_ESCAPED}){re.escape(identifier)}(?![\w%+@-]|\.\w)"


def mentioning(model: type[models.Model], *fields: str) -> Rows:
    """Rows whose text or JSON names the person by one of their identifiers."""

    def find(subject: Subject) -> models.QuerySet[Any]:
        casts = {f"_text_{name}": Cast(name, models.TextField()) for name in fields}
        match = models.Q(pk__in=[])
        for alias in casts:
            for record_id in subject.spelled_ids():
                match |= models.Q(**{f"{alias}__icontains": record_id})
            for identifier in subject.identifiers:
                match |= models.Q(**{f"{alias}__iregex": _whole(identifier)})
        matched = model._default_manager.annotate(**casts).filter(match).values("pk")
        return model._default_manager.filter(pk__in=matched).order_by("pk")

    return find
