from __future__ import annotations

from apps.platform.services.personal_data import registry

ERASABLE_KINDS_THAT_LEAVE_NOTES = frozenset({"user", "beneficiary"})


def test_every_stored_field_is_classified() -> None:
    assert registry.unclassified(["scholarships"]) == []


def test_every_kind_of_person_whose_erasure_leaves_case_notes_is_named() -> None:
    """Notes on a case are kept for good, so erasing the person they are about leaves text about them behind.
    Whoever adds another kind of person has to weigh that before naming it here."""
    assert frozenset(registry._loaders) <= ERASABLE_KINDS_THAT_LEAVE_NOTES
