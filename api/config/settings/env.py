import base64
import hashlib
import os
import re
import socket
from typing import Any

from django.core.exceptions import ImproperlyConfigured

# Values that show a key was never set to a real secret.
PLACEHOLDER_SECRETS = frozenset({"verify", "changeme", "test-only", "local-development-only", "secret"})
# Purposes of the keys derived from fixed strings in this repository: anyone can compute them.
PUBLIC_KEY_PURPOSES = ("local", "test")
LOOPBACK_DATABASE_HOSTS = frozenset({"", "localhost", "127.0.0.1", "::1"})
MIN_SECRET_KEY_LENGTH = 50
MIN_SECRET_KEY_UNIQUE_CHARS = 5
MIN_MEDIA_SECRET_LENGTH = 32

_HOST_NAME = re.compile(r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+")

PRODUCTION_DATABASE_ENGINE = "django.db.backends.postgresql"
# Server-side guards so one slow query or abandoned transaction cannot hold locks or a pooled connection.
DATABASE_SESSION_TIMEOUTS = {
    "statement_timeout": 15000,
    "lock_timeout": 5000,
    "idle_in_transaction_session_timeout": 10000,
}


# The setting names in a connection's options string: "-c name=value", "-cname=value" or "--name=value".
_OPTION_NAME = re.compile(r"(?:^|\s)(?:-c\s*|--)([A-Za-z_][\w.-]*)\s*=")
# Every mode that refuses an unencrypted connection; the last two also check who answered.
ENCRYPTED_SSL_MODES = ("require", "verify-ca", "verify-full")


def encrypted_sslmode(given: object) -> str:
    """The strictest of what DATABASE_URL asks for and "require"; a mode that may go unencrypted is refused."""
    mode = str(given or "require").strip().lower()
    if mode not in ENCRYPTED_SSL_MODES:
        raise ImproperlyConfigured(f"DATABASE_URL sslmode must be one of {', '.join(ENCRYPTED_SSL_MODES)}.")
    return mode


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"Environment variable {name} is required.")
    return value


def required_list(name: str) -> list[str]:
    values = [item.strip() for item in required(name).split(",") if item.strip()]
    if not values:
        raise ImproperlyConfigured(f"Environment variable {name} needs at least one value.")
    return values


def exact_hosts(name: str) -> list[str]:
    """Host names without wildcards: links in emails are built from the request's host."""
    hosts = required_list(name)
    if any("*" in host or host.startswith(".") for host in hosts):
        raise ImproperlyConfigured(f"Environment variable {name} must list exact host names.")
    return hosts


def https_origins(name: str) -> list[str]:
    origins = required_list(name)
    if any("*" in origin or not origin.startswith("https://") for origin in origins):
        raise ImproperlyConfigured(f"Environment variable {name} must list exact https:// origins.")
    return origins


def rtc_host(name: str, site_host: str) -> str:
    """The host that carries calls: ``rtc.`` before the site's own name, unless the variable names another."""
    host = os.environ.get(name, "").strip() or f"rtc.{site_host}"
    if not _HOST_NAME.fullmatch(host):
        raise ImproperlyConfigured(f"Environment variable {name} must be one exact host name.")
    return host


def rtc_sources(host: str) -> tuple[str, str]:
    return f"wss://{host}", f"https://{host}"


def media_server(url_name: str, key_name: str, secret_name: str) -> tuple[str, str, str]:
    """The media server's address with the key and secret it shares with this server, or three empty values."""
    url = os.environ.get(url_name, "").strip().rstrip("/")
    if not url:
        return "", "", ""
    if not re.fullmatch(r"https?://[a-z0-9.-]+(?::\d{1,5})?", url):
        raise ImproperlyConfigured(f"Environment variable {url_name} must be an address without a path.")
    secret = required(secret_name)
    if len(secret) < MIN_MEDIA_SECRET_LENGTH or secret.lower() in PLACEHOLDER_SECRETS:
        raise ImproperlyConfigured(
            f"Environment variable {secret_name} must have at least {MIN_MEDIA_SECRET_LENGTH} characters."
        )
    return url, required(key_name), secret


def optional_int(name: str, default: int, min_value: int = 0) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ImproperlyConfigured(f"Environment variable {name} must be a whole number.") from exc
    if value < min_value:
        raise ImproperlyConfigured(f"Environment variable {name} must be at least {min_value}.")
    return value


def optional_flag(name: str) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if value not in {"", "true", "false"}:
        raise ImproperlyConfigured(f"Environment variable {name} must be true or false.")
    return value == "true"


def own_address() -> str:
    """This server's address on its network. It asks the routing table, because a name lookup can fail while
    the server starts. Nothing is sent: connecting a datagram socket only chooses the address to send from."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            address = str(probe.getsockname()[0])
    except OSError as exc:
        raise ImproperlyConfigured("ALLOW_OWN_ADDRESS is set, but this server has no network address yet.") from exc
    return address


def _is_placeholder(value: str) -> bool:
    return value.strip().lower() in PLACEHOLDER_SECRETS


def validated_secret_key(name: str) -> str:
    value = required(name)
    if _is_placeholder(value):
        raise ImproperlyConfigured(f"Environment variable {name} holds a placeholder, not a secret.")
    if value in {derived_local_secret(purpose) for purpose in PUBLIC_KEY_PURPOSES}:
        raise ImproperlyConfigured(f"Environment variable {name} holds a public development key.")
    if len(value) < MIN_SECRET_KEY_LENGTH:
        raise ImproperlyConfigured(f"Environment variable {name} needs at least {MIN_SECRET_KEY_LENGTH} characters.")
    if len(set(value)) < MIN_SECRET_KEY_UNIQUE_CHARS:
        raise ImproperlyConfigured(
            f"Environment variable {name} needs at least {MIN_SECRET_KEY_UNIQUE_CHARS} different characters."
        )
    return value


def validated_fernet_keys(name: str) -> list[str]:
    """Comma-separated Fernet keys, newest first, so old keys still decrypt during rotation."""
    from cryptography.fernet import Fernet

    keys = [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]
    if not keys:
        raise ImproperlyConfigured(f"Environment variable {name} is required.")
    for index, key in enumerate(keys):
        if _is_placeholder(key):
            raise ImproperlyConfigured(f"Environment variable {name} key {index + 1} is a placeholder.")
        if key in PUBLIC_FERNET_KEYS:
            raise ImproperlyConfigured(f"Environment variable {name} key {index + 1} is a public development key.")
        try:
            Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise ImproperlyConfigured(
                f"Environment variable {name} key {index + 1} is not a valid Fernet key (32 bytes, URL-safe Base64)."
            ) from exc
    return keys


def validated_franking_keys(name: str) -> dict[int, bytes]:
    """Comma-separated ``number:key``. The highest number signs; the others stay so that old proofs still check."""
    keys: dict[int, bytes] = {}
    for item in os.environ.get(name, "").split(","):
        if not item.strip():
            continue
        number, _, encoded = item.strip().partition(":")
        try:
            key = base64.b64decode(encoded, validate=True)
        except (ValueError, UnicodeEncodeError):
            key = b""
        if not number.isdecimal() or not 1 <= int(number) < 2**15 or len(key) != 32 or len(set(key)) < 8:
            raise ImproperlyConfigured(f"Environment variable {name} must list number:key, each key 32 random bytes.")
        if int(number) in keys or key in keys.values():
            raise ImproperlyConfigured(f"Environment variable {name} lists a number or a key twice.")
        if key in PUBLIC_FRANKING_KEYS:
            raise ImproperlyConfigured(f"Environment variable {name} lists a public development key.")
        keys[int(number)] = key
    if not keys:
        raise ImproperlyConfigured(f"Environment variable {name} is required.")
    return keys


def database(url: str | None) -> dict[str, Any]:
    import dj_database_url

    cleaned = (url or "").strip()
    if not cleaned:
        return {}
    default: dict[str, Any] = dict(dj_database_url.parse(cleaned, conn_max_age=60, conn_health_checks=True))
    if default.get("ENGINE") == PRODUCTION_DATABASE_ENGINE:
        options: dict[str, Any] = dict(default.get("OPTIONS") or {})
        options.setdefault("connect_timeout", 5)
        given = str(options.get("options", "")).strip()
        already_set = {name.replace("-", "_").lower() for name in _OPTION_NAME.findall(given)}
        parts = [given] + [f"-c {key}={ms}" for key, ms in DATABASE_SESSION_TIMEOUTS.items() if key not in already_set]
        options["options"] = " ".join(part for part in parts if part)
        default["OPTIONS"] = options
    return {"default": default}


def local_database(url: str | None) -> dict[str, Any]:
    """Development settings carry public keys, so they only ever talk to a database on this machine."""
    config = database(url)
    host = str(config.get("default", {}).get("HOST") or "").strip("[]").lower()
    if config and host not in LOOPBACK_DATABASE_HOSTS:
        raise ImproperlyConfigured(
            "Local settings refuse a non-local DATABASE_URL. Set DJANGO_SETTINGS_MODULE=config.settings.production."
        )
    return config


def derived_local_secret(purpose: str) -> str:
    """Deterministic, non-secret signing key for local and test settings only; production validates its own."""
    digest = hashlib.sha512(f"benems:{purpose}:server".encode()).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")


def derived_local_bytes(purpose: str, ring: str) -> bytes:
    """32 bytes anyone can work out, for local and test settings only."""
    return hashlib.sha256(f"benems:{purpose}:{ring}".encode()).digest()


def derived_local_fernet_key(purpose: str, ring: str = "mfa") -> str:
    """Deterministic Fernet key (32 bytes, URL-safe Base64) for local and test settings only."""
    return base64.urlsafe_b64encode(derived_local_bytes(purpose, ring)).decode("ascii")


PUBLIC_FERNET_KEYS = frozenset(
    derived_local_fernet_key(purpose, ring)
    for purpose in PUBLIC_KEY_PURPOSES
    for ring in ("mfa", "outbox", "source-key")
)
PUBLIC_FRANKING_KEYS = frozenset(derived_local_bytes(purpose, "franking") for purpose in PUBLIC_KEY_PURPOSES)
