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
    assert settings.X_FRAME_OPTIONS == "DENY"
