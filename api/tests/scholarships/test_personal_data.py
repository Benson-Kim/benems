from __future__ import annotations

from apps.platform.services.personal_data import registry

ERASABLE_KINDS_THAT_LEAVE_NOTES = frozenset({"user"})


def test_every_stored_field_is_classified() -> None:
    assert registry.unclassified(["scholarships"]) == []


def test_no_graduate_can_be_erased_while_notes_about_them_would_stay() -> None:
    """Notes on a case are kept for good, so erasing the graduate it is about would leave text about them behind.
    Whoever makes graduates erasable has to settle that first."""
    assert registry.knows("user")
    assert frozenset(registry._loaders) <= ERASABLE_KINDS_THAT_LEAVE_NOTES
