"""The counties a figure may name. What staff typed into a record is free text, which could say anything."""

from __future__ import annotations

COUNTIES = (
    "Baringo",
    "Bomet",
    "Bungoma",
    "Busia",
    "Elgeyo-Marakwet",
    "Embu",
    "Garissa",
    "Homa Bay",
    "Isiolo",
    "Kajiado",
    "Kakamega",
    "Kericho",
    "Kiambu",
    "Kilifi",
    "Kirinyaga",
    "Kisii",
    "Kisumu",
    "Kitui",
    "Kwale",
    "Laikipia",
    "Lamu",
    "Machakos",
    "Makueni",
    "Mandera",
    "Marsabit",
    "Meru",
    "Migori",
    "Mombasa",
    "Murang'a",
    "Nairobi",
    "Nakuru",
    "Nandi",
    "Narok",
    "Nyamira",
    "Nyandarua",
    "Nyeri",
    "Samburu",
    "Siaya",
    "Taita-Taveta",
    "Tana River",
    "Tharaka-Nithi",
    "Trans-Nzoia",
    "Turkana",
    "Uasin Gishu",
    "Vihiga",
    "Wajir",
    "West Pokot",
)
OTHER_COUNTY = "Other or not recorded"


def _letters(text: str) -> str:
    return "".join(letter for letter in text.casefold() if letter.isalpha())


_BY_LETTERS = {_letters(name): name for name in COUNTIES} | {"nairobicity": "Nairobi"}


def county_label(written: str) -> str:
    """The county meant, however it was spaced, hyphenated or capitalized."""
    return _BY_LETTERS.get(_letters(written).removesuffix("county"), OTHER_COUNTY)
