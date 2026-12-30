from __future__ import annotations

from pathlib import Path

import pytest

from tests.parts import ALONE, Part

API = Path(__file__).resolve().parents[1]
FILES = [path.relative_to(API).as_posix() for path in (API / "tests").rglob("test_*.py")]


@pytest.mark.parametrize("of", [1, 2, 3, 5, 8])
def test_every_file_is_in_exactly_one_part(of: int) -> None:
    shared_out = [file for number in range(1, of + 1) for file in Part(number, of).files(FILES)]
    assert sorted(shared_out) == sorted(FILES)


def test_the_longest_file_has_a_part_of_its_own() -> None:
    assert Part(1, 5).files(FILES) == {ALONE}


@pytest.mark.parametrize("text", ["", "2", "0/5", "6/5", "1/0", "-1/5", "a/b", "1/2/3"])
def test_a_part_that_is_none_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="A part is written as"):
        Part.read(text)
