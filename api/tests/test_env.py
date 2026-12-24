import re
import secrets
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

from config.settings.env import (
    database,
    derived_local_fernet_key,
    derived_local_secret,
    local_database,
    optional_flag,
    optional_int,
    required,
    required_list,
    validated_fernet_keys,
    validated_secret_key,
)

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


def test_database_sets_session_timeouts() -> None:
    options = database("postgres://db.invalid:5432/benems")["default"]["OPTIONS"]
    assert options["connect_timeout"] == 5
    assert options["options"] == (
        "-c statement_timeout=15000 -c lock_timeout=5000 -c idle_in_transaction_session_timeout=10000"
    )


def test_database_keeps_explicit_options() -> None:
    url = "postgres://db.invalid:5432/benems?connect_timeout=2&options=-c%20statement_timeout%3D500"
    options = database(url)["default"]["OPTIONS"]
    assert int(options["connect_timeout"]) == 2
    assert "statement_timeout=500" in options["options"]
    assert "statement_timeout=15000" not in options["options"]
    assert "lock_timeout=5000" in options["options"]


def test_the_address_given_for_migrations_keeps_the_longer_limits() -> None:
    readme = (Path(__file__).parents[2] / "infra" / "README.md").read_text(encoding="utf-8")
    ending = re.search(r"`(\?options=\S+)`", readme)
    assert ending is not None
    options = database(f"postgres://db.invalid:5432/benems{ending[1]}")["default"]["OPTIONS"]["options"]
    assert options == ("-c statement_timeout=900000 -c idle_in_transaction_session_timeout=60000 -c lock_timeout=5000")


def test_database_adds_no_options_to_the_test_engine() -> None:
    assert "options" not in database("sqlite:///benems.sqlite3")["default"].get("OPTIONS", {})


def test_validated_secret_key_accepts_a_long_random_value(monkeypatch: pytest.MonkeyPatch) -> None:
    value = secrets.token_urlsafe(48)
    monkeypatch.setenv(NAME, value)
    assert validated_secret_key(NAME) == value


@pytest.mark.parametrize(
    "raw",
    ["", "verify", "Verify", " changeme ", "test-only", "local-development-only", "SECRET", "x" * 49, "ab" * 40],
)
def test_validated_secret_key_refuses_weak_values(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv(NAME, raw)
    with pytest.raises(ImproperlyConfigured, match=NAME):
        validated_secret_key(NAME)


def test_validated_fernet_keys_splits_rotation_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = [Fernet.generate_key().decode("ascii") for _ in range(3)]
    monkeypatch.setenv(NAME, " , ".join(keys) + ",")
    assert validated_fernet_keys(NAME) == keys


@pytest.mark.parametrize("raw", ["", " , ", "verify", "changeme", "not-base64!", "a" * 44])
def test_validated_fernet_keys_refuses_invalid_values(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv(NAME, raw)
    with pytest.raises(ImproperlyConfigured, match=NAME):
        validated_fernet_keys(NAME)


def test_validated_fernet_keys_refuses_one_bad_key_among_good(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(NAME, f"{Fernet.generate_key().decode('ascii')},verify")
    with pytest.raises(ImproperlyConfigured, match="key 2"):
        validated_fernet_keys(NAME)


def test_optional_int(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(NAME, raising=False)
    assert optional_int(NAME, 3) == 3
    monkeypatch.setenv(NAME, " 2 ")
    assert optional_int(NAME, 0) == 2


@pytest.mark.parametrize("raw", ["-1", "two", "1.5"])
def test_optional_int_refuses_bad_values(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv(NAME, raw)
    with pytest.raises(ImproperlyConfigured, match=NAME):
        optional_int(NAME, 0)


def test_derived_local_keys_are_valid_and_distinct() -> None:
    Fernet(derived_local_fernet_key("test").encode("ascii"))
    assert derived_local_fernet_key("test") != derived_local_fernet_key("local")
    secret = derived_local_secret("test")
    assert len(secret) >= 50
    assert len(set(secret)) >= 5


@pytest.mark.parametrize("purpose", ["local", "test"])
def test_production_validators_refuse_the_public_development_keys(
    monkeypatch: pytest.MonkeyPatch, purpose: str
) -> None:
    monkeypatch.setenv(NAME, derived_local_secret(purpose))
    with pytest.raises(ImproperlyConfigured, match="public development key"):
        validated_secret_key(NAME)
    monkeypatch.setenv(NAME, f"{Fernet.generate_key().decode()},{derived_local_fernet_key(purpose)}")
    with pytest.raises(ImproperlyConfigured, match="key 2 is a public development key"):
        validated_fernet_keys(NAME)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://postgres@localhost:5432/benems",
        "postgresql://postgres@127.0.0.1/benems",
        "sqlite:///db.sqlite3",
        "",
    ],
)
def test_local_settings_accept_a_database_on_this_machine(url: str) -> None:
    local_database(url)


def test_local_settings_refuse_a_remote_database() -> None:
    with pytest.raises(ImproperlyConfigured, match="non-local DATABASE_URL"):
        local_database("postgresql://app@db.internal.example:5432/benems")


@pytest.mark.parametrize(("raw", "value"), [("", False), ("true", True), (" TRUE ", True), ("false", False)])
def test_optional_flag_reads_true_and_false(monkeypatch: pytest.MonkeyPatch, raw: str, value: bool) -> None:
    monkeypatch.setenv(NAME, raw)
    assert optional_flag(NAME) is value


def test_optional_flag_refuses_anything_else(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(NAME, "yes")
    with pytest.raises(ImproperlyConfigured, match=NAME):
        optional_flag(NAME)
