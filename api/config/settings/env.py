import base64
import hashlib
import os
from typing import Any

from django.core.exceptions import ImproperlyConfigured

# Values that show a key was never set to a real secret.
PLACEHOLDER_SECRETS = frozenset({"verify", "changeme", "test-only", "local-development-only", "secret"})
MIN_SECRET_KEY_LENGTH = 50
MIN_SECRET_KEY_UNIQUE_CHARS = 5

POSTGRES_ENGINE = "django.db.backends.postgresql"
# Server-side guards so one slow query or abandoned transaction cannot hold locks or a pooled connection.
POSTGRES_SESSION_TIMEOUTS = {
    "statement_timeout": 15000,
    "lock_timeout": 5000,
    "idle_in_transaction_session_timeout": 10000,
}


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


def _is_placeholder(value: str) -> bool:
    return value.strip().lower() in PLACEHOLDER_SECRETS


def validated_secret_key(name: str) -> str:
    value = required(name)
    if _is_placeholder(value):
        raise ImproperlyConfigured(f"Environment variable {name} holds a placeholder, not a secret.")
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
        try:
            Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise ImproperlyConfigured(
                f"Environment variable {name} key {index + 1} is not a valid Fernet key (32 bytes, URL-safe Base64)."
            ) from exc
    return keys


def database(url: str | None) -> dict[str, Any]:
    import dj_database_url

    cleaned = (url or "").strip()
    if not cleaned:
        return {}
    default: dict[str, Any] = dict(dj_database_url.parse(cleaned, conn_max_age=60, conn_health_checks=True))
    if default.get("ENGINE") == POSTGRES_ENGINE:
        options: dict[str, Any] = dict(default.get("OPTIONS") or {})
        options.setdefault("connect_timeout", 5)
        parts = [str(options.get("options", "")).strip()]
        parts += [f"-c {key}={ms}" for key, ms in POSTGRES_SESSION_TIMEOUTS.items() if key not in parts[0]]
        options["options"] = " ".join(part for part in parts if part)
        default["OPTIONS"] = options
    return {"default": default}


def derived_local_secret(purpose: str) -> str:
    """Deterministic, non-secret Django key for local and test settings only; production validates its own."""
    digest = hashlib.sha512(f"benems:{purpose}:django".encode()).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")


def derived_local_fernet_key(purpose: str) -> str:
    """Deterministic Fernet key (32 bytes, URL-safe Base64) for local and test settings only."""
    digest = hashlib.sha256(f"benems:{purpose}:mfa".encode()).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")
