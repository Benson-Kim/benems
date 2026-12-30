"""Expired grants, legal holds and two-step erasure."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.utils import timezone

from apps.identity.domain.policy import Action
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AccessRequest, AppUser, Invitation, RoleGrant, UserSession
from apps.identity.services.custody import require_settled
from apps.identity.services.grants import disable_user
from apps.identity.services.restore import record_tombstone
from apps.imports.models import ImportBatch, ImportRow, SourceIdentity
from apps.imports.services.batches import key_digest
from apps.imports.services.people import rows_about
from apps.platform.domain.errors import ConflictError, DomainError, PermissionDeniedError
from apps.platform.models import AuditEvent, IdempotencyRecord, OutboxMessage, RestoreTombstone
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.durable_store import FileStore
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import Page
from apps.platform.services.personal_data import PersonalData, PersonalDataRegistry, Subject, registry
from apps.platform.services.restore_controls import KEY_PREFIX
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import ErasureRequest, LegalHold, SubjectKey
from apps.retention.services import grant_expiry, purge
from apps.retention.services.erasure import (
    decide_erasure,
    replay_erasure,
    request_erasure,
    require_not_erased,
    run_erasure,
)
from apps.retention.services.grant_expiry import expire_grants
from apps.retention.services.legal_holds import list_holds, place_hold, release_hold, visible_reason
from apps.retention.services.purge import purge_expired
from apps.retention.services.subject_keys import SubjectTextSealer, destroy_subject_key, reseal_subject_keys
from tests.conftest import change_account, grant, sign_in
from tests.test_database_security import _run_together

pytestmark = [pytest.mark.django_db]
MakeUser = Callable[..., AppUser]
SEALER = SubjectTextSealer()


@pytest.fixture
def store(tmp_path: Path, settings: Any) -> FileStore:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")
    return FileStore(tmp_path / "controls")


@pytest.fixture
def admins(make_user: MakeUser) -> tuple[AppUser, AppUser]:
    return make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN)


# Grant expiry


def _seasonal(user: AppUser, ends: datetime) -> RoleGrant:
    return grant(
        user, Role.RETREAT_COORDINATOR, ScopeType.ORGANIZATION, valid_from=ends - timedelta(days=14), valid_until=ends
    )


def test_a_seasonal_grant_is_closed_at_its_exact_end(make_user: MakeUser) -> None:
    user = make_user()
    ends = timezone.now() + timedelta(days=1)
    seasonal = _seasonal(user, ends)
    permanent = grant(user, Role.SCHOOL_LIAISON)
    sign_in(user)
    user.refresh_from_db()
    revision = user.authorization_revision
    assert expire_grants(now=ends - timedelta(microseconds=1)).grants == 0
    summary = expire_grants(now=ends)
    assert (summary.users, summary.grants, summary.sessions) == (1, 1, 1)
    seasonal.refresh_from_db()
    permanent.refresh_from_db()
    user.refresh_from_db()
    assert (seasonal.revoked_at, permanent.revoked_at) == (ends, None)
    assert user.authorization_revision > revision
    assert UserSession.objects.get(user=user).revoked_reason == "grant_expired"


def test_running_the_expiry_twice_changes_nothing_more(make_user: MakeUser) -> None:
    ends = timezone.now()
    user = make_user()
    _seasonal(user, ends)
    expire_grants(now=ends)
    user.refresh_from_db()
    before = (user.authorization_revision, AuditEvent.objects.count(), OutboxMessage.objects.count())
    assert expire_grants(now=ends + timedelta(hours=1)).grants == 0
    call_command("kh_expire_grants")
    user.refresh_from_db()
    assert (user.authorization_revision, AuditEvent.objects.count(), OutboxMessage.objects.count()) == before


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_expiry_runs_at_once_close_each_grant_once(make_user: MakeUser) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    now = timezone.now()
    for _ in range(3):
        _seasonal(make_user(), now)
    closed = _run_together(3, lambda _: str(expire_grants(now=now).grants))
    assert sum(map(int, closed)) == 3
    assert AuditEvent.objects.filter(action="grant.expire").count() == 3


# Erasure


def _approved(admins: tuple[AppUser, AppUser], subject: AppUser, now: datetime) -> ErasureRequest:
    if subject.is_active:
        disable_user(admins[0], subject.pk, "Left", now=now)
    request = request_erasure(admins[0], "user", subject.pk, "They asked in writing", now=now)
    return decide_erasure(admins[1], request.pk, approve=True, now=now)


def _leave_traces(user: AppUser) -> None:
    """One record in every place that can repeat what someone typed or who they are."""
    now = timezone.now()
    AccessRequest.objects.create(
        requester=user, kind="access", path="/documents", reason="I am Zawadi and need this", created_at=now
    )
    IdempotencyRecord.objects.create(
        actor_id=user.pk,
        key="k",
        method="POST",
        path="/x",
        request_hash="0" * 64,
        status_code=200,
        response_body={"email": user.email},
        expires_at=now + timedelta(days=1),
    )
    enqueue_outbox_event("identity.invited", {"email": user.email})
    batch = ImportBatch.objects.create(kind="beneficiary", source="register", uploaded_by=user)
    ImportRow.objects.create(
        batch=batch, row_number=1, source_key="B-1", values={"full_name": "Zawadi Example"}, target_id=user.pk
    )
    ImportRow.objects.create(batch=batch, row_number=2, source_key="B-2", values={"note": f"see {user.email}"})
    # Never previewed, so nothing links it to the person except the key they are already known by.
    ImportRow.objects.create(
        batch=batch,
        row_number=3,
        source_key="B-1",
        key_digest=key_digest("beneficiary", "register", "B-1"),
        values={"full_name": "Zawadi Example"},
    )
    SourceIdentity.objects.create(
        kind="beneficiary",
        source="register",
        key_digest=key_digest("beneficiary", "register", "B-1"),
        target_id=user.pk,
        batch=batch,
    )


def _everything_stored() -> str:
    from django.apps import apps

    return "\n".join(str(row) for model in apps.get_models() for row in model._default_manager.values())


def test_erasure_leaves_no_trace_and_the_audit_chain_valid(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore
) -> None:
    user = make_user(Role.SCHOOL_LIAISON, email="zawadi@example.invalid")
    change_account(user, display_name="Zawadi Example", member_id="KH-000123")
    user.refresh_from_db()
    _leave_traces(user)
    token = SEALER.seal("user", user.pk, "Zawadi's note")
    now = timezone.now()
    assert "zawadi" in _everything_stored().lower()
    done = run_erasure(_approved(admins, user, now).pk, store, now=now)

    assert done.status == "completed"
    stored = _everything_stored().lower()
    assert "zawadi" not in stored
    assert "kh-000123" not in stored
    assert SEALER.unseal("user", user.pk, token) is None
    assert verify_audit_chain()[1] is None
    # The rows other records point at stay in place.
    assert AppUser.objects.filter(pk=user.pk, is_active=False).exists()
    assert RoleGrant.objects.filter(user=user).exists()
    assert SourceIdentity.objects.get().erased
    assert OutboxMessage.objects.filter(event_type="identity.invited", status="pending").count() == 0


def test_other_people_are_untouched(make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore) -> None:
    user, other = make_user(), make_user(email="other@example.invalid")
    _leave_traces(user)
    AccessRequest.objects.create(requester=other, kind="access", path="/documents", reason="Mine alone here")
    now = timezone.now()
    run_erasure(_approved(admins, user, now).pk, store, now=now)
    other.refresh_from_db()
    assert other.email == "other@example.invalid"
    assert AccessRequest.objects.get(requester=other).reason == "Mine alone here"


def test_the_erasure_is_recorded_outside_before_anything_is_erased(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore
) -> None:
    user = make_user(email="amani@example.invalid")
    now = timezone.now()
    request = _approved(admins, user, now)

    class Unreachable(FileStore):
        def put_once(self, key: str, body: bytes, *, retain_until: datetime | None = None) -> None:
            raise ConnectionError

    with pytest.raises(ConnectionError):
        run_erasure(request.pk, Unreachable(store.root), now=now)
    user.refresh_from_db()
    request.refresh_from_db()
    assert (user.email, request.status) == ("amani@example.invalid", "recorded")
    call_command("kh_run_erasures")
    user.refresh_from_db()
    assert user.email.endswith("@erased.invalid")
    control = RestoreTombstone.objects.get(control_type="subject_erased")
    assert store.read(f"{KEY_PREFIX}{control.pk}.json")
    # Running it again changes nothing.
    events = AuditEvent.objects.count()
    run_erasure(request.pk, store, now=now)
    assert AuditEvent.objects.count() == events


def test_stored_replies_to_and_about_the_person_are_erased(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore
) -> None:
    user, staff, now = make_user(), make_user(), timezone.now()
    for actor, path in ((user, "/threads"), (staff, f"/people/{user.pk}/notes"), (staff, "/people/other/notes")):
        IdempotencyRecord.objects.create(
            actor_id=actor.pk,
            key=path,
            method="POST",
            path=path,
            request_hash="0" * 64,
            status_code=201,
            response_body={"text": "Private words"},
            expires_at=now + timedelta(days=1),
        )
    run_erasure(_approved(admins, user, now).pk, store, now=now)
    left = IdempotencyRecord.objects.filter(response_body={"text": "Private words"})
    assert [record.path for record in left] == ["/people/other/notes"]


def test_the_reason_kept_with_an_old_revocation_is_erased(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore
) -> None:
    user, other, now = make_user(Role.SCHOOL_LIAISON), make_user(Role.SCHOOL_LIAISON), timezone.now()
    for person in (user, other):
        held = RoleGrant.objects.get(user=person)
        record_tombstone(RestoreTombstone.ControlType.GRANT_REVOKED, held.pk, "Private words", now=now)
    run_erasure(_approved(admins, user, now).pk, store, now=now)
    kept = RestoreTombstone.objects.get(reason="Private words")
    assert kept.target_id == RoleGrant.objects.get(user=other).pk


def _invite(email: str, now: datetime, **fields: Any) -> Invitation:
    invitation = Invitation.objects.create(
        email=email,
        token_digest=uuid.uuid4().hex,
        intended_role=Role.SCHOOL_LIAISON.value,
        scope_type=ScopeType.ORGANIZATION.value,
        approval_reason="Private words",
        created_at=now,
        expires_at=now + timedelta(days=7),
        **fields,
    )
    enqueue_outbox_event("identity.invitation_issued", {"invitation_id": str(invitation.pk), "email": email})
    return invitation


def test_an_unused_invitation_ends_with_the_erasure(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore
) -> None:
    user, now = make_user(email="amani@example.invalid"), timezone.now()
    used, unused = _invite(user.email, now, consumed_at=now, consumed_user=user), _invite(user.email, now)
    run_erasure(_approved(admins, user, now).pk, store, now=now)
    used.refresh_from_db()
    unused.refresh_from_db()
    assert used.revoked_at is None
    assert unused.revoked_at is not None


def test_a_backup_older_than_the_account_gives_up_the_invitation_too(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    email, now = "amani@example.invalid", timezone.now()
    user, other = make_user(email=email), _invite("other@example.invalid", now)
    invitation = _invite(email, now, consumed_at=now, consumed_user=user)
    run_erasure(_approved(admins, user, now).pk, store, now=now)

    # As the backup has it: invited, but without an account.
    monkeypatch.setitem(registry._loaders, "user", lambda subject_id: None)
    SubjectKey.objects.all().delete()
    Invitation.objects.filter(pk=invitation.pk).update(
        email=email, approval_reason="Private words", consumed_at=None, consumed_user=None
    )
    enqueue_outbox_event("identity.invitation_issued", {"invitation_id": str(invitation.pk), "email": email})
    batch = ImportBatch.objects.create(kind="beneficiary", source="register", uploaded_by=admins[0])
    ImportRow.objects.create(batch=batch, row_number=1, values={"note": f"Write to {email}"})
    control = RestoreTombstone.objects.get(control_type="subject_erased")
    with rls_transaction(SYSTEM_CONTEXT):
        assert replay_erasure(control, now)
    assert "amani" not in _everything_stored()
    invitation.refresh_from_db()
    other.refresh_from_db()
    assert invitation.revoked_at is not None
    assert (other.email, other.revoked_at) == ("other@example.invalid", None)


def test_records_merged_into_a_person_are_erased_with_them(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    survivor, duplicate = make_user(email="amani@example.invalid"), make_user(email="amani2@example.invalid")
    helper, now = make_user(Role.RECORDS_STEWARD), timezone.now()
    person = Subject("user", survivor.pk, merged=frozenset({duplicate.pk}))
    monkeypatch.setitem(registry._loaders, "user", lambda subject_id: person)
    tokens = [(item.pk, SEALER.seal("user", item.pk, "A note")) for item in (survivor, duplicate)]
    hold = place_hold(helper, "user", duplicate.pk, "Court order", now=now)
    disable_user(admins[0], survivor.pk, "Left", now=now)
    with pytest.raises(ConflictError, match="legal retention hold"):
        request_erasure(admins[0], "user", survivor.pk, "They asked in writing", now=now)
    release_hold(helper, hold.pk, now=now)
    survivor.refresh_from_db()
    request = _approved(admins, survivor, now)
    hold = place_hold(helper, "user", duplicate.pk, "Court order", now=now)
    with pytest.raises(PermissionDeniedError, match="Someone else"):
        release_hold(admins[0], hold.pk, now=now)
    with pytest.raises(ConflictError, match="legal retention hold"):
        run_erasure(request.pk, store, now=now)
    release_hold(helper, hold.pk, now=now)

    run_erasure(request.pk, store, now=now)
    for subject_id, token in tokens:
        assert AppUser.objects.get(pk=subject_id).email.endswith("@erased.invalid")
        assert SEALER.unseal("user", subject_id, token) is None

    ErasureRequest.objects.update(status="recorded")
    with pytest.raises(ConflictError, match="already begun"):
        place_hold(helper, "user", duplicate.pk, "Court order", now=now)

    # A backup from before the merge does not know that the two were one person.
    monkeypatch.setitem(registry._loaders, "user", lambda subject_id: Subject("user", subject_id))
    change_account(duplicate, email="amani2@example.invalid")
    SubjectKey.objects.all().delete()
    control = RestoreTombstone.objects.get(control_type="subject_erased")
    with rls_transaction(SYSTEM_CONTEXT):
        assert replay_erasure(control, now)
    duplicate.refresh_from_db()
    assert duplicate.email.endswith("@erased.invalid")


def test_records_cannot_be_joined_once_an_erasure_has_begun(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore
) -> None:
    user, other, now = make_user(), make_user(), timezone.now()
    ids = [user.pk, other.pk]
    request = _approved(admins, user, now)
    require_not_erased("user", ids)
    ErasureRequest.objects.update(status="recorded", control_id=uuid.uuid4())
    with pytest.raises(ConflictError, match="has begun"):
        require_not_erased("user", ids)
    ErasureRequest.objects.update(status="approved", control_id=None)
    run_erasure(request.pk, store, now=now)
    with pytest.raises(ConflictError, match="has begun"):
        require_not_erased("user", ids)
    ErasureRequest.objects.all().delete()
    with pytest.raises(ConflictError, match="has begun"):
        require_not_erased("user", ids)
    require_not_erased("user", [other.pk])


def test_a_legal_hold_stops_an_erasure_at_every_step(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore
) -> None:
    user, helper, uninvolved = make_user(), make_user(), make_user(Role.RECORDS_STEWARD)
    now = timezone.now()
    disable_user(admins[0], user.pk, "Left", now=now)
    request = request_erasure(admins[0], "user", user.pk, "Asked", now=now)
    hold = place_hold(admins[0], "user", user.pk, "Court order", now=now)
    with pytest.raises(ConflictError, match="legal retention hold"):
        decide_erasure(admins[1], request.pk, approve=True, now=now)
    release_hold(admins[1], hold.pk, now=now)
    decide_erasure(admins[1], request.pk, approve=True, now=now)
    hold = place_hold(admins[0], "user", user.pk, "Second order", now=now)
    with pytest.raises(ConflictError, match="legal retention hold"):
        run_erasure(request.pk, store, now=now)
    # Held, it is not tried again and again: the scheduled run has nothing to do.
    call_command("kh_run_erasures")
    assert not RestoreTombstone.objects.filter(control_type="subject_erased").exists()
    for involved in admins:
        with pytest.raises(PermissionDeniedError, match="Someone else must end the hold"):
            release_hold(involved, hold.pk, now=now)
    grant(helper, Role.RECORDS_STEWARD, approved_by=admins[0], created_at=now, valid_from=now)
    with pytest.raises(PermissionDeniedError, match="seven days"):
        release_hold(helper, hold.pk, now=now)
    release_hold(uninvolved, hold.pk, now=now)
    assert run_erasure(request.pk, store, now=now).status == "completed"


def test_nobody_manages_or_sees_a_hold_on_themselves(make_user: MakeUser, admins: tuple[AppUser, AppUser]) -> None:
    now, page = timezone.now(), Page(offset=0, limit=10)
    hold = place_hold(admins[0], "user", admins[1].pk, "Under inquiry", now=now)
    with pytest.raises(PermissionDeniedError):
        release_hold(admins[1], hold.pk, now=now)
    with pytest.raises(PermissionDeniedError):
        place_hold(admins[1], "user", admins[1].pk, "Mine", now=now)
    assert list_holds(admins[1], page, now=now).items == []
    assert list_holds(admins[0], page, now=now).items == [hold]


def test_the_reason_for_a_hold_is_shown_only_to_its_author_and_safeguarding(
    make_user: MakeUser, admins: tuple[AppUser, AppUser]
) -> None:
    cleared = make_user()
    grant(cleared, Role.SAFEGUARDING_FOCAL_POINT, has_safeguarding_grant=True)
    now = timezone.now()
    hold = place_hold(admins[0], "user", make_user().pk, "A disclosure", now=now)
    shown = [visible_reason(person, hold, now=now) for person in (admins[0], cleared, admins[1])]
    assert shown == ["A disclosure", "A disclosure", ""]


def test_an_erasure_needs_two_independent_people(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore
) -> None:
    user, now = make_user(), timezone.now()
    disable_user(admins[0], user.pk, "Left", now=now)
    request = request_erasure(admins[0], "user", user.pk, "Asked", now=now)
    with pytest.raises(PermissionDeniedError, match="different person"):
        decide_erasure(admins[0], request.pk, approve=True, now=now)
    helper = make_user()
    grant(helper, Role.SYSTEM_ADMIN, approved_by=admins[0], created_at=now, valid_from=now)
    with pytest.raises(PermissionDeniedError, match="for seven days"):
        decide_erasure(helper, request.pk, approve=True, now=now)
    with pytest.raises(ConflictError, match="not approved"):
        run_erasure(request.pk, store, now=now)
    with pytest.raises(IntegrityError), transaction.atomic():
        ErasureRequest.objects.filter(pk=request.pk).update(status="approved", decided_by=admins[0])
    later = now + timedelta(days=7, seconds=1)
    assert decide_erasure(helper, request.pk, approve=True, now=later).status == "approved"


def test_two_new_people_appointed_by_a_third_are_not_independent(
    make_user: MakeUser, admins: tuple[AppUser, AppUser]
) -> None:
    user, now = make_user(), timezone.now()
    disable_user(admins[0], user.pk, "Left", now=now)
    pair = [make_user(), make_user()]
    for person in pair:
        grant(person, Role.SYSTEM_ADMIN, approved_by=admins[0], created_at=now, valid_from=now)
        # An older role that cannot approve an erasure does not count.
        grant(person, Role.RECORDS_STEWARD, approved_by=admins[0], created_at=now - timedelta(days=30))
    request = request_erasure(pair[0], "user", user.pk, "Asked", now=now)
    with pytest.raises(PermissionDeniedError, match="for seven days"):
        decide_erasure(pair[1], request.pk, approve=True, now=now)


def test_extending_a_role_does_not_make_its_holder_new(make_user: MakeUser, admins: tuple[AppUser, AppUser]) -> None:
    holder, now = make_user(), timezone.now()
    issued, ended = now - timedelta(days=30), now - timedelta(days=2)
    first = grant(
        holder, Role.SYSTEM_ADMIN, approved_by=admins[0], created_at=issued, valid_from=issued, revoked_at=ended
    )
    reissued = ended + timedelta(minutes=5)
    grant(holder, Role.SYSTEM_ADMIN, approved_by=admins[0], created_at=reissued, valid_from=reissued)
    require_settled(holder, Action.ERASURE_DECIDE, now=now)
    # A real break starts the wait again.
    first.revoked_at = ended - timedelta(days=5)
    first.save()
    with pytest.raises(PermissionDeniedError, match="for seven days"):
        require_settled(holder, Action.ERASURE_DECIDE, now=now)


def test_a_request_by_someone_since_disabled_cannot_be_approved(
    make_user: MakeUser, admins: tuple[AppUser, AppUser]
) -> None:
    user, steward, now = make_user(), make_user(Role.RECORDS_STEWARD), timezone.now()
    disable_user(admins[0], user.pk, "Left", now=now)
    request = request_erasure(steward, "user", user.pk, "Asked", now=now)
    disable_user(admins[0], steward.pk, "Left", now=now)
    with pytest.raises(ConflictError, match="can no longer sign in"):
        decide_erasure(admins[1], request.pk, approve=True, now=now)
    assert decide_erasure(admins[1], request.pk, approve=False, now=now).status == "rejected"


def test_one_person_that_fails_does_not_hold_up_the_others(
    make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    ends = timezone.now()
    stuck, other = _seasonal(make_user(), ends), _seasonal(make_user(), ends)
    close = grant_expiry._close_for

    def failing(user_id: uuid.UUID, now: datetime) -> tuple[int, int]:
        if user_id == stuck.user_id:
            raise DatabaseError("lock timeout")
        return close(user_id, now)

    monkeypatch.setattr(grant_expiry, "_close_for", failing)
    with pytest.raises(CommandError, match="1 record"):
        call_command("kh_expire_grants")
    stuck.refresh_from_db()
    other.refresh_from_db()
    assert stuck.revoked_at is None
    assert other.revoked_at is not None


def test_an_open_account_is_not_erased(make_user: MakeUser, admins: tuple[AppUser, AppUser]) -> None:
    with pytest.raises(ConflictError, match="Disable this account"):
        request_erasure(admins[0], "user", make_user().pk, "Asked", now=timezone.now())


def test_an_unclassified_field_stops_every_erasure(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = timezone.now()
    request = _approved(admins, make_user(), now)
    monkeypatch.delitem(registry._declared, "imports.ImportRow")
    with pytest.raises(ConflictError) as refused:
        run_erasure(request.pk, store, now=now)
    assert "imports.ImportRow.values" in refused.value.details["fields"]
    assert not RestoreTombstone.objects.filter(control_type="subject_erased").exists()


def test_every_stored_field_is_classified() -> None:
    assert registry.unclassified() == []


def test_a_declaration_that_erases_must_say_whose_rows() -> None:
    with pytest.raises(ValueError, match="whose rows"):
        PersonalData("x.Y", erase={"name": ""})
    declared = PersonalDataRegistry()
    declared.declare(PersonalData("x.Y"))
    with pytest.raises(ValueError, match="twice"):
        declared.declare(PersonalData("x.Y"))


# Text sealed per person


def test_text_is_unreadable_once_the_key_is_destroyed() -> None:
    person, other = uuid.uuid4(), uuid.uuid4()
    token, kept = SEALER.seal("beneficiary", person, "Confidential"), SEALER.seal("beneficiary", other, "Kept")
    assert "Confidential" not in token
    assert SEALER.unseal("beneficiary", person, token) == "Confidential"
    reseal_subject_keys()
    assert SEALER.unseal("beneficiary", person, token) == "Confidential"
    assert destroy_subject_key("beneficiary", person, now=timezone.now())
    assert not destroy_subject_key("beneficiary", person, now=timezone.now())
    assert SEALER.unseal("beneficiary", person, token) is None
    assert SEALER.unseal("beneficiary", other, kept) == "Kept"
    with pytest.raises(ConflictError, match="erased"):
        SEALER.seal("beneficiary", person, "New")


def test_a_destroyed_key_cannot_come_back() -> None:
    person = uuid.uuid4()
    destroy_subject_key("beneficiary", person, now=timezone.now())
    with pytest.raises(IntegrityError), transaction.atomic():
        SubjectKey.objects.filter(subject_id=person).update(sealed_key="x")


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_a_hold_and_an_erasure_at_once_never_both_succeed(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], store: FileStore
) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    user, now = make_user(email="amani@example.invalid"), timezone.now()
    request = _approved(admins, user, now)

    def act(index: int) -> str:
        try:
            if index:
                place_hold(admins[0], "user", user.pk, "Court order", now=now)
            else:
                run_erasure(request.pk, store, now=now)
        except DomainError as exc:
            return exc.code
        return "done"

    outcomes = _run_together(2, act)
    user.refresh_from_db()
    held = LegalHold.objects.filter(subject_id=user.pk).exists()
    # A hold placed after the erasure finished protects what is left; one placed before it stops it.
    if held and "conflict" in outcomes:
        assert user.email == "amani@example.invalid"
    else:
        assert user.email.endswith("@erased.invalid")


def test_purging_removes_only_what_has_ended(make_user: MakeUser) -> None:
    user, now = make_user(), timezone.now()
    for key, expires in (("old", now), ("live", now + timedelta(hours=1))):
        IdempotencyRecord.objects.create(
            actor_id=user.pk,
            key=key,
            method="POST",
            path="/x",
            request_hash="0" * 64,
            status_code=200,
            expires_at=expires,
        )
    enqueue_outbox_event("test.sent", {})
    enqueue_outbox_event("test.waiting", {})
    OutboxMessage.objects.filter(event_type="test.sent").update(status="sent", sent_at=now - timedelta(days=31))
    counts = purge_expired(now=now)
    assert (counts["idempotency_records"], counts["outbox_messages"]) == (1, 1)
    assert IdempotencyRecord.objects.get().key == "live"
    assert OutboxMessage.objects.get().event_type == "test.waiting"


@pytest.mark.parametrize("status", ["failed", "closed", "unknown"])
def test_a_message_that_was_never_sent_goes_a_month_after_its_last_try(status: str) -> None:
    now = timezone.now()
    for name, days in (("test.old", 31), ("test.recent", 29)):
        enqueue_outbox_event(name, {})
        OutboxMessage.objects.filter(event_type=name).update(status=status, available_at=now - timedelta(days=days))
    enqueue_outbox_event("test.waiting", {})
    OutboxMessage.objects.filter(event_type="test.waiting").update(available_at=now - timedelta(days=31))
    assert purge_expired(now=now)["outbox_messages"] == 1
    assert set(OutboxMessage.objects.values_list("event_type", flat=True)) == {"test.recent", "test.waiting"}


def test_messages_and_replies_about_people_under_a_hold_are_kept(
    make_user: MakeUser, admins: tuple[AppUser, AppUser]
) -> None:
    held, other, now = make_user(), make_user(), timezone.now()
    place_hold(admins[0], "user", held.pk, "Court order", now=now)
    for person in (held, other):
        enqueue_outbox_event("test.sent", {"user_id": str(person.pk)})
        IdempotencyRecord.objects.create(
            actor_id=person.pk,
            key="k",
            method="POST",
            path="/x",
            request_hash="0" * 64,
            status_code=200,
            expires_at=now,
        )
    OutboxMessage.objects.update(status="sent", sent_at=now - timedelta(days=31))
    counts = purge_expired(now=now)
    assert (counts["idempotency_records"], counts["outbox_messages"]) == (1, 1)
    assert IdempotencyRecord.objects.get().actor_id == held.pk
    assert OutboxMessage.objects.get().payload == {"user_id": str(held.pk)}
    LegalHold.objects.update(released_at=now, released_by=admins[1])
    counts = purge_expired(now=now)
    assert (counts["idempotency_records"], counts["outbox_messages"]) == (1, 1)


def _sent_message_about(person: AppUser, sent_at: datetime) -> None:
    enqueue_outbox_event("test.sent", {"user_id": str(person.pk)})
    OutboxMessage.objects.filter(status="pending").update(status="sent", sent_at=sent_at)


@pytest.mark.usefixtures("one_transaction_for_several")
def test_a_hold_placed_during_a_purge_protects_what_is_left(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], monkeypatch: pytest.MonkeyPatch
) -> None:
    people, now = [make_user(), make_user()], timezone.now()
    for person in people:
        _sent_message_about(person, now - timedelta(days=31))
    last = OutboxMessage.objects.order_by("-pk")[0]
    read_holds, steps = purge._held_people, []

    def place_before_the_second_step() -> list[Subject]:
        steps.append(1)
        if len(steps) == 3:  # The first reads stored replies, the second the first message.
            place_hold(admins[0], "user", uuid.UUID(last.payload["user_id"]), "Court order", now=now)
        return read_holds()

    monkeypatch.setattr(purge, "DELETE_AT_ONCE", 1)
    monkeypatch.setattr(purge, "_held_people", place_before_the_second_step)
    assert purge_expired(now=now)["outbox_messages"] == 1
    assert OutboxMessage.objects.get(event_type="test.sent").pk == last.pk


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_a_purge_waits_for_a_hold_that_is_being_placed(make_user: MakeUser, admins: tuple[AppUser, AppUser]) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    person, now, placed = make_user(), timezone.now(), threading.Event()
    _sent_message_about(person, now - timedelta(days=31))
    batch = ImportBatch.objects.create(
        kind="beneficiary", source="register", uploaded_by=admins[0], created_at=now - timedelta(days=31), row_count=1
    )
    ImportRow.objects.create(batch=batch, row_number=1, values={"n": 1}, target_id=person.pk)

    def act(index: int) -> str:
        if index:
            with rls_transaction(SYSTEM_CONTEXT):
                place_hold(admins[0], "user", person.pk, "Court order", now=now)
                placed.set()
                time.sleep(0.5)
            return "held"
        assert placed.wait(10)
        purge_expired(now=now)
        return "purged"

    assert sorted(_run_together(2, act)) == ["held", "purged"]
    assert OutboxMessage.objects.filter(event_type="test.sent").exists()
    assert ImportRow.objects.get().values == {"n": 1}


def test_import_values_of_people_under_a_hold_are_kept(make_user: MakeUser, admins: tuple[AppUser, AppUser]) -> None:
    held, other, now = make_user(), make_user(), timezone.now()
    place_hold(admins[0], "user", held.pk, "Court order", now=now)
    batch = ImportBatch.objects.create(
        kind="beneficiary", source="register", uploaded_by=admins[0], created_at=now - timedelta(days=31), row_count=2
    )
    for number, person in enumerate((held, other), 1):
        ImportRow.objects.create(batch=batch, row_number=number, values={"n": number}, target_id=person.pk)
    digest = key_digest("beneficiary", "register", "B-1")
    SourceIdentity.objects.create(
        kind="beneficiary", source="register", key_digest=digest, target_id=held.pk, batch=batch
    )
    # Never matched to the person, but known by the same key.
    ImportRow.objects.create(batch=batch, row_number=3, values={"n": 3}, key_digest=digest)
    assert purge_expired(now=now)["import_rows_cleared"] == 1
    batch.refresh_from_db()
    assert (batch.status, batch.cleared_at) == ("discarded", None)
    assert ImportRow.objects.get(target_id=held.pk).values == {"n": 1}
    LegalHold.objects.update(released_at=now, released_by=admins[1])
    later = now + timedelta(days=31)
    assert purge_expired(now=later)["import_rows_cleared"] == 2
    batch.refresh_from_db()
    assert batch.cleared_at == later


def test_rows_about_everyone_a_hold_covers_are_kept(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], monkeypatch: pytest.MonkeyPatch
) -> None:
    held, duplicate, other, now = make_user(), make_user(), make_user(), timezone.now()
    load = registry.load_subject

    def with_duplicate(kind: str, subject_id: uuid.UUID) -> Subject | None:
        subject = load(kind, subject_id)
        return replace(subject, merged=frozenset({duplicate.pk})) if subject and subject_id == held.pk else subject

    monkeypatch.setattr(registry, "load_subject", with_duplicate)
    place_hold(admins[0], "user", held.pk, "Court order", now=now)
    batch = ImportBatch.objects.create(
        kind="beneficiary", source="register", uploaded_by=admins[0], created_at=now - timedelta(days=31), row_count=4
    )
    contents: list[dict[str, Any]] = [
        {"values": {"n": 1}, "target_id": duplicate.pk},
        {"values": {"note": f"Write to {held.email}.\nThen call"}},
        {"values": {"record": held.pk.hex}},
        {"values": {"note": f"Write to {other.email}"}},
    ]
    for number, content in enumerate(contents, 1):
        ImportRow.objects.create(batch=batch, row_number=number, **content)
    assert purge_expired(now=now)["import_rows_cleared"] == 1
    kept = ImportRow.objects.exclude(values={}).order_by("row_number").values_list("row_number", flat=True)
    assert list(kept) == [1, 2, 3]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("john@example.invalid", True),
        ("Ask JOHN@Example.invalid.", True),
        ("<john@example.invalid>, please", True),
        ("First line\njohn@example.invalid\tlast", True),
        ("\x01john@example.invalid", True),
        ("mailto:john@example.invalid?subject=x", True),
        ("mary.john@example.invalid", False),
        ("mary-john@example.invalid", False),
        ("mary+john@example.invalid", False),
        ("njohn@example.invalid", False),
        ("john@example.invalid.example", False),
        ("john@example.invalidate", False),
        ("john@exampleXinvalid", False),
    ],
)
def test_an_identifier_inside_a_longer_one_is_someone_else(
    admins: tuple[AppUser, AppUser], text: str, found: bool
) -> None:
    batch = ImportBatch.objects.create(kind="beneficiary", source="register", uploaded_by=admins[0])
    ImportRow.objects.create(batch=batch, row_number=1, values={"note": text})
    subject = Subject("user", uuid.uuid4(), frozenset({"john@example.invalid"}))
    assert rows_about(subject).exists() is found
