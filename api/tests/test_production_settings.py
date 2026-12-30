import importlib
import ipaddress
import secrets
import socket
import sys
from base64 import b64encode
from collections.abc import Iterator
from types import ModuleType
from urllib.parse import quote

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from django.core.files.base import ContentFile

from apps.platform.services.refusing_storage import RefusingStorage
from config.settings.env import PUBLIC_FRANKING_KEYS, database, own_address

MODULE = "config.settings.production"
# Keys are generated per run so no credential-shaped value is stored in the repository.
CONTRACT = {
    "ENVIRONMENT_NAME": "verify",
    "BENEMS_SECRET_KEY": secrets.token_urlsafe(48),
    "MFA_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
    "OUTBOX_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
    "SOURCE_KEY_DIGEST_KEY": Fernet.generate_key().decode("ascii"),
    "ALLOWED_HOSTS": "app.invalid",
    "CSRF_TRUSTED_ORIGINS": "https://app.invalid",
    "AWS_REGION": "af-south-1",
    "QUARANTINE_BUCKET": "verify",
    "CLEAN_BUCKET": "verify",
    "EXPORTS_BUCKET": "verify",
    "E2EE_BUCKET": "verify",
    "SAFEGUARDING_EVIDENCE_BUCKET": "verify",
    "DOCUMENTS_KMS_KEY_ID": "verify",
    "SAFEGUARDING_KMS_KEY_ID": "verify",
    "CHAT_FRANKING_KEYS": f"1:{b64encode(secrets.token_bytes(32)).decode()}",
    "SES_FROM_ADDRESS": "noreply@app.invalid",
    "DATABASE_URL": "postgres://db.invalid:5432/benems",
    "TRUSTED_PROXY_COUNT": "1",
    "RESTORE_CONTROL_BUCKET": "verify",
    "DATABASE_CA_BUNDLE": "/etc/ssl/certs/database-ca.pem",
}


EXPECTED_MIDDLEWARE = [
    "apps.platform.http.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "apps.platform.http.middleware.SecurityHeadersMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "config.middleware.ContentSecurityPolicyMiddleware",
    "apps.platform.http.middleware.ApiBodyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "apps.platform.http.middleware.SessionSecurityMiddleware",
    "apps.platform.http.middleware.ApiExceptionMiddleware",
    "apps.platform.http.middleware.RlsRequestScopeMiddleware",
    "apps.identity.http.compartment.CompartmentContextMiddleware",
    "apps.detection.middleware.ContainmentMiddleware",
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
    assert settings.DATABASES["default"]["OPTIONS"]["sslmode"] == "verify-full"
    assert settings.REQUIRE_BOUND_DATABASE_ROLE is True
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
    assert settings.EMAIL_BACKEND == "apps.platform.services.mail.ApiEmailBackend"
    assert settings.SECURE_REFERRER_POLICY == "same-origin"
    assert settings.CACHES["default"] == {
        "BACKEND": "apps.platform.services.shared_cache.SharedCache",
        "LOCATION": "platform_cache",
        "OPTIONS": {"MAX_ENTRIES": 100_000, "CULL_FREQUENCY": 10},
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
    assert settings.CONTENT_SECURITY_POLICY["style-src-attr"] == ("'none'",)
    assert settings.CONTENT_SECURITY_POLICY["img-src"] == ("'self'", "blob:")
    assert settings.CONTENT_SECURITY_POLICY["base-uri"] == ("'none'",)
    host = CONTRACT["ALLOWED_HOSTS"].split(",")[0]
    assert settings.CONTENT_SECURITY_POLICY["connect-src"] == (
        "'self'",
        f"wss://rtc.{host}",
        f"https://rtc.{host}",
    )
    assert list(settings.CONTENT_SECURITY_POLICY)[-1] == "upgrade-insecure-requests"
    assert settings.LOGGING["root"]["handlers"] == ["console"]


@pytest.mark.parametrize("mode", ["require", "verify-ca", "verify-full"])
def test_an_encrypted_database_mode_also_checks_the_name_of_the_server(contract: pytest.MonkeyPatch, mode: str) -> None:
    contract.setenv("DATABASE_URL", f"postgres://db.invalid:5432/benems?sslmode={mode}")
    assert load().DATABASES["default"]["OPTIONS"]["sslmode"] == "verify-full"


@pytest.mark.parametrize("mode", ["disable", "allow", "prefer", "nonsense"])
def test_a_database_mode_that_may_go_unencrypted_is_refused(contract: pytest.MonkeyPatch, mode: str) -> None:
    contract.setenv("DATABASE_URL", f"postgres://db.invalid:5432/benems?sslmode={mode}")
    with pytest.raises(ImproperlyConfigured, match="sslmode"):
        load()


@pytest.mark.parametrize("name", ["OUTBOX_ENCRYPTION_KEY", "SOURCE_KEY_DIGEST_KEY"])
def test_every_purpose_has_a_key_of_its_own(contract: pytest.MonkeyPatch, name: str) -> None:
    contract.setenv(name, CONTRACT["MFA_ENCRYPTION_KEY"])
    with pytest.raises(ImproperlyConfigured, match="must not share"):
        load()


def test_older_digest_keys_stay_in_use_behind_the_newest(contract: pytest.MonkeyPatch) -> None:
    newest = Fernet.generate_key().decode("ascii")
    contract.setenv("SOURCE_KEY_DIGEST_KEY", f"{newest},{CONTRACT['SOURCE_KEY_DIGEST_KEY']}")
    assert [newest, CONTRACT["SOURCE_KEY_DIGEST_KEY"]] == load().SOURCE_KEY_DIGEST_KEYS


def _proof_key(number: int, key: bytes | None = None) -> str:
    return f"{number}:{b64encode(key or secrets.token_bytes(32)).decode()}"


def test_older_proof_keys_stay_in_use(contract: pytest.MonkeyPatch) -> None:
    contract.setenv("CHAT_FRANKING_KEYS", f"{_proof_key(2)},{CONTRACT['CHAT_FRANKING_KEYS']}")
    assert set(load().CHAT_FRANKING_KEYS) == {1, 2}


@pytest.mark.parametrize(
    "value",
    [
        "",
        "1:short",
        "x:" + _proof_key(1)[2:],
        _proof_key(0),
        _proof_key(1, bytes(32)),
        f"{_proof_key(1)},{_proof_key(1)}",
        *(_proof_key(1, key) for key in sorted(PUBLIC_FRANKING_KEYS)),
    ],
)
def test_a_proof_key_that_proves_nothing_is_refused(contract: pytest.MonkeyPatch, value: str) -> None:
    contract.setenv("CHAT_FRANKING_KEYS", value)
    with pytest.raises(ImproperlyConfigured, match="CHAT_FRANKING_KEYS"):
        load()


def test_live_signals_travel_encrypted(contract: pytest.MonkeyPatch) -> None:
    contract.setenv("LIVE_SIGNALS_URL", "valkey://broker.invalid:6379")
    with pytest.raises(ImproperlyConfigured, match="LIVE_SIGNALS_URL"):
        load()


def test_no_file_is_ever_written_to_the_servers_own_disk(contract: pytest.MonkeyPatch) -> None:
    assert load().STORAGES["default"]["BACKEND"] == "apps.platform.services.refusing_storage.RefusingStorage"
    storage = RefusingStorage()
    with pytest.raises(ImproperlyConfigured):
        storage.save("report.txt", ContentFile(b"text"))
    for use in (storage.open, storage.exists, storage.delete, storage.url):
        with pytest.raises(ImproperlyConfigured):
            use("report.txt")


def test_the_servers_own_address_needs_no_name_lookup(contract: pytest.MonkeyPatch) -> None:
    def no_names(*args: object) -> str:
        raise socket.gaierror

    for lookup in ("gethostbyname", "getaddrinfo", "gethostname"):
        contract.setattr(socket, lookup, no_names)
    contract.setenv("ALLOW_OWN_ADDRESS", "true")
    own = load().ALLOWED_HOSTS[-1]
    assert ipaddress.ip_address(own)


def test_a_server_without_a_network_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    def unreachable(*args: object) -> None:
        raise OSError

    monkeypatch.setattr(socket, "socket", unreachable)
    with pytest.raises(ImproperlyConfigured, match="no network address"):
        own_address()


@pytest.mark.parametrize(
    ("given", "kept", "added"),
    [
        ("-c statement_timeout=9000", "statement_timeout=9000", "-c lock_timeout=5000"),
        ("--lock-timeout=1", "--lock-timeout=1", "-c statement_timeout=15000"),
        ("-c search_path=lock_timeout", "search_path=lock_timeout", "-c lock_timeout=5000"),
    ],
)
def test_timeouts_are_added_unless_the_url_sets_them(given: str, kept: str, added: str) -> None:
    options = database(f"postgres://db.invalid:5432/benems?options={quote(given)}")["default"]["OPTIONS"]["options"]
    assert kept in options
    assert added in options
    for name in ("statement_timeout=", "lock_timeout=", "idle_in_transaction_session_timeout="):
        assert (
            options.replace("lock-timeout", "lock_timeout").count(f" {name}")
            + options.replace("lock-timeout", "lock_timeout").count(f"--{name}")
            == 1
        )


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


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ALLOWED_HOSTS", "*"),
        ("ALLOWED_HOSTS", "app.invalid,.app.invalid"),
        ("CSRF_TRUSTED_ORIGINS", "http://app.invalid"),
        ("CSRF_TRUSTED_ORIGINS", "https://*.app.invalid"),
    ],
)
def test_production_names_its_hosts_exactly(contract: pytest.MonkeyPatch, name: str, value: str) -> None:
    contract.setenv(name, value)
    with pytest.raises(ImproperlyConfigured, match=name):
        load()


def test_links_in_queued_mail_use_the_first_host_name(contract: pytest.MonkeyPatch) -> None:
    contract.setenv("CSRF_TRUSTED_ORIGINS", "https://people.invalid,https://app.invalid")
    assert load().PUBLIC_ORIGIN == "https://people.invalid"


def test_production_answers_health_checks_on_its_own_address_only_when_told(contract: pytest.MonkeyPatch) -> None:
    contract.setattr("config.settings.env.own_address", lambda: "10.20.1.5")
    contract.setenv("ALLOW_OWN_ADDRESS", "true")
    assert load().ALLOWED_HOSTS == ["app.invalid", "10.20.1.5"]
    sys.modules.pop(MODULE, None)
    contract.setenv("ALLOW_OWN_ADDRESS", "yes")
    with pytest.raises(ImproperlyConfigured, match="ALLOW_OWN_ADDRESS"):
        load()


MEDIA = {
    "MEDIA_API_URL": "http://media.invalid:7880",
    "MEDIA_API_KEY": "benems",
    "MEDIA_API_SECRET": secrets.token_hex(24),
}


def test_calls_are_off_until_a_media_server_is_named(contract: pytest.MonkeyPatch) -> None:
    production = load()
    assert production.MEDIA_API_URL == ""
    assert production.ENABLE_GOVERNANCE_RECORDING is False
    assert production.ENABLE_CALLS_WITH_MINORS is False


@pytest.mark.parametrize(("extra", "allowed"), [({}, False), ({"ENABLE_CALLS_WITH_MINORS": "true"}, True)])
def test_calls_with_minors_need_a_switch_of_their_own(
    contract: pytest.MonkeyPatch, extra: dict[str, str], allowed: bool
) -> None:
    for name, value in {**MEDIA, **extra}.items():
        contract.setenv(name, value)
    assert load().ENABLE_CALLS_WITH_MINORS is allowed


def test_a_named_media_server_is_used(contract: pytest.MonkeyPatch) -> None:
    for name, value in MEDIA.items():
        contract.setenv(name, value)
    production = load()
    assert {name: getattr(production, name) for name in MEDIA} == MEDIA
    assert production.RTC_HOST == "rtc.app.invalid"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("MEDIA_API_URL", "ftp://media.invalid"),
        ("MEDIA_API_URL", "http://media.invalid/path"),
        ("MEDIA_API_KEY", ""),
        ("MEDIA_API_SECRET", ""),
        ("MEDIA_API_SECRET", "short"),
    ],
)
def test_a_media_server_needs_a_usable_address_and_secret(contract: pytest.MonkeyPatch, name: str, value: str) -> None:
    for key, good in {**MEDIA, name: value}.items():
        contract.setenv(key, good)
    with pytest.raises(ImproperlyConfigured, match="MEDIA_API"):
        load()


def test_recording_needs_a_place_and_a_key_of_its_own(contract: pytest.MonkeyPatch) -> None:
    contract.setenv("ENABLE_GOVERNANCE_RECORDING", "true")
    with pytest.raises(ImproperlyConfigured, match="CALL_RECORDINGS_BUCKET"):
        load()
    contract.setenv("CALL_RECORDINGS_BUCKET", "verify")
    with pytest.raises(ImproperlyConfigured, match="CALL_RECORDINGS_KMS_KEY_ID"):
        load()
    contract.setenv("CALL_RECORDINGS_KMS_KEY_ID", "verify")
    assert load().CALL_RECORDINGS_BUCKET == "verify"
