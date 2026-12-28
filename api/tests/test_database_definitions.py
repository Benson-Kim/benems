"""How the database's own functions and policies are defined, read from its catalogue."""

from __future__ import annotations

import pytest
from django.db import connection
from psycopg import sql

from tests.conftest import PROBE_ROLE

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_authz,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database"),
]

# These switch to system context for one read and back. Every other read-only function changes no setting.
CHANGE_A_SETTING = {
    "app_beneficiaries_who_are",
    "app_is_assigned_scholarship_reviewer",
    "app_is_staff_over",
    "app_owes_scholarship_review",
    "app_owns_scholarship_application",
    "app_recused_scholarship_ids",
    "app_scholarship_recusal",
    "teams_actor_collaborator_task_ids",
    "teams_actor_is_usable",
    "teams_actor_team_member_id",
}
READ_BY_THEIR_OWNER = {
    "beneficiaries_beneficiary",
    "identity_appuser",
    "identity_rolegrant",
    "identity_scopenode",
    "missions_programmeevent",
    "missions_retreatday",
    "missions_retreatsession",
    "identity_safeguardingappointmentapproval",
    "workspaces_committeeworkspace",
    "workspaces_committeemembership",
    "workspaces_resourcepin",
    "workspaces_crosscommitteelink",
    "workspaces_committeeconflictrecusal",
    "workspaces_committeemotion",
    "workspaces_committeevote",
    "workspaces_schoolactivitywindow",
    "workspaces_beneficiarycontactload",
    "beneficiaries_majoritytransitioncase",
    "beneficiaries_adultdataconsentrecord",
    "beneficiaries_beneficiarysponsorshipconsent",
    "donors_donorpartner",
    "donors_namedsponsorshippolicy",
    "donors_donorfundedprogrammelink",
    "donors_donorprogrammemilestone",
    "donors_donorimpactsnapshot",
    "donors_donorsnapshotcohort",
    "donors_approvedsponsorshipcard",
    "retention_legalhold",
    "retention_subjectkey",
    "surveys_surveycampaign",
    "surveys_surveyinstrumentversion",
    "scholarships_applicationchecklistitem",
    "scholarships_beneficiaryfactattestation",
    "scholarships_reviewassignment",
    "scholarships_scholarshipapplication",
    "scholarships_scholarshipconflict",
    "scholarships_scholarshipcycle",
    "scholarships_scholarshipdecision",
    "scholarships_scholarshipreview",
    "scholarships_scholarshiprevision",
    "messaging_chatroom",
    "messaging_chatroomparticipant",
    "calls_callsession",
    "calls_callparticipant",
}


def _column(statement: str) -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute(statement)
        return {row[0] for row in cursor.fetchall()}


def test_functions_with_their_owners_rights_look_names_up_safely() -> None:
    paths = _column(
        "SELECT DISTINCT COALESCE("
        "(SELECT setting FROM unnest(p.proconfig) setting WHERE setting LIKE 'search_path=%'), '')"
        " FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.prosecdef"
    )
    # Temporary tables come first unless the path names them.
    assert paths == {"search_path=pg_catalog, public, pg_temp"}


def test_nobody_can_call_them_by_default() -> None:
    open_to_all = _column(
        "SELECT p.oid::regprocedure::text FROM pg_proc p"
        " WHERE p.pronamespace = 'public'::regnamespace AND p.prosecdef"
        " AND has_function_privilege('public', p.oid, 'EXECUTE')"
    )
    assert open_to_all == set()


def test_no_read_only_function_changes_a_setting() -> None:
    changing = _column(
        "SELECT p.proname FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace"
        " AND p.provolatile <> 'v' AND p.prosrc ILIKE '%set_config%'"
    )
    assert changing == CHANGE_A_SETTING


@pytest.mark.usefixtures("probe_role")
def test_the_tables_they_read_are_open_to_the_owner_and_to_nobody_else() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT p.tablename FROM pg_policies p JOIN pg_tables t USING (schemaname, tablename)"
            " WHERE p.schemaname = 'public' AND p.cmd = 'SELECT' AND p.qual = 'true'"
            " AND p.roles = ARRAY[t.tableowner]"
        )
        assert {row[0] for row in cursor.fetchall()} == READ_BY_THEIR_OWNER
        cursor.execute(f"SET LOCAL ROLE {PROBE_ROLE}")
        for table in sorted(READ_BY_THEIR_OWNER):
            cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
            assert cursor.fetchone() == (0,), table
