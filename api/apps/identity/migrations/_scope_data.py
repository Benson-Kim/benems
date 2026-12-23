"""Data steps shared by the scope migrations. A fixed copy of the server's rules, so a migration behaves the
same if those rules change."""

import unicodedata
from datetime import datetime
from typing import Any

from django.db.backends.base.schema import BaseDatabaseSchemaEditor

MAX_NAME_LENGTH = 128
_TIER_RANK = {"standard": 0, "restricted": 1, "safeguarding": 2}


def normalize_label(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split())


def fold_label(value: str) -> str:
    return normalize_label(normalize_label(value).casefold())


def become_system(schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('app.is_system', 'on', true)")


def check_references_now(schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Run the foreign-key checks that changed rows left for the commit: until they have run, the table's
    columns and constraints cannot be altered in the same migration."""
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def unused_name(base: str, scope_id: Any, kind: str, taken: set[tuple[str, str]]) -> str:
    """``base`` cut to fit, with as much of the scope's id added as it takes to be unique in its kind."""
    name, digits = base[:MAX_NAME_LENGTH].rstrip(), 8
    while (kind, fold_label(name)) in taken:
        suffix = f" ({scope_id.hex[:digits]})"
        name = base[: MAX_NAME_LENGTH - len(suffix)].rstrip() + suffix
        digits += 8
    taken.add((kind, fold_label(name)))
    return name


def merge_grants(grants: list[Any], now: datetime) -> None:
    """Keep the first of these active grants of one role in one scope, with everything the others allow."""
    live = [g for g in grants if g.valid_until is None or g.valid_until > now]
    for grant in grants:
        if grant not in live:
            grant.revoked_at, grant.revocation_reason = now, "Expired."
            grant.save(update_fields=["revoked_at", "revocation_reason"])
    if not live:
        return
    kept, *duplicates = live
    effective = max(now, kept.valid_from)
    for other in duplicates:
        if other.valid_from <= effective:
            kept.include_descendants = kept.include_descendants or other.include_descendants
            kept.has_safeguarding_grant = kept.has_safeguarding_grant or other.has_safeguarding_grant
            kept.sensitivity_tier = max(kept.sensitivity_tier, other.sensitivity_tier, key=lambda t: _TIER_RANK[t])
            if kept.valid_until is not None:
                kept.valid_until = max(kept.valid_until, other.valid_until) if other.valid_until else None
        other.revoked_at, other.revocation_reason = now, f"Merged into grant {kept.pk}."
        other.save(update_fields=["revoked_at", "revocation_reason"])
    if duplicates:
        kept.save(update_fields=["include_descendants", "has_safeguarding_grant", "sensitivity_tier", "valid_until"])
