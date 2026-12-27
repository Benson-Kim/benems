"""A name is found however it is typed, and ordinary words are no reason to refuse a text."""

from __future__ import annotations

import pytest

from apps.donors.domain.names import holds_code, holds_part_of

pytestmark = pytest.mark.security_authz


@pytest.mark.parametrize(
    ("name", "written"),
    [
        ("Zawadi Ng'ang'a", "Nganga studies nursing."),
        ("Zawadi Ng'ang'a", "Ng\u2019ang\u2019a studies nursing."),
        ("Zawadi Ng\u02bcang\u02bca", "Ng'ang'a's marks rose."),
        ("Zawadi Nganga", "Miss Ng'ang'a studies nursing."),
        ("Zawadi Wang'ombe", "The Wangombe family is proud."),
        ("Zawadi Nyong'o", "NYONGO studies nursing."),
        ("Zawadi Ole-Sankale", "OleSankale studies nursing."),
        ("Zawadi Ole Sankale", "Olesankale studies nursing."),
        ("Zawadi Ole-Sankale", "Sankale studies nursing."),
        ("Zawadi Olesankale", "The Ole Sankale family is proud."),
        ("Zawadi Wathiongo", "The Wa Thiong'o family is proud."),
        ("Zawadi Desouza", "De Souza studies nursing."),
        ("Zawadi Exampl\u00e9", "example studies nursing."),
    ],
)
def test_a_name_is_found_however_its_signs_are_written(name: str, written: str) -> None:
    assert holds_part_of(written, [name], allowed="Zawadi")


@pytest.mark.parametrize(
    ("name", "allowed", "written"),
    [
        ("Ng'ang'a Example", "Ng'ang'a", "Ng'ang'a, or Nganga, studies nursing."),
        ("Zawadi Aman", "Zawadi", "Zawadi wants to be a man\u2019s and a woman's nurse."),
        ("Zawadi Hopewell", "Zawadi", "Zawadi hopes to be a well-known nurse."),
    ],
)
def test_ordinary_words_and_an_allowed_name_are_not_found(name: str, allowed: str, written: str) -> None:
    assert not holds_part_of(written, [name], allowed=allowed)


def test_a_code_is_found_whatever_stands_between_its_parts() -> None:
    assert holds_code("Record kh 2020/0001.", ["KH-2020-0001"])
    assert not holds_code("Joined in 2020.", ["KH-2020-0001"])
