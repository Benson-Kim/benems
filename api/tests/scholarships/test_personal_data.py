from __future__ import annotations

from apps.platform.services.personal_data import registry

ERASABLE_KINDS = frozenset({"user", "team_member", "beneficiary", "donor_partner"})
# Each has a key and can be held like a person. No case says anything about one.
NOT_A_PERSON = frozenset({"chat_room", "call_session"})


def test_every_stored_field_is_classified() -> None:
    assert registry.unclassified(["scholarships"]) == []


def test_every_kind_of_person_who_can_be_erased_is_named() -> None:
    """Everything written on a case goes when its graduate is erased, and stays when a colleague is. No case
    refers to a donor, so erasing one changes nothing here. Whoever adds another kind of person has to
    weigh what cases say about them before naming it here."""
    assert frozenset(registry._loaders) - NOT_A_PERSON <= ERASABLE_KINDS
