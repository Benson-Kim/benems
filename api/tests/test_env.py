import pytest
from django.core.exceptions import ImproperlyConfigured

from config.settings.env import database, required, required_list

NAME = "BENEMS_VERIFY_SAMPLE"


def test_required_returns_the_trimmed_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(NAME, "  value  ")
    assert required(NAME) == "value"


def test_required_refuses_a_missing_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(NAME, raising=False)
    with pytest.raises(ImproperlyConfigured, match=NAME):
        required(NAME)


@pytest.mark.parametrize("raw", ["", "   "])
def test_required_refuses_a_blank_value(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv(NAME, raw)
    with pytest.raises(ImproperlyConfigured, match=NAME):
        required(NAME)


def test_required_list_splits_and_drops_blanks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(NAME, " a.invalid , ,b.invalid,")
    assert required_list(NAME) == ["a.invalid", "b.invalid"]


def test_required_list_refuses_separators_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(NAME, " , ,")
    with pytest.raises(ImproperlyConfigured, match=NAME):
        required_list(NAME)


@pytest.mark.parametrize("url", [None, "", "   "])
def test_database_is_empty_without_a_url(url: str | None) -> None:
    assert database(url) == {}


def test_database_parses_a_url_with_pooling_and_health_checks() -> None:
    default = database("postgres://db.invalid:5432/benems")["default"]
    assert default["ENGINE"] == "django.db.backends.postgresql"
    assert default["NAME"] == "benems"
    assert default["CONN_MAX_AGE"] == 60
    assert default["CONN_HEALTH_CHECKS"] is True
