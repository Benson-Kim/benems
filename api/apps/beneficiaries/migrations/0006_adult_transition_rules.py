"""Who may read a move to adulthood, what only the server may change, the one answer to who is a minor,
and which records are the caller's own."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.beneficiaries.db.row_access import staff_over
from apps.platform.db.append_only import append_only_sql
from apps.platform.db.row_policies import (
    IS_ACTOR,
    Policy,
    fixed_columns,
    holds_any,
    owner_reads_sql,
    restrict_function_sql,
    secure_table,
)

BENEFICIARY = "beneficiaries_beneficiary"
CASE = "beneficiaries_majoritytransitioncase"
CONSENT = "beneficiaries_adultdataconsentrecord"
WATCHERS = ("System Admin", "Leadership coordinator", "Records steward")
# Every role through which an account can be linked to the record of the person it belongs to.
OWNERS = ("Graduate", "Selected graduate facilitator")
IS_MINOR_SIGNATURE = "app_beneficiary_is_minor(uuid)"

# Anyone unknown, unverified or not yet through the whole move counts as a minor. A year without a day counts from
# the year after the eighteenth birthday, because the birthday may still be ahead.
IS_MINOR = """
CREATE FUNCTION app_beneficiary_is_minor(target_beneficiary_id uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
    SELECT NOT EXISTS (
        SELECT 1
        FROM public.beneficiaries_beneficiary src
        JOIN public.beneficiaries_beneficiary kept ON kept.id = COALESCE(src.merged_into_id, src.id)
        JOIN public.beneficiaries_majoritytransitioncase c ON c.beneficiary_id = kept.id
        CROSS JOIN (SELECT (statement_timestamp() AT TIME ZONE 'Africa/Nairobi')::date AS today) clock
        WHERE src.id = target_beneficiary_id
          AND kept.stage <> 'Secondary student'
          AND kept.dob_verified_at IS NOT NULL
          AND kept.attained_majority_at IS NOT NULL
          AND c.status = 'completed'
          AND (
              kept.date_of_birth <= (clock.today - INTERVAL '18 years')::date
              OR (kept.date_of_birth IS NULL AND kept.birth_year <= EXTRACT(YEAR FROM clock.today)::int - 19)
          )
    )
$$
"""

# A merged duplicate belongs to whoever the record kept belongs to.
OWN_RECORDS_SIGNATURE = "app_own_beneficiary_ids()"
OWN_RECORDS = """
CREATE FUNCTION app_own_beneficiary_ids() RETURNS uuid[]
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
    SELECT ARRAY(
        SELECT src.id
        FROM public.beneficiaries_beneficiary src
        JOIN public.beneficiaries_beneficiary kept ON kept.id = COALESCE(src.merged_into_id, src.id)
        WHERE kept.user_id = app_actor_id()
    )
$$
"""

STEPS = [
    secure_table(
        CASE,
        [
            Policy("staff_read", "SELECT", staff_over("beneficiary_id", WATCHERS)),
            Policy("own_read", "SELECT", f"adult_user_id = {IS_ACTOR} AND {holds_any(OWNERS)}"),
        ],
    ),
    secure_table(
        CONSENT,
        [
            Policy("staff_read", "SELECT", staff_over("beneficiary_id", WATCHERS)),
            Policy("own_read", "SELECT", f"user_id = {IS_ACTOR} AND {holds_any(OWNERS)}"),
        ],
    ),
    owner_reads_sql(CASE),
    owner_reads_sql(CONSENT),
    append_only_sql(CONSENT),
    fixed_columns(
        BENEFICIARY,
        [
            "date_of_birth",
            "birth_year",
            "dob_verified_at",
            "dob_verified_by_id",
            "guardian_consent_status",
            "guardian_consent_member_id",
            "attained_majority_at",
            "adult_consent_recorded_at",
        ],
        name="fixed_adulthood",
    ),
    ([IS_MINOR], [f"DROP FUNCTION IF EXISTS {IS_MINOR_SIGNATURE}"]),
    (restrict_function_sql(IS_MINOR_SIGNATURE, BENEFICIARY), []),
    ([OWN_RECORDS], [f"DROP FUNCTION IF EXISTS {OWN_RECORDS_SIGNATURE}"]),
    (restrict_function_sql(OWN_RECORDS_SIGNATURE, BENEFICIARY), []),
]
FORWARD_SQL = [statement for forward, _ in STEPS for statement in forward]
REVERSE_SQL = [statement for _, reverse in reversed(STEPS) for statement in reverse]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor == "postgresql":
        for statement in statements:
            schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("beneficiaries", "0005_adult_transitions"),
        ("identity", "0018_grant_delegation_guard"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
