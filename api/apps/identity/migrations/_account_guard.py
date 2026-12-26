"""The trigger that keeps an account from changing what it may do."""

_SYSTEM_ONLY_COLUMNS = (
    "email",
    "member_id",
    "is_active",
    "is_staff",
    "is_superuser",
    "deactivated_at",
    "authorization_revision",
    "must_enroll_mfa",
    "mfa_enrolled_at",
    "requires_passkey",
    "recovery_pending",
)


def create(*more_columns: str) -> list[str]:
    """Statements that replace the trigger with one that also guards ``more_columns``."""
    columns = [*_SYSTEM_ONLY_COLUMNS, *more_columns]
    old, new = (", ".join(f"{side}.{column}" for column in columns) for side in ("OLD", "NEW"))
    return [
        "DROP TRIGGER IF EXISTS identity_appuser_guard ON identity_appuser",
        "CREATE TRIGGER identity_appuser_guard BEFORE UPDATE ON identity_appuser "
        f"FOR EACH ROW WHEN (ROW({old}) IS DISTINCT FROM ROW({new})) EXECUTE FUNCTION identity_appuser_guard()",
    ]
