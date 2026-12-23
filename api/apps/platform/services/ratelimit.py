"""Client IP extraction and a database-backed fixed-window rate limiter."""

from __future__ import annotations

import hashlib
import ipaddress
from datetime import timedelta

from django.conf import settings
from django.http import HttpRequest
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.platform.models import RateLimitBucket
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

_IP_HASH_SALT = "apps.platform.services.ratelimit.hash_ip"


def _clean_ip(value: str | None) -> str | None:
    candidate = (value or "").strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def extract_client_ip(request: HttpRequest) -> str | None:
    """Return the client IP, or None when no valid address is available.

    With TRUSTED_PROXY_COUNT = n, the client is the n-th address from the right of X-Forwarded-For,
    because each trusted proxy appends the address it received the request from. A header shorter
    than that cannot have passed through every proxy, so it is ignored and the peer address is used
    instead. It never raises, so a malformed header cannot fail the request.
    """
    trusted = int(getattr(settings, "TRUSTED_PROXY_COUNT", 0) or 0)
    if trusted > 0:
        forwarded = request.headers.get("x-forwarded-for", "")
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        if len(hops) >= trusted:
            client = _clean_ip(hops[-trusted])
            if client:
                return client
    return _clean_ip(request.META.get("REMOTE_ADDR"))


def hash_ip(ip: str | None) -> str:
    """Keyed SHA-256 of an IP address, so audit and session rows never store the raw address."""
    if not ip:
        return ""
    return salted_hmac(_IP_HASH_SALT, ip, algorithm="sha256").hexdigest()


def _bucket_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def check_rate_limit(key: str, limit: int, window_seconds: int) -> bool:
    """Count one hit against ``key``; return False once ``limit`` hits fall inside the current window.

    Call it outside the transaction of the work it guards: a rollback there would undo the count.
    """
    if limit <= 0 or window_seconds <= 0:
        raise ValueError("limit and window_seconds must be positive.")
    now = timezone.now()
    window_opened_after = now - timedelta(seconds=window_seconds)
    with rls_transaction(SYSTEM_CONTEXT):
        buckets = RateLimitBucket.objects.filter(bucket_key=_bucket_key(key))
        # Once the limit is reached, refusals neither lock nor write the row.
        if buckets.filter(window_start__gt=window_opened_after, count__gte=limit).exists():
            return False
        bucket, _ = RateLimitBucket.objects.select_for_update().get_or_create(
            bucket_key=_bucket_key(key), defaults={"window_start": now, "count": 0}
        )
        if bucket.window_start <= window_opened_after:
            bucket.window_start = now
            bucket.count = 0
        if bucket.count >= limit:
            return False
        bucket.count += 1
        bucket.save(update_fields=["window_start", "count"])
        return True
