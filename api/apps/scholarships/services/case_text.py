"""What people write about a case, sealed under the graduate's own key.

The database refuses every change to a finished case and to its history, so destroying that key is the only way
to erase what they say about someone. It also refuses text here that is not sealed.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from django.db.models import Model

from apps.beneficiaries.services.sealed_text import SUBJECT_KIND, seal_text
from apps.platform.services.personal_data import ERASED_TEXT
from apps.retention.services.subject_keys import SubjectTextSealer
from apps.scholarships.models import (
    ApplicationChecklistItem,
    AwardTransition,
    EligibilityContestRequest,
    EligibilityEvaluation,
    ReviewAssignment,
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipConflict,
    ScholarshipDecision,
    ScholarshipReview,
    ScholarshipRevision,
)

SEALED_TEXT: Mapping[type[Model], tuple[str, ...]] = {
    ScholarshipApplication: ("course_label", "withdrawal_reason", "provenance_ref"),
    ScholarshipRevision: ("course_label_snapshot", "summary"),
    ApplicationChecklistItem: ("evidence_ref",),
    ScholarshipConflict: ("reason",),
    ReviewAssignment: ("conflict_reason", "removal_reason"),
    ScholarshipReview: ("rationale",),
    ScholarshipDecision: ("reason", "provenance_ref"),
    ScholarshipAward: ("conditions",),
    AwardTransition: ("reason",),
    EligibilityEvaluation: ("sealed_details",),
    EligibilityContestRequest: ("sealed_reasons", "sealed_applicant_statement", "sealed_resolution_note"),
}
_sealer = SubjectTextSealer()


def seal(app: ScholarshipApplication, text: str) -> str:
    return seal_text(app.beneficiary_id, text)


def seal_codes(graduate_id: uuid.UUID, codes: Mapping[str, Any], *, room: int) -> str:
    """Filled up to ``room`` characters, or the next multiple of it. A sealed text is as long as what it says, so its
    length would otherwise still tell something about the codes once nobody can read them."""
    padding = " " * (-len(json.dumps({**codes, "padding": ""})) % room)
    return seal_text(graduate_id, json.dumps({**codes, "padding": padding}))


def read_codes(revealed: str) -> dict[str, Any] | None:
    """The codes in a text that ``reveal`` opened, or None once the person was erased."""
    if revealed == ERASED_TEXT:
        return None
    found: dict[str, Any] = json.loads(revealed)
    return found


def read_sealed_codes(sealed: Sequence[tuple[uuid.UUID, str]]) -> list[dict[str, Any] | None]:
    """The codes in each (person, token) in turn, or None for someone who was erased."""
    return [None if text is None else json.loads(text) for text in _sealer.unseal_each(SUBJECT_KIND, sealed)]


def reseal(app: ScholarshipApplication, stored: str, text: str) -> str:
    """``stored`` itself when it already says this. Sealing a text twice gives two different values, and the rules
    tell whether a case changed by comparing the stored ones."""
    if stored and _sealer.unseal(SUBJECT_KIND, app.beneficiary_id, stored) == text.strip():
        return stored
    return seal(app, text)


def reveal(rows: Iterable[tuple[uuid.UUID, Model | None]]) -> None:
    """Make each graduate's rows, about to be returned, say what was written. Never save them afterwards."""
    distinct = {id(row): (graduate_id, row) for graduate_id, row in rows if row is not None}
    sealed = [
        (graduate_id, row, field)
        for graduate_id, row in distinct.values()
        for field in SEALED_TEXT[type(row)]
        if getattr(row, field)
    ]
    texts = _sealer.unseal_each(SUBJECT_KIND, [(who, getattr(row, field)) for who, row, field in sealed])
    for (_, row, field), text in zip(sealed, texts, strict=True):
        setattr(row, field, ERASED_TEXT if text is None else text)


def reveal_case(app: ScholarshipApplication, *rows: Iterable[Model | None]) -> None:
    reveal((app.beneficiary_id, row) for group in ([app], *rows) for row in group)
