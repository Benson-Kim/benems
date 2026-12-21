import os
from typing import Any

from django.core.exceptions import ImproperlyConfigured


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


def database(url: str | None) -> dict[str, Any]:
    import dj_database_url

    cleaned = (url or "").strip()
    if not cleaned:
        return {}
    return {"default": dj_database_url.parse(cleaned, conn_max_age=60, conn_health_checks=True)}
