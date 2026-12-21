import importlib
import sys
from collections.abc import Iterator
from types import ModuleType

import pytest
from django.core.exceptions import ImproperlyConfigured

MODULE = "config.settings.production"
CONTRACT = {
    "ENVIRONMENT_NAME": "verify",
    "DJANGO_SECRET_KEY": "verify",
    "MFA_ENCRYPTION_KEY": "verify",
    "ALLOWED_HOSTS": "app.invalid",
    "CSRF_TRUSTED_ORIGINS": "https://app.invalid",
    "AWS_REGION": "af-south-1",
    "BACKUP_BUCKET": "verify",
    "SES_FROM_ADDRESS": "noreply@app.invalid",
    "DATABASE_URL": "postgres://db.invalid:5432/benems",
}


@pytest.fixture
def contract(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    for name, value in CONTRACT.items():
        monkeypatch.setenv(name, value)
    sys.modules.pop(MODULE, None)
    yield monkeypatch
    sys.modules.pop(MODULE, None)


def load() -> ModuleType:
    return importlib.import_module(MODULE)


@pytest.mark.parametrize("missing", list(CONTRACT))
def test_production_refuses_to_load_without_each_contract_value(contract: pytest.MonkeyPatch, missing: str) -> None:
    contract.delenv(missing)
    with pytest.raises(ImproperlyConfigured, match=missing):
        load()


def test_production_is_hardened_when_the_contract_is_complete(contract: pytest.MonkeyPatch) -> None:
    settings = load()
    assert settings.DEBUG is False
    assert settings.ALLOWED_HOSTS == ["app.invalid"]
    assert settings.DATABASES["default"]["OPTIONS"]["sslmode"] == "require"
    assert settings.SECURE_SSL_REDIRECT is True
    assert settings.SESSION_COOKIE_SECURE is True
    assert settings.CSRF_COOKIE_SECURE is True
    assert settings.SESSION_COOKIE_HTTPONLY is True
    assert settings.SESSION_COOKIE_NAME == "__Host-kh_session"
    assert settings.CSRF_COOKIE_NAME == "__Host-kh_csrftoken"
    assert settings.SESSION_COOKIE_DOMAIN is None
    assert settings.CSRF_COOKIE_DOMAIN is None
    assert settings.SESSION_COOKIE_AGE <= 28800
    assert settings.PASSWORD_HASHERS[0] == "django.contrib.auth.hashers.Argon2PasswordHasher"
    assert settings.DATA_UPLOAD_MAX_MEMORY_SIZE <= 2_621_440
    assert settings.DATA_UPLOAD_MAX_NUMBER_FIELDS <= 250
    assert settings.X_FRAME_OPTIONS == "DENY"
    assert settings.SESSION_EXPIRE_AT_BROWSER_CLOSE is True
    assert settings.SECURE_CONTENT_TYPE_NOSNIFF is True
    assert settings.SECURE_HSTS_SECONDS >= 31_536_000
    assert settings.SECURE_REDIRECT_EXEMPT == [r"^health/$"]
    assert "config.middleware.ContentSecurityPolicyMiddleware" in settings.MIDDLEWARE
    assert settings.CONTENT_SECURITY_POLICY["style-src-attr"] == ("'unsafe-inline'",)
    assert "upgrade-insecure-requests" in settings.CONTENT_SECURITY_POLICY
    assert settings.LOGGING["root"]["handlers"] == ["console"]


def test_production_refuses_non_postgres_database_url(contract: pytest.MonkeyPatch) -> None:
    contract.setenv("DATABASE_URL", "sqlite:///tmp/benems.sqlite3")
    with pytest.raises(ImproperlyConfigured, match="PostgreSQL"):
        load()
