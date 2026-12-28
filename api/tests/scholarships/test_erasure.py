"""Erasing a graduate: nothing readable about them stays on their cases, and the facts of each case do."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Sequence
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models import Model, TextField
from django.test import Client
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.sealed_text import seal_text
from apps.donors.models import ApprovedSponsorshipCard
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode
from apps.platform.domain.errors import (
    ConflictError,
    DomainError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from apps.platform.models import IdempotencyRecord
from apps.platform.services.durable_store import FileStore
from apps.platform.services.personal_data import ERASED_TEXT
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.erasure import decide_erasure, request_erasure, run_erasure
from apps.retention.services.legal_holds import place_hold
from apps.scholarships import models as m
from apps.scholarships.adapters.fact_sources import FactSubject, resolve_facts
from apps.scholarships.domain.enums import (
    ApplicationCommand,
    AwardCommand,
    ChecklistStatus,
    ContestState,
    DecisionOutcome,
)
from apps.scholarships.domain.errors import DuplicateApplicationError
from apps.scholarships.domain.facts import Fact
from apps.scholarships.services import applications, awards, contests, queries, reviews
from apps.scholarships.services.case_text import SEALED_TEXT, read_sealed_codes, reveal, seal
from apps.scholarships.services.evaluations import read_details
from tests.concurrency import blocked
from tests.conftest import as_probe, register_scope, sign_in, under
from tests.donors.support import new_sponsorship
from tests.people import give, graduate_scope, new_beneficiary, new_school, staff
from tests.scholarships.support import (
    REASON,
    Graduate,
    Office,
    add_conflict,
    assignment_of,
    attest,
    evaluations_of,
    fresh,
    link_graduate,
    match,
    merge,
    new_graduate,
    new_office,
    person,
    record,
    send,
    set_status,
)

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database", "decisions_open"),
]
WORD = "Zawadi"


@pytest.fixture
def store(tmp_path: Path, settings: Any) -> FileStore:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")
    return FileStore(tmp_path / "controls")


@pytest.fixture
def office(db: None) -> Office:
    return new_office(checklist=["fees"])


def erase(graduate_id: uuid.UUID, store: FileStore) -> None:
    steward, admin = staff(Role.RECORDS_STEWARD), staff(Role.SYSTEM_ADMIN)
    now = timezone.now()
    asked = request_erasure(steward, "beneficiary", graduate_id, "They asked in writing", now=now)
    decided = decide_erasure(admin, asked.pk, approve=True, now=now)
    assert run_erasure(decided.pk, store, now=now).status == "completed"


def rows_about(app: m.ScholarshipApplication) -> Iterable[Model]:
    for model in SEALED_TEXT:
        path = {m.ScholarshipApplication: "pk", m.AwardTransition: "award__application"}.get(model, "application")
        yield from model._default_manager.filter(**{path: app.pk})


def tables_holding(*words: str) -> set[str]:
    """Every table with one of the words in any column, however it is stored."""
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        tables = [name for (name,) in cursor.fetchall()]
        found = set()
        for table in tables:
            cursor.execute(f'SELECT EXISTS (SELECT 1 FROM "{table}" t WHERE t::text ILIKE ANY (%s))', [_like(words)])  # noqa: S608
            if cursor.fetchone()[0]:
                found.add(table)
    return found


def _like(words: Iterable[str]) -> list[str]:
    return [f"%{word}%" for word in words]


def said(app: m.ScholarshipApplication, reader: AppUser) -> list[str]:
    """Every text the pages of a case show."""
    now = timezone.now()
    detail = queries.get_application(reader, app.pk, now=now)
    rows: list[Model | None] = [
        detail.application,
        detail.award,
        *detail.checklist,
        *detail.revisions,
        *detail.assignments,
        *detail.reviews,
        *queries.list_decisions(reader, app.pk, now=now),
    ]
    if detail.award is not None:
        rows += queries.get_award(reader, detail.award.pk, now=now).history
    return [
        text for row in rows if row is not None for field in SEALED_TEXT[type(row)] if (text := getattr(row, field))
    ]


def full_case(office: Office, graduate: Graduate, outcome: DecisionOutcome | None) -> m.ScholarshipApplication:
    """A finished case with ``WORD`` wherever staff and the graduate can write. Withdrawn without an outcome."""
    app = office.apply(graduate, course=f"BSc {WORD}")
    move = partial(applications.transition_application, as_graduate=True, now=timezone.now())
    app = move(graduate.user, app.pk, ApplicationCommand.SUBMIT, expected=match(app.version))
    applications.revise_application(
        office.coordinator,
        app.pk,
        {},
        as_graduate=False,
        summary=f"{WORD} sent a statement",
        checklist=[applications.ChecklistChange("fees", ChecklistStatus.VERIFIED, f"{WORD} file 12")],
        expected=match(app.version),
        now=timezone.now(),
    )
    office.assign(app)
    second, third = person(Role.SCHOLARSHIP_REVIEWER), person(Role.SCHOLARSHIP_REVIEWER)
    office.assign(app, third)
    reviews.recuse_self(
        third, app.pk, reason=f"{WORD} is my cousin", expected=match(fresh(app).version), now=timezone.now()
    )
    office.assign(app, second)
    reviews.remove_reviewer(
        office.coordinator,
        app.pk,
        second.pk,
        reason=f"{WORD} asked",
        expected=match(fresh(app).version),
        now=timezone.now(),
    )
    add_conflict(app, person(Role.SCHOLARSHIP_APPROVER), by=office.coordinator)
    if outcome is None:
        version = queries.get_portal_application(graduate.user, app.pk, now=timezone.now()).application.portal_version
        move(
            graduate.user,
            app.pk,
            ApplicationCommand.WITHDRAW,
            reason=f"{WORD} moved away",
            expected=match(version),
        )
        return fresh(app)
    office.review(app)
    office.decide(app, outcome)
    if outcome is DecisionOutcome.APPROVED:
        office.award(app)
    return fresh(app)


@pytest.mark.parametrize("ending", ["draft", "withdrawn", DecisionOutcome.APPROVED, DecisionOutcome.DECLINED], ids=str)
def test_an_erasure_leaves_facts_and_no_words(office: Office, store: FileStore, ending: str | DecisionOutcome) -> None:
    graduate = new_graduate(f"{WORD} Example")
    other = office.apply(course="BSc Botany")
    if ending == "draft":
        app = office.apply(graduate, course=f"BSc {WORD}")
    else:
        app = full_case(office, graduate, ending if isinstance(ending, DecisionOutcome) else None)
    before = queries.get_application(office.coordinator, app.pk, now=timezone.now())
    assert (before.graduate_name, before.application.course_label) == (f"{WORD} Example", f"BSc {WORD}")
    assert any(WORD in text for text in said(app, office.approver))

    erase(graduate.id, store)

    left = said(app, office.approver)
    assert set(left) == {ERASED_TEXT}
    after = queries.get_application(office.coordinator, app.pk, now=timezone.now())
    assert after.graduate_name == ERASED_TEXT
    facts = ("reference_code", "state", "received_on", "current_revision", "source", "created_at", "version")
    for fact in facts:
        assert getattr(after.application, fact) == getattr(before.application, fact), fact
    assert [row.created_by_id for row in after.revisions] == [row.created_by_id for row in before.revisions]
    assert tables_holding(WORD) == set()
    assert queries.get_application(office.coordinator, other.pk, now=timezone.now()).application.course_label == (
        "BSc Botany"
    )


def test_an_erasure_reaches_a_case_opened_under_the_record_merged_away(office: Office, store: FileStore) -> None:
    source, kept = new_graduate(f"{WORD} One"), new_graduate(f"{WORD} Two")
    app = full_case(office, source, DecisionOutcome.DECLINED)
    merge(source, kept)
    assert queries.get_application(office.coordinator, app.pk, now=timezone.now()).application.course_label == (
        f"BSc {WORD}"
    )
    erase(kept.id, store)
    assert set(said(app, office.approver)) == {ERASED_TEXT}
    assert tables_holding(WORD) == set()


def test_someone_without_a_case_is_erased_and_can_start_none(office: Office, store: FileStore) -> None:
    graduate = new_graduate(f"{WORD} Example")
    erase(graduate.id, store)
    assert tables_holding(WORD) == set()
    with pytest.raises(DomainError):
        office.apply(graduate)


def test_nothing_more_is_written_on_an_open_case_after_the_erasure(office: Office, store: FileStore) -> None:
    app = office.submitted()
    erase(office.graduate.id, store)
    with pytest.raises(ConflictError, match="erased"):
        applications.transition_application(
            office.coordinator,
            app.pk,
            ApplicationCommand.REQUEST_INFORMATION,
            reason=REASON,
            as_graduate=False,
            expected=match(app.version),
            now=timezone.now(),
        )
    assert fresh(app).state == app.state


@pytest.mark.parametrize("on_the_duplicate", [False, True], ids=["own record", "merged record"])
def test_a_legal_hold_keeps_every_word(office: Office, store: FileStore, on_the_duplicate: bool) -> None:
    source, kept = new_graduate("One"), new_graduate("Two")
    app = full_case(office, source, DecisionOutcome.APPROVED)
    words = said(app, office.approver)
    result = evaluations_of(app)[-1]
    merge(source, kept)
    held = source.id if on_the_duplicate else kept.id
    place_hold(staff(Role.RECORDS_STEWARD), "beneficiary", held, "Court order", now=timezone.now())
    with pytest.raises(ConflictError, match="legal retention hold"):
        erase(kept.id, store)
    assert said(app, office.approver) == words
    assert ERASED_TEXT not in words
    with rls_transaction(SYSTEM_CONTEXT):
        reveal([(app.beneficiary_id, result)])
    details = read_details(result)
    assert details is not None
    assert [score["param_id"] for score in details.scores] == ["documents"]


def test_a_started_award_keeps_what_its_graduate_shares_with_a_donor() -> None:
    office, world = new_office(), new_sponsorship()
    card = world.published()
    graduate_scope(world.person)
    adult = Graduate(world.person.pk, world.person.full_name, link_graduate(world.user, world.person.pk))
    with rls_transaction(SYSTEM_CONTEXT):
        own_access = RoleGrant.objects.get(user=adult.user, scope_type=ScopeType.GRADUATE.value)
    with under(own_access):
        app = office.submitted(adult)
    office.assign(app)
    office.review(app)
    office.decide(app)
    award = office.award(app)
    awards.transition_award(
        office.coordinator,
        award.pk,
        AwardCommand.ACTIVATE,
        reason=REASON,
        expected=match(award.version),
        now=timezone.now(),
    )
    steward = staff(Role.RECORDS_STEWARD)
    with pytest.raises(ConflictError, match="legal retention hold"):
        request_erasure(steward, "beneficiary", world.person.pk, "They asked in writing", now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        kept = ApprovedSponsorshipCard.objects.select_related("consent").get(pk=card.pk)
    assert (kept.approved_narrative, kept.revoked_at) == (card.approved_narrative, None)
    assert kept.consent.granted_scopes_json == card.consent.granted_scopes_json


# --- How a result was made up ---------------------------------------------------------------------

# Words that only a result's points and reasons, or an applicant's choice among those reasons, are written with.
DETAILS = ("SCORED", "NOT_MET", "RECORD_STATUS")


def _shown(app: m.ScholarshipApplication, reader: AppUser) -> tuple[dict[str, Any], dict[str, Any]]:
    """How the shortlist and the list of requests show a case."""
    client = sign_in(reader)
    pages = (f"/api/v1/scholarship-cycles/{app.cycle_id}/shortlist", "/api/v1/scholarship-contests")
    rows = []
    for page in pages:
        answer = client.get(page)
        assert answer.status_code == 200, answer.content
        rows += [row for row in answer.json()["items"] if row["application_id"] == str(app.pk)]
    listed, asked = rows
    return listed, asked


def _kept(app: m.ScholarshipApplication) -> tuple[list[Any], list[Any]]:
    with rls_transaction(SYSTEM_CONTEXT):
        results = m.EligibilityEvaluation.objects.filter(application=app).order_by("evaluation_sequence")
        decided = m.ScholarshipDecision.objects.filter(application=app)
        return (
            list(results.values("gate_outcome", "total_score_bps", "evaluation_sequence", "rubric_version_id")),
            list(decided.values("outcome", "decided_by_id")),
        )


@pytest.mark.usefixtures("probe_role")
@pytest.mark.parametrize("is_merged", [False, True], ids=["own record", "merged record"])
def test_an_erasure_removes_how_a_result_was_made_up(office: Office, store: FileStore, is_merged: bool) -> None:
    graduate = new_graduate()
    app = _contested(office, graduate, reasons=["RECORD_STATUS"], outcome=DecisionOutcome.DECLINED)
    kept = graduate
    if is_merged:
        kept = new_graduate()
        merge(graduate, kept)
    reader = person(Role.SCHOLARSHIP_APPROVER)
    listed, asked = _shown(app, reader)
    assert [score["points_bps"] for score in listed["parameter_scores"]] == [10_000]
    assert (listed["reason_codes"], asked["reasons"]) == (["beneficiary.status:NOT_MET"], ["RECORD_STATUS"])
    assert not listed["details_removed"]
    assert not asked["details_removed"]
    before = _kept(app)
    results, decisions = before
    assert decisions
    assert tables_holding(*DETAILS) == set()

    erase(kept.id, store)

    assert _kept(app) == before
    listed, asked = _shown(app, reader)
    assert listed["details_removed"]
    assert asked["details_removed"]
    assert listed["parameter_scores"] == listed["reason_codes"] == asked["reasons"] == []
    assert listed["total_score_bps"] == results[-1]["total_score_bps"]
    with pytest.raises(NotFoundError):
        contests.eligibility_summary(graduate.user, app.pk, now=timezone.now())
    assert tables_holding(*DETAILS) == set()
    with as_probe(SYSTEM_CONTEXT):
        rows: list[Model] = [
            *m.EligibilityEvaluation.objects.filter(application=app),
            *m.EligibilityContestRequest.objects.filter(application=app),
        ]
        reveal((graduate.id, row) for row in rows)
    assert len(rows) == len(results) + 1
    assert {getattr(row, field) for row in rows for field in SEALED_TEXT[type(row)]} == {ERASED_TEXT}


@pytest.mark.usefixtures("probe_role")
def test_only_an_erasure_removes_how_a_result_was_made_up(office: Office) -> None:
    app = _contested(office)
    score = evaluations_of(app)[-1]
    with rls_transaction(SYSTEM_CONTEXT):
        [asked] = m.EligibilityContestRequest.objects.filter(application=app)
    for row, field in ((score, "sealed_details"), (asked, "sealed_reasons")):
        for value in ("", seal(app, "nothing")):
            # Row security leaves out rows nobody may change, and a guard refuses the rest.
            with suppress(DatabaseError), transaction.atomic(), as_probe(SYSTEM_CONTEXT):
                type(row)._default_manager.filter(pk=row.pk).update(**{field: value})
            with rls_transaction(SYSTEM_CONTEXT):
                stored = type(row)._default_manager.values_list(field, flat=True).get(pk=row.pk)
            assert stored == getattr(row, field)


INCOME = "attestation.household_income_band"


def _income(graduate_id: uuid.UUID) -> object:
    subject = FactSubject(graduate_id)
    return resolve_facts([subject])[subject].get(INCOME)


def _attestations(graduate_id: uuid.UUID) -> list[m.BeneficiaryFactAttestation]:
    return list(m.BeneficiaryFactAttestation.objects.filter(beneficiary=graduate_id).order_by("effective_on"))


@pytest.mark.usefixtures("probe_role")
@pytest.mark.parametrize("is_merged", [False, True], ids=["own record", "merged record"])
def test_an_erasure_removes_what_staff_attested(office: Office, store: FileStore, is_merged: bool) -> None:
    graduate, client = new_graduate(), sign_in(office.coordinator)
    path = f"beneficiaries/{graduate.id}/fact-attestations"
    for day, value in (("2026-01-05", "band_2"), ("2026-01-06", "band_4")):
        body = {"fact_key": INCOME, "value": value, "effective_on": day, "evidence_note": REASON}
        answer = send(client, "POST", path, body)
        assert answer.status_code == 201, answer.content
    kept = graduate
    if is_merged:
        kept = new_graduate()
        merge(graduate, kept)
    assert _income(kept.id) == Fact("band_4")
    assert tables_holding("band_2", "band_4", REASON) == set()
    with rls_transaction(SYSTEM_CONTEXT):
        receipts = IdempotencyRecord.objects.filter(path__contains=path)
        assert (len(receipts), "" in {receipt.request_hash for receipt in receipts}) == (2, False)

    erase(kept.id, store)

    assert _income(kept.id) is _income(graduate.id) is None
    with as_probe(SYSTEM_CONTEXT):
        rows = _attestations(graduate.id)
        assert read_sealed_codes([(row.beneficiary_id, row.sealed_value) for row in rows]) == [None, None]
    assert [(row.fact_key, row.attested_by_id, row.coded_value_json) for row in rows] == [
        (INCOME, office.coordinator.pk, None)
    ] * 2
    # A request is short enough to be guessed from a digest that covers nothing secret.
    with rls_transaction(SYSTEM_CONTEXT):
        assert {receipt.request_hash for receipt in IdempotencyRecord.objects.filter(path__contains=path)} == {""}


def test_a_legal_hold_keeps_what_staff_attested(office: Office, store: FileStore) -> None:
    graduate = new_graduate()
    attest(office.coordinator, graduate.id, "band_4", fact_key=INCOME)
    place_hold(staff(Role.RECORDS_STEWARD), "beneficiary", graduate.id, "Court order", now=timezone.now())
    with pytest.raises(ConflictError, match="legal retention hold"):
        erase(graduate.id, store)
    assert _income(graduate.id) == Fact("band_4")


@pytest.mark.usefixtures("probe_role")
def test_only_an_erasure_removes_what_staff_attested(office: Office) -> None:
    graduate = new_graduate()
    attest(office.coordinator, graduate.id, "band_4", fact_key=INCOME)
    for change in ({"sealed_value": ""}, {"sealed_value": seal_text(graduate.id, "nothing")}, {"fact_key": "gone"}):
        with suppress(DatabaseError), transaction.atomic(), as_probe(SYSTEM_CONTEXT):
            m.BeneficiaryFactAttestation.objects.filter(beneficiary=graduate.id).update(**change)
        assert _income(graduate.id) == Fact("band_4")


def test_an_attested_value_is_as_long_for_everyone(office: Office) -> None:
    graduate = new_graduate()
    attest(office.coordinator, graduate.id, "none")
    attest(office.coordinator, graduate.id, "partial")
    attest(office.coordinator, graduate.id, 5000, fact_key="attestation.community_service_hours")
    with rls_transaction(SYSTEM_CONTEXT):
        assert len({len(row.sealed_value) for row in _attestations(graduate.id)}) == 1


def test_what_is_sealed_about_a_result_is_as_long_for_everyone(office: Office) -> None:
    """Its length would otherwise still tell who had more reasons or missing facts after an erasure."""
    eligible, not_eligible = new_graduate(), new_graduate()
    set_status(not_eligible.id, "Inactive")
    for graduate in (eligible, not_eligible):
        office.submitted(graduate)
    with rls_transaction(SYSTEM_CONTEXT):
        details = m.EligibilityEvaluation.objects.values_list("sealed_details", flat=True)
        facts = m.ApplicationFactSnapshot.objects.values_list("sealed_inputs_token", flat=True)
        assert (len(details), len({len(text) for text in details})) == (2, 1)
        assert len({len(text) for text in facts}) == 1


# --- What is stored -------------------------------------------------------------------------------


def test_every_text_about_a_case_is_stored_sealed(office: Office) -> None:
    """A new text column has to be sealed, or named here with why it says nothing about the graduate."""
    app = full_case(office, new_graduate(), DecisionOutcome.APPROVED)
    for model, fields in SEALED_TEXT.items():
        assert {field.name for field in model._meta.fields if isinstance(field, TextField)} == set(fields)
    with rls_transaction(SYSTEM_CONTEXT):
        for row in rows_about(app):
            for field in SEALED_TEXT[type(row)]:
                stored = getattr(row, field)
                assert stored == "" or (stored.startswith("gAAAA") and REASON not in stored)
    assert tables_holding(REASON, WORD) == set()


def _plain(row: Model, field: str) -> Callable[[], object]:
    values = {f.attname: getattr(row, f.attname) for f in row._meta.concrete_fields}
    return lambda: type(row)(**(values | {"id": uuid.uuid4(), field: "Readable"})).save(force_insert=True)


def _contested(
    office: Office,
    graduate: Graduate | None = None,
    *,
    reasons: Sequence[str] = (),
    outcome: DecisionOutcome = DecisionOutcome.APPROVED,
) -> m.ScholarshipApplication:
    """A finished case whose result was questioned and answered."""
    graduate = graduate or new_graduate()
    set_status(graduate.id, "Inactive")
    app = full_case(office, graduate, outcome)
    summary = contests.eligibility_summary(graduate.user, app.pk, now=timezone.now())
    assert summary.evaluation_id is not None
    asked = contests.submit_contest(
        graduate.user,
        app.pk,
        evaluation_id=summary.evaluation_id,
        reasons=reasons,
        statement=REASON,
        now=timezone.now(),
    )
    fresh_eyes = person(Role.SCHOLARSHIP_APPROVER)
    contests.answer_contest(
        fresh_eyes, asked.pk, ContestState.UPHELD, note=REASON, expected=match(1), now=timezone.now()
    )
    return app


def test_the_database_stores_no_readable_text_about_a_case(office: Office) -> None:
    app = _contested(office)
    checked = set()
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        # Only the column rules are under test, so the guards that would refuse a copied row stand aside.
        cursor.execute("SET LOCAL session_replication_role = replica")
        # A row that already has text in the column, when there is one, meets every other rule of the table.
        examples = {
            (type(row), field): row
            for row in rows_about(app)
            for field in SEALED_TEXT[type(row)]
            if getattr(row, field) or field == "provenance_ref"
        }
        for (model, field), row in examples.items():
            with pytest.raises(IntegrityError, match="_text_sealed"), transaction.atomic():
                _plain(row, field)()
            checked.add((model, field))
        cursor.execute("SET LOCAL session_replication_role = origin")
    wanted = {(model, field) for model, fields in SEALED_TEXT.items() for field in fields}
    assert wanted - checked == {(m.ScholarshipApplication, "withdrawal_reason")}


def test_a_search_finds_a_graduate_by_name_and_code_and_never_by_course(office: Office) -> None:
    graduate = new_graduate(f"{WORD} Example")
    app = office.apply(graduate, course="BSc Botany")
    client = sign_in(office.coordinator)

    def found(text: str) -> list[str]:
        answer = client.get("/api/v1/scholarship-applications", {"search": text})
        assert answer.status_code == 200, answer.content
        return [row["id"] for row in answer.json()["items"]]

    for text in (WORD, record(graduate).kh_code, app.reference_code):
        assert found(text) == [str(app.pk)], text
    assert found("Botany") == found("gAAAA") == []


# --- Whose scope and whose case it is -------------------------------------------------------------


def test_the_database_ties_a_graduates_scope_to_their_record(office: Office) -> None:
    row = new_beneficiary(new_school(), f"{WORD} Example")
    node = graduate_scope(new_beneficiary(new_school()))
    event = register_scope(ScopeType.EVENT, "Nakuru 2027")

    def register(name: str, record_id: uuid.UUID | None) -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            ScopeNode.register(
                ScopeType.GRADUATE, name, parent=None, created_by=None, now=timezone.now(), record_id=record_id
            )

    def change(pk: uuid.UUID, **values: Any) -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            ScopeNode.objects.filter(pk=pk).update(**values)

    for attempt in (
        partial(register, row.full_name, row.pk),
        partial(register, row.kh_code, None),
        partial(register, "NOBODY-1", uuid.uuid4()),
        partial(change, node.pk, name=WORD),
        partial(change, node.pk, kind="EVENT"),
        partial(change, event.pk, kind="GRADUATE"),
    ):
        with pytest.raises(DatabaseError) as refusal, transaction.atomic():
            attempt()
        assert getattr(refusal.value.__cause__, "sqlstate", "") in {"42501", "23514"}
    register(row.kh_code, row.pk)


def test_a_case_needs_a_registered_beneficiary(office: Office) -> None:
    gone, kept = new_graduate(), new_graduate()
    merge(gone, kept)

    def enter(graduate_id: uuid.UUID) -> m.ScholarshipApplication:
        return applications.create_application(
            office.coordinator,
            as_graduate=False,
            cycle_id=office.cycle.pk,
            graduate_id=graduate_id,
            course_label="BSc Law",
            now=timezone.now(),
        )

    archived = new_beneficiary(new_school(), archived_at=timezone.now(), archive_reason="Left")
    for unknown in (uuid.uuid4(), archived.pk):
        with pytest.raises(ValidationError, match="registered graduate"):
            enter(unknown)
    with pytest.raises(ValidationError, match="merged"):
        enter(gone.id)
    # Staff can enter a case for someone who has no account of their own.
    assert enter(new_beneficiary(new_school()).pk).state == "DRAFT"


def test_one_person_applies_once_in_a_cycle_under_all_their_records(office: Office) -> None:
    source, kept = new_graduate(), new_graduate()
    office.apply(source)
    merge(source, kept)
    with pytest.raises(DuplicateApplicationError):
        office.apply(kept)


def _by_merged_access(office: Office, app: m.ScholarshipApplication) -> AppUser:
    """Access as the kept record, while the case is under the one merged into it."""
    kept, judge = new_graduate(), person(Role.SCHOLARSHIP_REVIEWER)
    link_graduate(judge, kept.id)
    merge(office.graduate, kept)
    return AppUser.objects.get(pk=judge.pk)


def _by_linked_account(office: Office, app: m.ScholarshipApplication) -> AppUser:
    """No access as a graduate at all, only the account linked to the record."""
    judge = person(Role.SCHOLARSHIP_REVIEWER)
    row = record(office.graduate)
    give(judge, Role.GRADUATE, row.school)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(user=judge)
    return AppUser.objects.get(pk=judge.pk)


@pytest.mark.parametrize("related", [_by_merged_access, _by_linked_account])
def test_nobody_judges_their_own_case_whichever_record_it_is_under(
    office: Office, related: Callable[[Office, m.ScholarshipApplication], AppUser]
) -> None:
    app = office.submitted()
    judge = related(office, app)
    with pytest.raises(DomainError):
        office.assign(app, judge)
    with pytest.raises((DomainError, PermissionDeniedError)):
        queries.get_application(judge, app.pk, now=timezone.now())
    client: Client = sign_in(judge)
    listed = client.get("/api/v1/scholarship-applications")
    assert str(app.pk) not in listed.content.decode()
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute("SELECT app_scholarship_recusal(%s, %s)", [app.pk, judge.pk])
        assert cursor.fetchone()[0] is True


# --- Requests sent again --------------------------------------------------------------------------


type Sent = Callable[[], Any]


def _recommendation_and_award(office: Office, graduate: Graduate) -> list[Sent]:
    """An award that never starts, so no seven years apply."""
    app = office.under_review(graduate)
    clients = {user.pk: sign_in(user) for user in (office.reviewer, office.coordinator)}
    done: list[Sent] = []

    def ask(user: AppUser, method: str, path: str, body: object, version: int) -> Any:
        again = partial(send, clients[user.pk], method, path, body, version=version, key=uuid.uuid4().hex)
        done.append(again)
        first = again()
        assert first.status_code in (200, 201), (path, first.content)
        return first.json()

    assignment = assignment_of(app, office.reviewer)
    recommendation = {
        "recommendation": "AWARD",
        "rationale": REASON,
        "case_revision": app.current_revision,
        "expected_application_version": app.version,
    }
    ask(office.reviewer, "POST", f"review-assignments/{assignment.pk}/reviews", recommendation, assignment.version)
    office.decide(app)
    give = {"application_id": app.pk, "reason": REASON}
    given = ask(office.coordinator, "POST", "scholarship-awards", give, fresh(app).version)
    award = f"scholarship-awards/{given['id']}"
    changed = ask(office.coordinator, "PATCH", award, {"conditions": "Pass each term."}, given["version"])
    cancel = {"action": "CANCEL", "reason": REASON}
    ask(office.coordinator, "POST", f"{award}/transition", cancel, changed["version"])
    return done


def _answer_to_a_request(office: Office, graduate: Graduate) -> list[Sent]:
    set_status(graduate.id, "Inactive")
    app = office.submitted(graduate)
    asked = contests.submit_contest(
        graduate.user,
        app.pk,
        evaluation_id=evaluations_of(app)[-1].pk,
        reasons=["RECORD_STATUS"],
        statement=REASON,
        now=timezone.now(),
    )
    path, body = f"scholarship-contests/{asked.pk}/answer", {"outcome": "upheld", "note": REASON}
    again = partial(send, sign_in(office.approver), "POST", path, body, version=asked.version, key=uuid.uuid4().hex)
    first = again()
    assert first.status_code == 200, first.content
    return [again]


@pytest.mark.parametrize("ask", [_recommendation_and_award, _answer_to_a_request])
def test_a_request_about_a_case_is_a_conflict_once_its_applicant_is_erased(
    store: FileStore, ask: Callable[[Office, Graduate], list[Sent]]
) -> None:
    office, kept = new_office(), new_graduate()
    about_erased, about_kept = ask(office, office.graduate), ask(office, kept)
    erase(office.graduate.id, store)
    for again in about_erased:
        answer = again()
        assert (answer.status_code, answer.json().get("error", {}).get("code")) == (409, "idempotency_conflict")
    assert [again().headers.get("Idempotent-Replayed") for again in about_kept] == ["true"] * len(about_kept)


# --- Together -------------------------------------------------------------------------------------


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_a_case_started_during_an_erasure_is_refused_and_leaves_no_words(store: FileStore) -> None:
    office = new_office()
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.select_for_update().get(pk=office.graduate.id)
        started = blocked(partial(office.apply, course=f"BSc {WORD}"))
        erase(office.graduate.id, store)
    assert isinstance(started(), DomainError)
    assert tables_holding(WORD) == set()


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_an_erasure_during_a_new_case_waits_and_then_reaches_it(store: FileStore) -> None:
    office = new_office()
    with rls_transaction(SYSTEM_CONTEXT):
        app = office.apply(course=f"BSc {WORD}")
        erased = blocked(partial(erase, office.graduate.id, store))
    assert erased() is None
    assert set(said(app, office.coordinator)) == {ERASED_TEXT}
