"""Row-level security, the fixed beneficiary code, append-only status history and the code sequence."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.beneficiaries.db.row_access import STAFF_OVER_FUNCTION, covers_school, not_own, owner_at, staff_over
from apps.platform.db.append_only import append_only_sql
from apps.platform.db.row_policies import IS_ACTOR, Policy, fixed_columns, holds_any, secure_table

EDIT = ("System Admin", "Leadership coordinator", "Records steward", "Scholarship coordinator")
PROGRAMME = (
    *EDIT,
    "Scholarship reviewer",
    "Scholarship approver",
    "Mentor or survey coordinator",
    "Safeguarding focal point",
)
VIEW = (*PROGRAMME, "School liaison")
PRIVATE_NOTES = ("System Admin", "Leadership coordinator", "Records steward")
WRITE_NOTES = (*EDIT, "Mentor or survey coordinator", "Safeguarding focal point")
DECIDE_MERGE = ("System Admin", "Leadership coordinator", "Records steward")
LINK_ACCOUNT = ("System Admin", "Records steward")
RECORD_EDUCATION = (*EDIT, "School liaison")
PORTAL = (
    "Graduate",
    "Selected graduate facilitator",
    "System Admin",
    "Leadership coordinator",
    "Scholarship coordinator",
)

# A merged duplicate does not change, except by the server's own transfer of the record it belongs to.
_can_edit = f"merged_into_id IS NULL AND user_id IS DISTINCT FROM {IS_ACTOR} AND {covers_school('school_id', EDIT)}"
_can_edit_about = staff_over("beneficiary_id", EDIT)
_wrote_it = f"author_id = {IS_ACTOR}"
_read_note = (
    f"(audience = 'school_staff' AND {staff_over('beneficiary_id', VIEW)}) "
    f"OR (audience = 'all_staff' AND {staff_over('beneficiary_id', PROGRAMME)}) "
    f"OR (audience = 'private' AND {staff_over('beneficiary_id', PRIVATE_NOTES)}) "
    f"OR ({_wrote_it} AND {staff_over('beneficiary_id', VIEW)})"
)
_read_observation = (
    f"(audience IN ('teachers', 'guardian') AND {staff_over('beneficiary_id', VIEW)}) "
    f"OR (audience = 'staff' AND {staff_over('beneficiary_id', PROGRAMME)}) "
    f"OR ({_wrote_it} AND {staff_over('beneficiary_id', VIEW)})"
)
_can_note = staff_over("beneficiary_id", WRITE_NOTES)
_can_observe = staff_over("beneficiary_id", RECORD_EDUCATION)
# Archiving what a colleague wrote takes a steward.
_answers_for_it = f"({_wrote_it} OR {staff_over('beneficiary_id', PRIVATE_NOTES)})"
_can_archive_note = f"{_can_note} AND {_answers_for_it}"
_can_archive_observation = f"{_can_observe} AND {_answers_for_it}"
_edits_both = f"{staff_over('source_id', EDIT)} AND {staff_over('target_id', EDIT)}"
_decides_both = f"{staff_over('source_id', DECIDE_MERGE)} AND {staff_over('target_id', DECIDE_MERGE)}"


def _account_link_guard() -> tuple[list[str], list[str]]:
    """More people may edit a record than may decide which account acts as the beneficiary."""
    forward = [
        f"""
        CREATE FUNCTION beneficiaries_guard_account_link() RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            IF NOT (app_is_system() OR {covers_school("NEW.school_id", LINK_ACCOUNT)}) THEN
                RAISE EXCEPTION 'The linked account cannot change' USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        "CREATE TRIGGER beneficiaries_beneficiary_account_link BEFORE UPDATE ON beneficiaries_beneficiary "
        "FOR EACH ROW WHEN (OLD.user_id IS DISTINCT FROM NEW.user_id) "
        "EXECUTE FUNCTION beneficiaries_guard_account_link()",
    ]
    reverse = [
        "DROP TRIGGER IF EXISTS beneficiaries_beneficiary_account_link ON beneficiaries_beneficiary",
        "DROP FUNCTION IF EXISTS beneficiaries_guard_account_link()",
    ]
    return forward, reverse


def _school_owner_read() -> tuple[list[str], list[str]]:
    """A graduate's portal names their school. The policy lives here because it reads this app's table."""
    forward = [
        "CREATE POLICY schools_school_owner_read ON schools_school FOR SELECT "
        f"USING ({owner_at('schools_school.id', PORTAL)})"
    ]
    reverse = ["DROP POLICY IF EXISTS schools_school_owner_read ON schools_school"]
    return forward, reverse


STEPS = [
    (["CREATE SEQUENCE beneficiaries_kh_code_seq"], ["DROP SEQUENCE IF EXISTS beneficiaries_kh_code_seq"]),
    STAFF_OVER_FUNCTION,
    secure_table(
        "beneficiaries_beneficiary",
        [
            Policy(
                "staff_read",
                "SELECT",
                f"{IS_ACTOR} IS NOT NULL AND {covers_school('school_id', VIEW)} AND {not_own(VIEW)}",
            ),
            Policy("staff_insert", "INSERT", check=f"user_id IS NULL AND {_can_edit}"),
            Policy("staff_update", "UPDATE", _can_edit, _can_edit),
            Policy("owner_read", "SELECT", f"user_id = {IS_ACTOR} AND archived_at IS NULL AND {holds_any(PORTAL)}"),
        ],
    ),
    secure_table(
        "beneficiaries_beneficiarystatushistory",
        [
            Policy("staff_read", "SELECT", staff_over("beneficiary_id", VIEW)),
            Policy("staff_insert", "INSERT", check=f"changed_by_id = {IS_ACTOR} AND {_can_edit_about}"),
        ],
    ),
    secure_table(
        "beneficiaries_familymember",
        [
            Policy("staff_read", "SELECT", staff_over("beneficiary_id", PROGRAMME)),
            Policy("staff_insert", "INSERT", check=f"created_by_id = {IS_ACTOR} AND {_can_edit_about}"),
            Policy("staff_update", "UPDATE", _can_edit_about, _can_edit_about),
        ],
    ),
    secure_table(
        "beneficiaries_familynote",
        [
            Policy("staff_read", "SELECT", _read_note),
            Policy("staff_insert", "INSERT", check=f"{_wrote_it} AND {_can_note}"),
            Policy("staff_update", "UPDATE", f"{_can_archive_note} AND ({_read_note})", _can_archive_note),
        ],
    ),
    secure_table(
        "beneficiaries_beneficiaryobservation",
        [
            Policy("staff_read", "SELECT", _read_observation),
            Policy("staff_insert", "INSERT", check=f"{_wrote_it} AND {_can_observe}"),
            Policy(
                "staff_update",
                "UPDATE",
                f"{_can_archive_observation} AND ({_read_observation})",
                _can_archive_observation,
            ),
        ],
    ),
    secure_table(
        "beneficiaries_beneficiarymergerequest",
        [
            Policy("staff_read", "SELECT", f"{staff_over('source_id', VIEW)} AND {staff_over('target_id', VIEW)}"),
            Policy("staff_insert", "INSERT", check=f"requested_by_id = {IS_ACTOR} AND {_edits_both}"),
            Policy(
                "staff_update",
                "UPDATE",
                f"status = 'pending' AND {_edits_both}",
                f"(status = 'lapsed' AND {_edits_both}) "
                f"OR (approved_by_id = {IS_ACTOR} AND requested_by_id <> {IS_ACTOR} AND {_decides_both})",
            ),
        ],
    ),
    append_only_sql("beneficiaries_beneficiarystatushistory"),
    fixed_columns("beneficiaries_beneficiary", ["kh_code"], name="fixed_code", even_for_the_system=True),
    fixed_columns("beneficiaries_beneficiary", ["merged_into_id"]),
    fixed_columns("beneficiaries_familymember", ["beneficiary_id", "created_by_id", "created_at"]),
    fixed_columns(
        "beneficiaries_familynote",
        ["beneficiary_id", "member_id", "category", "body", "audience", "noted_on", "author_id", "created_at"],
    ),
    fixed_columns(
        "beneficiaries_beneficiaryobservation",
        [
            "beneficiary_id",
            "academic_record_id",
            "tone",
            "title",
            "description",
            "category",
            "subject",
            "audience",
            "observed_on",
            "author_id",
            "created_at",
        ],
    ),
    fixed_columns(
        "beneficiaries_beneficiarymergerequest",
        ["source_id", "target_id", "source_version", "target_version", "reason", "requested_by_id", "created_at"],
    ),
    _account_link_guard(),
    _school_owner_read(),
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for statements, _ in STEPS:
        _run(schema_editor, statements)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for _, statements in reversed(STEPS):
        _run(schema_editor, statements)


class Migration(migrations.Migration):
    dependencies = [
        ("beneficiaries", "0002_initial"),
        ("schools", "0002_row_access"),
        ("identity", "0005_actor_grant_check"),
        ("platform", "0005_generic_append_only_guard"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
