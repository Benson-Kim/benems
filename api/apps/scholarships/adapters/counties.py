"""The number each county goes by, from the name someone typed into a record."""

from __future__ import annotations

_NAMES = (
    "Mombasa",
    "Kwale",
    "Kilifi",
    "Tana River",
    "Lamu",
    "Taita Taveta",
    "Garissa",
    "Wajir",
    "Mandera",
    "Marsabit",
    "Isiolo",
    "Meru",
    "Tharaka Nithi",
    "Embu",
    "Kitui",
    "Machakos",
    "Makueni",
    "Nyandarua",
    "Nyeri",
    "Kirinyaga",
    "Murang'a",
    "Kiambu",
    "Turkana",
    "West Pokot",
    "Samburu",
    "Trans Nzoia",
    "Uasin Gishu",
    "Elgeyo Marakwet",
    "Nandi",
    "Baringo",
    "Laikipia",
    "Nakuru",
    "Narok",
    "Kajiado",
    "Kericho",
    "Bomet",
    "Kakamega",
    "Vihiga",
    "Bungoma",
    "Busia",
    "Siaya",
    "Kisumu",
    "Homa Bay",
    "Migori",
    "Kisii",
    "Nyamira",
    "Nairobi",
)


def _letters(name: str) -> str:
    return "".join(letter for letter in name.casefold() if letter.isalpha())


_CODES = {_letters(name): f"{number:03d}" for number, name in enumerate(_NAMES, start=1)}


def county_code(name: str) -> str | None:
    """None for a name that is not a county, which is never guessed at."""
    letters = _letters(name).removesuffix("county").removesuffix("city")
    return _CODES.get(letters)
