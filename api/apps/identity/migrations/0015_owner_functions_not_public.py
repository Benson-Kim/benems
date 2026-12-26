"""Nobody but the roles that serve requests may call a function that runs with its owner's rights.

A new function is open to every role by default. Each one a policy calls goes to the roles that may read the
table behind it. A trigger fires whoever may call its function, so those go to nobody.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import restrict_function_sql

APPLICATION = "scholarships_scholarshipapplication"
MEMBER = "teams_teammember"
CALLED_BY_POLICIES = {
    "app_is_staff_over(uuid, text[])": "beneficiaries_beneficiary",
    "app_has_scholarship_conflict(uuid)": APPLICATION,
    "app_works_on_scholarships()": APPLICATION,
    "app_recused_scholarship_ids()": APPLICATION,
    "app_is_linked_to_graduate(uuid)": APPLICATION,
    "app_is_assigned_scholarship_reviewer(uuid)": APPLICATION,
    "app_owes_scholarship_review(uuid)": APPLICATION,
    "app_owns_scholarship_application(uuid)": APPLICATION,
    "teams_actor_is_usable()": MEMBER,
    "teams_actor_team_member_id()": MEMBER,
    "teams_actor_collaborator_task_ids()": MEMBER,
}
CALLED_BY_TRIGGERS = [
    "scholarships_guard_graduate_scope()",
    "scholarships_guard_cycle()",
    "scholarships_guard_application()",
    "scholarships_guard_revision()",
    "scholarships_guard_checklist()",
    "scholarships_guard_conflict()",
    "scholarships_guard_assignment()",
    "scholarships_guard_review()",
    "scholarships_guard_decision()",
    "scholarships_guard_award()",
    "scholarships_guard_transition()",
    "scholarships_check_decision_applied()",
    "teams_guard_teammember()",
    "teams_guard_teammember_delete()",
    "teams_guard_dutyassignment()",
    "teams_guard_task()",
    "teams_guard_taskcollaborator()",
    "teams_guard_taskchange()",
    "teams_taskchange_append_only()",
    "teams_check_task_change_recorded()",
]
FORWARD_SQL = [
    *(statement for name, table in CALLED_BY_POLICIES.items() for statement in restrict_function_sql(name, table)),
    *(f"REVOKE ALL ON FUNCTION {name} FROM PUBLIC" for name in CALLED_BY_TRIGGERS),
]
REVERSE_SQL = [f"GRANT EXECUTE ON FUNCTION {name} TO PUBLIC" for name in [*CALLED_BY_POLICIES, *CALLED_BY_TRIGGERS]]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0014_safeguarding_clearance"),
        ("beneficiaries", "0004_owner_read"),
        ("scholarships", "0002_scholarships_rls_and_worm"),
        ("teams", "0002_teams_rls_and_worm"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
