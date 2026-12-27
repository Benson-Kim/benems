from __future__ import annotations

from apps.identity.api.endpoints import RateLimit

BUILDER_TAG = "survey-builder"
CAMPAIGN_TAG = "survey-campaigns"
PORTAL_TAG = "survey-portal"
WRITES = RateLimit("surveys:write", attempts=120, window_seconds=60)
# Proving that conditions work is the costliest thing an author can ask for.
CHECKS = RateLimit("surveys:check", attempts=60, window_seconds=60)
