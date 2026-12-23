import importlib
import secrets
import sys
from collections.abc import Iterator
from types import ModuleType

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

MODULE = "config.settings.production"
# Keys are generated per run so no credential-shaped value is stored in the repository.
CONTRACT = {
    "ENVIRONMENT_NAME": "verify",
    "BENEMS_SECRET_KEY": secrets.token_urlsafe(48),
    "MFA_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
    "ALLOWED_HOSTS": "app.invalid",
    "CSRF_TRUSTED_ORIGINS": "https://app.invalid",
    "AWS_REGION": "af-south-1",
    "BACKUP_BUCKET": "verify",
    "SES_FROM_ADDRESS": "noreply@app.invalid",
    "DATABASE_URL": "postgres://db.invalid:5432/benems",
    "TRUSTED_PROXY_COUNT": "1",
}


EXPECTED_MIDDLEWARE = [
    "apps.platform.http.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "apps.platform.http.middleware.SecurityHeadersMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "config.middleware.ContentSecurityPolicyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "apps.platform.http.middleware.SessionSecurityMiddleware",
    "apps.platform.http.middleware.ApiExceptionMiddleware",
    "apps.platform.http.middleware.RlsRequestScopeMiddleware",
]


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
    assert settings.SESSION_COOKIE_AGE == 86400
    assert settings.SESSION_SERIALIZER == "django.contrib.sessions.serializers.JSONSerializer"
    assert settings.PASSWORD_HASHERS[0] == "django.contrib.auth.hashers.Argon2PasswordHasher"
    assert settings.DATA_UPLOAD_MAX_MEMORY_SIZE <= 2_621_440
    assert settings.DATA_UPLOAD_MAX_NUMBER_FIELDS <= 250
    assert settings.X_FRAME_OPTIONS == "DENY"
    assert settings.SESSION_EXPIRE_AT_BROWSER_CLOSE is True
    assert settings.SECURE_CONTENT_TYPE_NOSNIFF is True
    assert settings.SECURE_HSTS_SECONDS >= 31_536_000
    assert settings.SECURE_REDIRECT_EXEMPT == [r"^health/$", r"^health/live$", r"^health/ready$"]
    mfa_key, from_address = CONTRACT["MFA_ENCRYPTION_KEY"], CONTRACT["SES_FROM_ADDRESS"]
    assert [mfa_key] == settings.MFA_ENCRYPTION_KEYS
    assert from_address == settings.DEFAULT_FROM_EMAIL
    assert settings.CACHES["default"] == {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "platform_cache",
    }
    assert settings.HEADLESS_CLIENTS == ("browser",)
    assert settings.HEADLESS_ONLY is True
    strategy = "allauth.headless.tokens.strategies.sessions.SessionTokenStrategy"
    assert strategy == settings.HEADLESS_TOKEN_STRATEGY
    assert settings.MFA_ADAPTER == "apps.identity.accounts.BenemsMFAAdapter"
    assert settings.ACCOUNT_SIGNUP_ENABLED is False
    assert settings.ACCOUNT_PREVENT_ENUMERATION == "strict"
    assert settings.MFA_TOTP_TOLERANCE == 0
    assert settings.CSRF_FAILURE_VIEW == "apps.platform.http.errors.csrf_failure"
    assert settings.AUTH_USER_MODEL == "identity.AppUser"
    assert settings.TRUSTED_PROXY_COUNT == 1
    options = settings.DATABASES["default"]["OPTIONS"]
    assert options["connect_timeout"] == 5
    assert "statement_timeout=15000" in options["options"]
    assert "lock_timeout=5000" in options["options"]
    assert "idle_in_transaction_session_timeout=10000" in options["options"]
    assert settings.MIDDLEWARE == EXPECTED_MIDDLEWARE
    assert settings.CONTENT_SECURITY_POLICY["style-src-attr"] == ("'unsafe-inline'",)
    assert "upgrade-insecure-requests" in settings.CONTENT_SECURITY_POLICY
    assert settings.LOGGING["root"]["handlers"] == ["console"]


def test_production_refuses_another_database_engine(contract: pytest.MonkeyPatch) -> None:
    contract.setenv("DATABASE_URL", "sqlite:///tmp/benems.sqlite3")
    with pytest.raises(ImproperlyConfigured, match="production database engine"):
        load()


@pytest.mark.parametrize("value", ["verify", "VERIFY", "changeme", "secret", "short-but-random-Q9x"])
def test_production_refuses_a_weak_secret_key(contract: pytest.MonkeyPatch, value: str) -> None:
    contract.setenv("BENEMS_SECRET_KEY", value)
    with pytest.raises(ImproperlyConfigured, match="BENEMS_SECRET_KEY"):
        load()


@pytest.mark.parametrize("value", ["verify", "not-a-fernet-key", "a" * 44])
def test_production_refuses_an_invalid_fernet_key(contract: pytest.MonkeyPatch, value: str) -> None:
    contract.setenv("MFA_ENCRYPTION_KEY", value)
    with pytest.raises(ImproperlyConfigured, match="MFA_ENCRYPTION_KEY"):
        load()


def test_production_accepts_rotated_fernet_keys(contract: pytest.MonkeyPatch) -> None:
    keys = [Fernet.generate_key().decode("ascii") for _ in range(2)]
    contract.setenv("MFA_ENCRYPTION_KEY", f"{keys[0]}, {keys[1]}")
    loaded = load().MFA_ENCRYPTION_KEYS
    assert loaded == keys


def test_production_refuses_zero_trusted_proxies(contract: pytest.MonkeyPatch) -> None:
    contract.setenv("TRUSTED_PROXY_COUNT", "0")
    with pytest.raises(ImproperlyConfigured, match="TRUSTED_PROXY_COUNT"):
        load()
