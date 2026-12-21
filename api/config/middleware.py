from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from django.conf import settings
from django.http import HttpRequest, HttpResponseBase


def _serialize_csp(policy: Mapping[str, Sequence[str]]) -> str:
    parts: list[str] = []
    for directive, sources in policy.items():
        clean_sources = [s for s in sources if s]
        parts.append(f"{directive} {' '.join(clean_sources)}" if clean_sources else directive)
    return "; ".join(parts)


class ContentSecurityPolicyMiddleware:
    """Emit the configured Content-Security-Policy header on every HTTP response."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponseBase]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        response = self.get_response(request)
        policy = getattr(settings, "CONTENT_SECURITY_POLICY", None)
        if isinstance(policy, Mapping) and "Content-Security-Policy" not in response:
            header_value = _serialize_csp(policy)
            if header_value:
                response["Content-Security-Policy"] = header_value
        return response
