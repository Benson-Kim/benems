"""Row-level security for education tables, append-only academic records, and the key that keeps a
correction on the same beneficiary and term as the record it replaces."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.beneficiaries.db.row_access import owner_of, staff_over
from apps.platform.db.append_only import append_only_sql
from apps.platform.db.row_policies import IS_ACTOR, Policy, fixed_columns, secure_table, through

EDIT = ("System Admin", "Leadership coordinator", "Records steward", "Scholarship coordinator")
VIEW_EDUCATION = (
    *EDIT,
    "Scholarship reviewer",
    "Scholarship approver",
    "Mentor or survey coordinator",
    "Safeguarding focal point",
    "School liaison",
)
VIEW_SURVEYS = (*EDIT, "Mentor or survey coordinator")
MANAGE_SURVEYS = ("System Admin", "Leadership coordinator", "Scholarship coordinator", "Mentor or survey coordinator")
VIEW_TRANSCRIPTS = (*EDIT, "Scholarship reviewer", "Scholarship approver")
PORTAL = (
    "Graduate",
    "Selected graduate facilitator",
    "System Admin",
    "Leadership coordinator",
    "Scholarship coordinator",
)

_can_edit = staff_over("beneficiary_id", EDIT)
_owns = owner_of("beneficiary_id", PORTAL)


_survey = through("education_surveysubmission", "survey_id", staff_over("parent.beneficiary_id", VIEW_SURVEYS))
_transcript = through(
    "education_transcriptsubmission", "transcript_id", staff_over("parent.beneficiary_id", VIEW_TRANSCRIPTS)
)
# Remarks are written by those who act on the survey or transcript, not by everyone who reads it.
_manages_survey = through(
    "education_surveysubmission", "survey_id", staff_over("parent.beneficiary_id", MANAGE_SURVEYS)
)
_reviews_transcript = through(
    "education_transcriptsubmission", "transcript_id", staff_over("parent.beneficiary_id", EDIT)
)

STEPS = [
    secure_table(
        "education_academicrecord",
        [
            Policy("staff_read", "SELECT", staff_over("beneficiary_id", VIEW_EDUCATION)),
            Policy("staff_insert", "INSERT", check=f"recorded_by_id = {IS_ACTOR} AND {_can_edit}"),
        ],
    ),
    secure_table(
        "education_graduateprofile",
        [
            Policy("staff_read", "SELECT", staff_over("beneficiary_id", VIEW_EDUCATION)),
            Policy("staff_insert", "INSERT", check=f"updated_by_id = {IS_ACTOR} AND {_can_edit}"),
            Policy("staff_update", "UPDATE", _can_edit, f"updated_by_id = {IS_ACTOR} AND {_can_edit}"),
        ],
    ),
    secure_table(
        "education_surveysubmission",
        [
            Policy("staff_read", "SELECT", staff_over("beneficiary_id", VIEW_SURVEYS)),
            Policy(
                "staff_insert",
                "INSERT",
                check=(
                    f"status = 'assigned' AND assigned_by_id = {IS_ACTOR} "
                    f"AND {staff_over('beneficiary_id', MANAGE_SURVEYS)}"
                ),
            ),
            Policy("owner_read", "SELECT", _owns),
            Policy("owner_submit", "UPDATE", f"status = 'assigned' AND {_owns}", f"status = 'submitted' AND {_owns}"),
        ],
    ),
    secure_table(
        "education_surveystaffnote",
        [
            Policy("staff_read", "SELECT", _survey),
            Policy("staff_insert", "INSERT", check=f"author_id = {IS_ACTOR} AND {_manages_survey}"),
        ],
    ),
    secure_table(
        "education_transcriptsubmission",
        [
            Policy("staff_read", "SELECT", staff_over("beneficiary_id", VIEW_TRANSCRIPTS)),
            Policy(
                "staff_review",
                "UPDATE",
                f"status IN ('received', 'verified') AND {_can_edit}",
                f"status IN ('verified', 'returned') AND reviewed_by_id = {IS_ACTOR} AND {_can_edit}",
            ),
            Policy("owner_read", "SELECT", _owns),
            Policy("owner_insert", "INSERT", check=f"status = 'received' AND {_owns}"),
        ],
    ),
    secure_table(
        "education_transcriptstaffnote",
        [
            Policy("staff_read", "SELECT", _transcript),
            Policy("staff_insert", "INSERT", check=f"author_id = {IS_ACTOR} AND {_reviews_transcript}"),
        ],
    ),
    append_only_sql("education_academicrecord"),
    fixed_columns("education_graduateprofile", ["beneficiary_id", "created_at"]),
    fixed_columns(
        "education_surveysubmission",
        [
            "beneficiary_id",
            "instrument_id",
            "instrument_version",
            "assigned_on",
            "due_on",
            "assigned_by_id",
            "created_at",
        ],
    ),
    fixed_columns(
        "education_transcriptsubmission",
        [
            "beneficiary_id",
            "institution",
            "year",
            "period",
            "file_name",
            "file_size",
            "file_type",
            "document_id",
            "uploaded_on",
            "created_at",
        ],
    ),
    (
        [
            "ALTER TABLE education_academicrecord ADD CONSTRAINT education_record_successor_same_term "
            "FOREIGN KEY (supersedes_id, beneficiary_id, academic_year, term) "
            "REFERENCES education_academicrecord (id, beneficiary_id, academic_year, term)"
        ],
        ["ALTER TABLE education_academicrecord DROP CONSTRAINT IF EXISTS education_record_successor_same_term"],
    ),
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
        ("education", "0001_initial"),
        ("beneficiaries", "0003_row_access_and_guards"),
        ("identity", "0005_actor_grant_check"),
        ("platform", "0005_generic_append_only_guard"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
