"""The SQL builders behind the tables' policies, and the few functions that run with the owner's rights."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from django.db import connection, transaction

from apps.identity.api.openapi import build_openapi_spec
from apps.identity.api.routing import EndpointSpec, Route, endpoint, respond
from apps.identity.api.schemas import Strict
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.missions.models import ProgrammeEvent, RetreatSession
from apps.platform.db import row_security as sql
from apps.platform.domain.errors import AuthRequiredError
from apps.platform.services.rls import actor_context_for_user
from apps.teams.domain.tasks import TaskCommand
from apps.teams.models import TaskChange, TeamMember
from apps.teams.services import tasks
from tests.conftest import as_probe, change_account
from tests.programme import (
    as_person,
    make_day,
    make_event,
    make_session,
    match,
    member,
    new_user,
    scoped_user,
    soon,
)

OWNER_RIGHTS = {
    "app_retreats_under": "text, uuid[]",
    "missions_events_of_retreats": "uuid[]",
    "teams_actor_takes_part": "uuid, uuid",
    "teams_record_task_change": "",
}


@pytest.mark.parametrize(
    "build",
    [
        lambda: sql.role_array(("Mentor') OR true --",)),
        lambda: sql.role_array(()),
        lambda: sql.covers(("Graduate",), "EVENT'", "id"),
        lambda: sql.covers(("Graduate",), "EVENT", "id) OR (true"),
        lambda: sql.covers(("Graduate",), "EVENT", "a.b.c"),
        lambda: sql.row_security_sql({"tasks; DROP TABLE x": {"read": "FOR SELECT USING (true)"}}),
        lambda: sql.row_security_sql({"tasks": {"read ON y": "FOR SELECT USING (true)"}}),
        lambda: sql.row_security_sql({"Tasks": {}}),
        lambda: sql.row_security_sql({"t" * 60: {"read": "FOR SELECT USING (true)"}}),
        lambda: sql.owner_reads_sql("tasks x"),
        lambda: sql.owner_adds_sql("tasks x"),
        lambda: sql.restrict_function_sql("f() FROM x; --", "tasks"),
        lambda: sql.restrict_function_sql("f(uuid)", "tasks'"),
    ],
)
def test_only_plain_names_reach_the_sql(build: Callable[[], object]) -> None:
    with pytest.raises(ValueError, match=r"Not a plain|at least one role"):
        build()


def test_every_role_and_a_qualified_column_are_plain_names() -> None:
    assert sql.role_array(tuple(role.value for role in Role)).count("'") == 2 * len(Role)
    assert "t.event_id = ANY" in sql.covers(("Graduate",), "EVENT", "t.event_id")


@pytest.mark.production_database
@pytest.mark.security_authz
def test_functions_with_the_owners_rights_are_named_here_and_closed_to_others(production_database: None) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT p.proname, pg_get_function_identity_arguments(p.oid), p.proconfig, "
            "has_function_privilege('public', p.oid, 'EXECUTE'), p.prosrc FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public' AND p.prosecdef "
            "AND p.proname ~ '^(app|teams|missions|finance)_'"
        )
        found = {name: (config, public, source) for name, _, config, public, source in cursor.fetchall()}
    assert set(found) == set(OWNER_RIGHTS)
    for name, (config, public, source) in found.items():
        assert config == ["search_path=pg_catalog, public"], name
        assert public is False, name
        assert "set_config" not in source, name


@pytest.mark.production_database
@pytest.mark.security_authz
def test_a_function_that_only_reads_changes_no_setting(production_database: None) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT proname FROM pg_proc WHERE provolatile <> 'v' AND prosrc LIKE '%%set_config%%' "
            "AND pronamespace = 'public'::regnamespace"
        )
        assert cursor.fetchall() == []


@pytest.mark.production_database
@pytest.mark.django_db
def test_a_restricted_function_goes_to_the_readers_of_its_table(production_database: None) -> None:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("CREATE ROLE benems_reader_probe NOLOGIN")
        cursor.execute("CREATE ROLE benems_other_probe NOLOGIN")
        cursor.execute("CREATE TABLE scratch_rows (id int)")
        cursor.execute("GRANT SELECT ON scratch_rows TO benems_reader_probe")
        cursor.execute("CREATE FUNCTION scratch_look(uuid) RETURNS int LANGUAGE sql AS 'SELECT 1'")
        for statement in sql.restrict_function_sql("scratch_look(uuid)", "scratch_rows"):
            cursor.execute(statement)
        cursor.execute(
            "SELECT has_function_privilege('benems_reader_probe', 'scratch_look(uuid)', 'EXECUTE'), "
            "has_function_privilege('benems_other_probe', 'scratch_look(uuid)', 'EXECUTE')"
        )
        assert cursor.fetchone() == (True, False)
        transaction.set_rollback(True)


@pytest.mark.django_db
@pytest.mark.security_authz
def test_a_closed_account_is_refused_even_from_an_older_copy() -> None:
    user = new_user(Role.SYSTEM_ADMIN)
    assert load_actor(user).grants
    change_account(AppUser.objects.get(pk=user.pk), is_active=False)
    assert user.is_active
    with pytest.raises(AuthRequiredError):
        load_actor(user)


@pytest.mark.django_db
def test_saving_a_change_leaves_other_columns_alone() -> None:
    admin, profile = new_user(Role.SYSTEM_ADMIN), member("Achieng")
    with as_person(admin):
        stale = TeamMember.objects.get(pk=profile.pk)
        TeamMember.objects.filter(pk=profile.pk).update(name="Atieno")
        stale.active_until = None
        stale.save_change(profile.updated_at, ["active_until"])
    profile.refresh_from_db()
    assert (profile.name, profile.version) == ("Atieno", 2)


def _thing(field: str) -> type[Strict]:
    return type("ThingResponse", (Strict,), {"__annotations__": {field: str}})


def test_two_schemas_of_one_name_stop_the_document() -> None:
    def route(path: str, model: type[Strict]) -> Route:
        view = endpoint(EndpointSpec(path, "Read a thing.", "things", model))(lambda request: respond(model()))
        return Route(path, f"/api/v1/{path}", path, {"GET": view})

    same = _thing("name")
    build_openapi_spec((route("one", same), route("two", same)))
    with pytest.raises(ValueError, match="named 'ThingResponse'"):
        build_openapi_spec((route("one", same), route("two", _thing("title"))))


OWNER_TABLES = ("identity_scopenode", "teams_teammember", "teams_taskcollaborator", "teams_taskchange")


@pytest.fixture
def plain_owner(probe_role: str) -> None:
    """Hands the tables and functions to a role without BYPASSRLS, as the migrating role is in production. The
    superuser that owns them in tests would pass every policy, and hide a missing one."""
    owner = "benems_owner_probe"
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE ROLE {owner} NOLOGIN NOSUPERUSER NOBYPASSRLS")
        cursor.execute(f"GRANT USAGE ON SCHEMA public TO {owner}")
        for table in OWNER_TABLES:
            cursor.execute(f"ALTER TABLE {table} OWNER TO {owner}")
            cursor.execute(
                "SELECT polname FROM pg_policy WHERE polrelid = %s::regclass AND NOT 0 = ANY (polroles)", [table]
            )
            for (policy,) in cursor.fetchall():
                cursor.execute(f"ALTER POLICY {policy} ON {table} TO {owner}")
        for name, arguments in OWNER_RIGHTS.items():
            cursor.execute(f"ALTER FUNCTION {name}({arguments}) OWNER TO {owner}")


@pytest.mark.production_database
@pytest.mark.security_authz
@pytest.mark.django_db
def test_the_owners_rights_suffice_without_bypassing_row_security(production_database: None, plain_owner: None) -> None:
    admin = new_user(Role.SYSTEM_ADMIN)
    event = make_event(admin)
    session = make_session(admin, make_day(admin, event), soon())
    helper = scoped_user(Role.MISSION_TEAM_MEMBER, event.pk)
    profile = member(user=helper)
    with as_person(admin):
        draft = tasks.TaskDraft(title="Pack", owner_id=member().pk, collaborator_ids=(profile.pk,), event_id=event.pk)
        task = tasks.create_task(admin, draft)
    with as_probe(actor_context_for_user(helper)):
        tasks.move_task(helper, task.pk, TaskCommand.START, "", match(1))
        assert list(TaskChange.objects.order_by("created_at").values_list("kind", "actor_id")) == [
            ("CREATED", admin.pk),
            ("TRANSITION", helper.pk),
        ]
        assert [row.pk for row in TeamMember.objects.all()] == [profile.pk]
    guide = scoped_user(Role.RETREAT_COORDINATOR, session.pk, ScopeType.RETREAT_SESSION)
    lead = scoped_user(Role.RETREAT_COORDINATOR, event.pk, include_descendants=True)
    with as_probe(actor_context_for_user(guide)):
        assert [row.pk for row in ProgrammeEvent.objects.all()] == [event.pk]
    with as_probe(actor_context_for_user(lead)):
        assert [row.pk for row in RetreatSession.objects.all()] == [session.pk]
