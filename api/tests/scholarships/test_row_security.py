"""What each person can reach in the database itself, connected the way the application is in production."""

from __future__ import annotations

import importlib
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from functools import partial
from typing import Any

import pytest
from django.db import ProgrammingError, connection, models, transaction
from django.db.utils import DatabaseError
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.sealed_text import seal_text
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction
from apps.scholarships import models as m
from apps.scholarships.domain.enums import ContestState, DecisionOutcome, ReconsiderationAwardAction
from apps.scholarships.domain.rules import programme_date
from apps.scholarships.services import applications, contests, queries
from apps.scholarships.services.case_text import seal
from apps.scholarships.services.context import REVIEW_READER_ROLES
from tests.conftest import PROBE_ROLE, as_probe, context_of, no_truncate_triggers
from tests.scholarships.support import (
    REASON,
    Graduate,
    Office,
    add_conflict,
    assignment_of,
    attest,
    award_of,
    evaluations_of,
    fresh,
    latest_review,
    link_graduate,
    match,
    new_graduate,
    person,
    scores_shown,
    set_status,
)

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_authz,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database", "probe_role", "decisions_open"),
]

CASE_TABLES: tuple[type[models.Model], ...] = (
    m.ScholarshipApplication,
    m.ScholarshipRevision,
    m.ApplicationChecklistItem,
    m.ScholarshipConflict,
    m.ReviewAssignment,
    m.ScholarshipReview,
    m.ScholarshipDecision,
    m.ScholarshipAward,
    m.AwardTransition,
)
APPEND_ONLY = (
    m.ScholarshipRevision,
    m.ScholarshipConflict,
    m.ScholarshipReview,
    m.ScholarshipDecision,
    m.AwardTransition,
)


def _context(user: AppUser) -> ActorContext:
    return context_of(user)


@contextmanager
def _signed_in(context: ActorContext | None) -> Iterator[None]:
    """One request of its own: earlier writes in the test's transaction leave link checks running at once."""
    with as_probe(context), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
        yield


def _counts(user: AppUser) -> dict[str, int]:
    with _signed_in(_context(user)):
        return {model.__name__: model._default_manager.count() for model in CASE_TABLES}


def _refused(work: Callable[[], object]) -> None:
    with pytest.raises(DatabaseError) as refusal, transaction.atomic():
        work()
    assert getattr(refusal.value.__cause__, "sqlstate", "") == "42501"


def _full_case(office: Office) -> Any:
    second = person(Role.SCHOLARSHIP_REVIEWER)
    app = office.under_review()
    office.assign(app, second)
    office.review(app)
    office.review(app, second)
    office.decide(app)
    office.award(app)
    add_conflict(app, person(Role.SCHOLARSHIP_APPROVER), by=office.coordinator)
    return fresh(app)


def test_each_role_sees_only_its_part_of_a_case(office: Office) -> None:
    app = _full_case(office)
    everything = {name: 1 for name in _counts(office.coordinator)} | {
        "ApplicationChecklistItem": 0,
        "ReviewAssignment": 2,
        "ScholarshipReview": 2,
    }
    nothing = dict.fromkeys(everything, 0)
    for user in (office.coordinator, office.approver):
        assert _counts(user) == everything
    assert _counts(person(Role.RECORDS_STEWARD)) == everything | {"ScholarshipReview": 0}
    assert _counts(office.reviewer) == nothing | {
        "ScholarshipApplication": 1,
        "ScholarshipRevision": 1,
        "ReviewAssignment": 1,
        "ScholarshipReview": 1,
    }
    assert _counts(office.graduate.user) == nothing | {
        "ScholarshipApplication": 1,
        "ScholarshipRevision": 1,
        "ScholarshipAward": 1,
        "AwardTransition": 1,
    }
    for stranger in (
        new_graduate().user,
        person(Role.SCHOLARSHIP_REVIEWER),
        person(Role.EVENT_COORDINATOR),
        person(Role.SCHOOL_LIAISON),
        person(),
        link_graduate(person(Role.SCHOLARSHIP_COORDINATOR), office.graduate.id, revoked_at=timezone.now()),
    ):
        assert _counts(stranger) == nothing, stranger
    with _signed_in(None):
        assert m.ScholarshipApplication.objects.filter(pk=app.pk).count() == 0


@pytest.mark.security_authz
def test_access_as_a_graduate_opens_nothing_without_the_linked_account(office: Office) -> None:
    _full_case(office)
    owner = office.graduate.user
    assert _counts(owner)["ScholarshipApplication"] == 1
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=office.graduate.id).update(user=None)
    for left_out in (owner, link_graduate(person(), office.graduate.id)):
        assert not any(_counts(left_out).values())
        _write(left_out, _draft(office, office.graduate, created_by=left_out))


def test_a_linked_account_opens_the_case_of_a_merged_duplicate(office: Office) -> None:
    office.submitted()
    kept = new_graduate()
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=kept.id).update(user=None)
        Beneficiary.objects.filter(pk=office.graduate.id).update(
            user=None, merged_into=kept.id, archived_at=timezone.now(), archive_reason="Merged as a duplicate."
        )
        Beneficiary.objects.filter(pk=kept.id).update(user=office.graduate.user)
    assert _counts(office.graduate.user)["ScholarshipApplication"] == 1


def test_a_conflicted_person_sees_no_case_and_no_change_in_the_totals(office: Office) -> None:
    office.submitted(new_graduate())
    now = timezone.now()
    before = queries.summary(office.approver, now=now)
    app = _full_case(office)
    add_conflict(app, office.approver)
    with _signed_in(_context(office.approver)):
        after = queries.summary(office.approver, now=now)
    assert after == before
    assert _counts(office.approver)["ScholarshipApplication"] == 1


def test_staff_who_owe_a_review_do_not_read_their_colleagues_first(office: Office) -> None:
    office = scores_shown(office)
    app = office.under_review()
    office.assign(app, office.coordinator, by=person(Role.SCHOLARSHIP_COORDINATOR))
    office.review(app)
    assert _counts(office.coordinator)["ScholarshipReview"] == 0
    office.review(app, office.coordinator)
    assert _counts(office.coordinator)["ScholarshipReview"] == 2


def test_a_removed_reviewer_loses_the_case(office: Office) -> None:
    app = office.under_review()
    assignment = assignment_of(app, office.reviewer)
    with rls_transaction(_context(office.coordinator).as_system()):
        assignment.remove(office.coordinator, seal(app, REASON), timezone.now())
        assignment.save()
    assert _counts(office.reviewer)["ScholarshipApplication"] == 0


def test_nobody_updates_or_deletes_with_their_own_rights(office: Office) -> None:
    _full_case(office)
    for user in (office.coordinator, office.approver, office.reviewer, office.graduate.user):
        tables: tuple[type[models.Model], ...] = (*CASE_TABLES, m.ScholarshipCycle)
        for model in tables:
            column = next(f.column for f in model._meta.concrete_fields if f.column and not f.primary_key)
            with _signed_in(_context(user)):
                assert _touched(partial(_rewrite, model, column)) == 0
                assert _touched(partial(_delete, model)) == 0


def _rewrite(model: type[models.Model], column: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute(f'UPDATE "{model._meta.db_table}" SET "{column}" = "{column}"')  # noqa: S608
        return int(cursor.rowcount)


def _delete(model: type[models.Model]) -> int:
    with connection.cursor() as cursor:
        cursor.execute(f'DELETE FROM "{model._meta.db_table}"')  # noqa: S608
        return int(cursor.rowcount)


def _touched(work: Callable[[], int]) -> int:
    """Rows changed; a refusal changes none."""
    try:
        with transaction.atomic():
            return work()
    except ProgrammingError:
        return 0


@pytest.mark.parametrize("model", APPEND_ONLY, ids=lambda model: model.__name__)
def test_history_is_never_rewritten_even_by_the_system(office: Office, model: type[models.Model]) -> None:
    _full_case(office)
    table = model._meta.db_table
    trigger = dict(_truncate_triggers())[table]
    with rls_transaction(_context(office.coordinator).as_system()), connection.cursor() as cursor:
        # Checks still waiting on the rows made above would keep the table from being altered.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(f'ALTER TABLE "{table}" ENABLE TRIGGER "{trigger}"')
        _refused(lambda: cursor.execute(f'UPDATE "{table}" SET id = id'))  # noqa: S608
        _refused(lambda: cursor.execute(f'DELETE FROM "{table}"'))  # noqa: S608
        _refused(lambda: cursor.execute(f'TRUNCATE "{table}" CASCADE'))


def _truncate_triggers() -> list[tuple[str, str]]:
    with connection.cursor() as cursor:
        return no_truncate_triggers(cursor)


# --- Rows written straight to the tables ----------------------------------------------------------


def _decision(app: Any, by: AppUser, review: Any, **extra: Any) -> m.ScholarshipDecision:
    now = timezone.now()
    values = {
        "application": app,
        "revision_number": app.current_revision,
        "outcome": "APPROVED",
        "decided_by": by,
        "supporting_review": review,
        "decided_at": now,
        "date_precision": "EXACT_TIMESTAMP",
        "source": "PORTAL",
        "reason": seal(app, REASON),
    }
    return m.ScholarshipDecision(**(values | extra))


def _write(user: AppUser, row: models.Model, *, system: bool = False) -> None:
    context = _context(user)
    with _signed_in(context.as_system() if system else context):
        _refused(lambda: row.save(force_insert=True))


def test_a_reviewer_cannot_write_a_decision_on_their_own_review(office: Office) -> None:
    office = scores_shown(office)
    app = office.under_review()
    office.assign(app, office.approver)
    own = office.review(app, office.approver)
    app = fresh(app)
    for system in (False, True):
        _write(office.approver, _decision(app, office.approver, own), system=system)
    other = person(Role.SCHOLARSHIP_APPROVER)
    _write(other, _decision(app, office.approver, own), system=True)


def test_a_conflicted_or_linked_person_cannot_write_a_decision(office: Office) -> None:
    app = office.ready()
    review = latest_review(app)
    conflicted = person(Role.SCHOLARSHIP_APPROVER)
    add_conflict(app, conflicted)
    linked = link_graduate(person(Role.SCHOLARSHIP_APPROVER), office.graduate.id)
    for user in (conflicted, linked):
        for system in (False, True):
            _write(user, _decision(app, user, review), system=system)


def test_a_decision_rests_on_the_current_case(office: Office) -> None:
    app = office.ready()
    review = latest_review(app)
    elsewhere = office.ready(new_graduate())
    _write(office.approver, _decision(app, office.approver, latest_review(elsewhere)))
    _write(office.approver, _decision(app, office.approver, review, revision_number=2))
    _write(
        office.approver,
        _decision(
            app,
            None,  # type: ignore[arg-type]
            None,
            source="HISTORICAL_IMPORT",
            provenance_ref="ledger 4",
        ),
    )
    waiting = office.submitted(new_graduate())
    _write(office.approver, _decision(waiting, office.approver, review))


def test_a_decision_that_is_not_applied_does_not_stand(office: Office) -> None:
    app = office.ready()
    row = _decision(app, office.approver, latest_review(app))

    def write_only_the_decision() -> None:
        with _signed_in(_context(office.approver)):
            row.save(force_insert=True)
            connection.check_constraints()

    _refused(write_only_the_decision)


def test_a_review_replaces_only_the_latest_by_the_same_reviewer(office: Office) -> None:
    second = person(Role.SCHOLARSHIP_REVIEWER)
    app = office.under_review()
    office.assign(app, second)
    first = office.review(app)
    app = fresh(app)
    assignment = assignment_of(app, second)

    def review(**extra: Any) -> m.ScholarshipReview:
        values = {
            "assignment": assignment,
            "application": app,
            "reviewer": second,
            "revision_number": app.current_revision,
            "recommendation": "AWARD",
            "rationale": seal(app, REASON),
        }
        return m.ScholarshipReview(**(values | extra))

    _write(second, review(supersedes=first))
    _write(second, review(reviewer=office.reviewer, assignment=assignment_of(app, office.reviewer)))
    _write(second, review(revision_number=9))
    with _signed_in(_context(second)):
        review().save(force_insert=True)


def test_an_award_needs_the_approval_in_force(office: Office) -> None:
    ready = office.ready()
    approval = office.decide(ready)
    app = fresh(ready)
    declined = office.ready(new_graduate())
    refusal = office.decide(declined, DecisionOutcome.DECLINED)
    for target, decision in ((fresh(declined), refusal.pk), (app, refusal.pk)):
        row = m.ScholarshipAward(application=target, effective_decision_id=decision, created_by=office.coordinator)
        _write(office.coordinator, row, system=True)
    good = m.ScholarshipAward(application=app, effective_decision=approval, created_by=office.coordinator)
    _write(office.coordinator, good)


def test_an_ended_award_and_a_conflict_are_final(office: Office) -> None:
    app = office.approved()
    office.award(app)
    context = _context(office.coordinator).as_system()

    def change(**values: Any) -> int:
        with rls_transaction(context):
            return m.ScholarshipAward.objects.filter(application=app).update(version=models.F("version") + 1, **values)

    assert change(state="ACTIVE", activated_at=timezone.now()) == 1
    _refused(lambda: change(amount_minor=1))
    _refused(lambda: change(activated_at=timezone.now()))
    assert change(state="CANCELLED") == 1
    _refused(lambda: change(state="ACTIVE"))
    assert award_of(app).state == "CANCELLED"


def test_an_application_cannot_be_moved_past_its_evidence(office: Office) -> None:
    app = office.submitted()
    context = _context(office.coordinator).as_system()

    def change(**values: Any) -> None:
        with rls_transaction(context):
            m.ScholarshipApplication.objects.filter(pk=app.pk).update(version=models.F("version") + 1, **values)

    for values in (
        {"state": "DECISION_READY"},
        {"state": "APPROVED"},
        {"course_label": seal(app, "Another course")},
        {"beneficiary_id": new_graduate().id},
        {"received_on": None},
        {"state": "DRAFT"},
    ):
        _refused(partial(change, **values))


@pytest.mark.parametrize(
    ("opens_in", "closes_in", "is_open"), [(0, 0, True), (1, None, False), (None, -1, False)], ids=str
)
def test_the_database_keeps_applications_within_the_dates_of_the_cycle(
    office: Office, opens_in: int | None, closes_in: int | None, is_open: bool
) -> None:
    draft = office.apply()
    today = programme_date(timezone.now())
    dates = {
        name: None if days is None else today + timedelta(days=days)
        for name, days in (("opens_on", opens_in), ("closes_on", closes_in))
    }
    late = new_graduate()

    def start() -> None:
        with _signed_in(_context(late.user)), transaction.atomic():
            _draft(office, late).save(force_insert=True)
            transaction.set_rollback(True)

    def send_in() -> None:
        with rls_transaction(_context(office.graduate.user).as_system()):
            m.ScholarshipApplication.objects.filter(pk=draft.pk).update(
                version=models.F("version") + 1, state="SUBMITTED", received_on=today
            )

    with rls_transaction(_context(office.coordinator).as_system()):
        m.ScholarshipCycle.objects.filter(pk=office.cycle.pk).update(version=models.F("version") + 1, **dates)
    for step in (start, send_in):
        if is_open:
            step()
        else:
            _refused(step)


def test_nobody_writes_the_history_of_an_award(office: Office) -> None:
    app = office.approved()
    award = office.award(app)
    for user in (office.coordinator, office.approver, office.graduate.user):

        def forge(author: AppUser = user) -> None:
            with _signed_in(_context(author)):
                m.AwardTransition.objects.create(
                    award_id=award.pk,
                    sequence=2,
                    action="ACTIVATE",
                    from_state="PENDING_ACTIVATION",
                    to_state="ACTIVE",
                    reason=seal(app, REASON),
                    actor=author,
                    created_at=timezone.now(),
                )

        _refused(forge)


def _draft(office: Office, graduate: Graduate, **extra: Any) -> m.ScholarshipApplication:
    values = {
        "reference_code": f"T-{uuid.uuid4().hex[:12]}",
        "cycle": office.cycle,
        "beneficiary_id": graduate.id,
        "course_label": seal_text(graduate.id, "BSc Law"),
        "source": "PORTAL",
        "created_by": graduate.user,
    }
    return m.ScholarshipApplication(**(values | extra))


def test_a_graduate_writes_only_their_own_portal_applications(office: Office) -> None:
    other = new_graduate()
    row = partial(_draft, office, office.graduate)
    me = office.graduate.user
    _write(me, row(beneficiary_id=other.id))
    _write(me, row(source="STAFF_ENTRY"))
    _write(me, row(created_by=other.user))
    _write(office.coordinator, row(created_by=office.coordinator))
    insider = link_graduate(person(Role.SCHOLARSHIP_COORDINATOR), office.graduate.id)
    _write(insider, row(source="STAFF_ENTRY", created_by=insider))
    with _signed_in(_context(me)), transaction.atomic():
        row().save(force_insert=True)
        transaction.set_rollback(True)


def test_nobody_writes_their_own_assignment(office: Office) -> None:
    office = scores_shown(office)
    app = office.submitted()
    admin = person(Role.SYSTEM_ADMIN)

    def own() -> m.ReviewAssignment:
        return m.ReviewAssignment(application=app, reviewer=admin, assigned_by=admin, assigned_at=timezone.now())

    _write(admin, own())
    refusal = partial(pytest.raises, DatabaseError, match="nobody assigns themselves")
    with _signed_in(_context(admin).as_system()), refusal(), transaction.atomic():
        own().save(force_insert=True)
    assignment = office.assign(app, admin)
    with rls_transaction(_context(office.coordinator).as_system()):
        assignment.remove(office.coordinator, seal(app, REASON), timezone.now())
        assignment.save()
    with _signed_in(_context(admin).as_system()):
        assignment.return_to_review(admin, timezone.now())
        with refusal(), transaction.atomic():
            assignment.save()


def _asks(user: AppUser, app_id: uuid.UUID) -> tuple[bool, list[uuid.UUID] | None]:
    with _signed_in(_context(user)), connection.cursor() as cursor:
        cursor.execute("SELECT app_has_scholarship_conflict(%s), app_recused_scholarship_ids()", [app_id])
        found: tuple[bool, list[uuid.UUID] | None] = cursor.fetchone()
        return found


def test_only_people_who_work_on_scholarships_learn_which_cases_exist(office: Office) -> None:
    app, unknown = office.submitted(), uuid.uuid4()
    former = person(Role.SCHOLARSHIP_REVIEWER)
    for user in (former, office.approver):
        add_conflict(app, user, by=office.coordinator)
    with rls_transaction(_context(office.coordinator).as_system()):
        RoleGrant.objects.filter(user=former).update(revoked_at=timezone.now())
    outsiders = (former, office.graduate.user, person(Role.SCHOOL_LIAISON), person(Role.EVENT_COORDINATOR), person())
    for outsider in outsiders:
        assert _asks(outsider, app.pk) == _asks(outsider, unknown) == (True, None), outsider
    assert _asks(office.approver, app.pk) == (True, [app.pk])
    assert _asks(office.reviewer, app.pk) == (False, [])
    # These read cases and neither recommend nor decide, so only the list answers them.
    for reader in (person(Role.LEADERSHIP_COORDINATOR), person(Role.RECORDS_STEWARD)):
        assert _asks(reader, app.pk) == (True, [])
        assert _counts(reader)["ScholarshipApplication"] == 1


def test_the_private_helpers_answer_nobody(office: Office) -> None:
    app = office.submitted()
    with _signed_in(_context(office.reviewer)), connection.cursor() as cursor:
        with pytest.raises(ProgrammingError), transaction.atomic():
            cursor.execute("SELECT app_scholarship_recusal(%s, %s)", [app.pk, office.approver.pk])
        cursor.execute("SELECT app_has_scholarship_conflict(%s), app_is_system()", [app.pk])
        assert cursor.fetchone() == (False, False)


def test_the_database_and_the_policy_name_the_same_roles() -> None:
    migration = importlib.import_module("apps.scholarships.migrations.0002_scholarships_rls_and_worm")
    for names, action in (
        (migration.MANAGERS, Action.SCHOLARSHIP_MANAGE),
        (migration.RECOMMENDERS, Action.SCHOLARSHIP_RECOMMEND),
        (migration.DECIDERS, Action.SCHOLARSHIP_DECIDE),
        ((*migration.STAFF_READERS, "Scholarship reviewer"), Action.SCHOLARSHIP_VIEW),
    ):
        assert set(names) == {role.value for role in RULES[action].roles}
    assert set(migration.REVIEW_READERS) == {role.value for role in REVIEW_READER_ROLES}


def _own_everything_as_the_probe() -> None:
    """Hand the tables and functions to the ordinary role, as when it also ran the migrations."""
    with connection.cursor() as cursor:
        cursor.execute(f"GRANT CREATE ON SCHEMA public TO {PROBE_ROLE}")
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(
            """
            SELECT format('ALTER TABLE %%I OWNER TO %%I', tablename, %(role)s) FROM pg_tables
            WHERE schemaname = 'public'
            UNION ALL
            SELECT format('ALTER FUNCTION %%s OWNER TO %%I', p.oid::regprocedure, %(role)s) FROM pg_proc p
            WHERE p.pronamespace = 'public'::regnamespace
              AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
            """,
            {"role": PROBE_ROLE},
        )
        for (statement,) in cursor.fetchall():
            cursor.execute(statement)
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


@pytest.mark.parametrize("owns_the_tables", [False, True], ids=["application role", "owner role"])
@pytest.mark.usefixtures("one_transaction_for_several")
def test_the_whole_flow_works_without_rights_beyond_the_policies(office: Office, owns_the_tables: bool) -> None:
    questioning = new_graduate()
    set_status(questioning.id, "Inactive")
    if owns_the_tables:
        _own_everything_as_the_probe()
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL ROLE {PROBE_ROLE}")
        questioned = office.submitted(questioning)
        attest(office.coordinator, questioning.id)
        assert [made.gate_outcome for made in evaluations_of(questioned)] == ["INELIGIBLE", "INELIGIBLE"]
        asked = contests.submit_contest(
            questioning.user,
            questioned.pk,
            evaluation_id=evaluations_of(questioned)[-1].pk,
            reasons=["RECORD_STATUS"],
            statement=REASON,
            now=timezone.now(),
        )
        contests.answer_contest(
            office.approver, asked.pk, ContestState.REASSESSED, note=REASON, expected=match(1), now=timezone.now()
        )
        assert len(evaluations_of(questioned)) == 3
        app = office.approved()
        office.award(app)
        assert queries.get_application(office.coordinator, app.pk, now=timezone.now()).award is not None
        assert len(queries.list_decisions(office.approver, app.pk, now=timezone.now())) == 1
        assert queries.get_application(office.reviewer, app.pk, now=timezone.now()).award is None
        mine = queries.get_portal_application(office.graduate.user, app.pk, now=timezone.now())
        assert mine.award is not None
        assert queries.list_assignments(office.coordinator, app.pk, now=timezone.now()).items
        applications.reconsider_application(
            office.approver,
            app.pk,
            reason=REASON,
            award_action=ReconsiderationAwardAction.HOLD,
            expected=match(fresh(app).version),
            now=timezone.now(),
        )
        office.review(app)
        office.decide(app, DecisionOutcome.DECLINED)
        assert award_of(app).state == "CANCELLED"
        cursor.execute("RESET ROLE")
