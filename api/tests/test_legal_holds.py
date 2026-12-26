"""Several holds on one person: what they stop, who learns of them, and how a restore brings them back."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.filestore import worker
from apps.filestore.holds import SWEEP_LEASE
from apps.filestore.models import DiscardedObject
from apps.filestore.storage import StorageError
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.grants import disable_user
from apps.identity.services.restore import replay_restore_controls
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.models import AuditEvent, OutboxMessage, RestoreTombstone
from apps.platform.services.durable_store import FileStore
from apps.platform.services.paging import Page
from apps.platform.services.personal_data import registry
from apps.platform.services.restore_controls import export_pending_controls
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention import hold_keys
from apps.retention.models import ErasureRequest, LegalHold, SubjectKey
from apps.retention.services.erasure import approved_erasures, decide_erasure, request_erasure, run_erasure
from apps.retention.services.held_erasures import HOLD_REASON
from apps.retention.services.legal_holds import is_held, list_holds, place_hold, release_hold
from tests.conftest import as_probe, change_account, context_of, grant, post, sign_in

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz]

MakeUser = Callable[..., AppUser]
Origin = LegalHold.Origin
PAGE = Page(offset=0, limit=50)
CASE = str(uuid.UUID(int=77))


@pytest.fixture
def store(tmp_path: Path, settings: Any) -> FileStore:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")
    return FileStore(tmp_path / "controls")


@pytest.fixture
def admins(make_user: MakeUser) -> tuple[AppUser, AppUser]:
    return make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN)


@pytest.fixture
def steward(make_user: MakeUser) -> AppUser:
    return make_user(Role.RECORDS_STEWARD)


@pytest.fixture
def cleared(make_user: MakeUser) -> AppUser:
    return make_user(Role.SAFEGUARDING_FOCAL_POINT)


@pytest.fixture
def person(make_user: MakeUser, admins: tuple[AppUser, AppUser]) -> AppUser:
    user = make_user(email="amani@example.invalid")
    disable_user(admins[0], user.pk, "Left", now=timezone.now())
    return user


def _safeguarding(actor: AppUser, person: AppUser, now: datetime, **extra: Any) -> LegalHold:
    return place_hold(
        actor, "user", person.pk, "A disclosure", now=now, origin=Origin.SAFEGUARDING, ref_id=CASE, **extra
    )


def _statutory(actor: AppUser, person: AppUser, now: datetime, **extra: Any) -> LegalHold:
    award = str(uuid.UUID(int=78))
    return place_hold(
        actor, "user", person.pk, "Accounts", now=now, origin=Origin.STATUTORY_AWARD, ref_id=award, **extra
    )


def _status(erasure: ErasureRequest) -> tuple[str, str]:
    erasure.refresh_from_db()
    return erasure.status, erasure.previous_open_status


# Several holds


def test_a_scope_key_names_the_origin_and_record_to_nobody() -> None:
    keys = {hold_keys.hold_scope_key(origin, CASE) for origin in hold_keys.ORIGINS} | {hold_keys.manual_hold_key()}
    assert len(keys) == 4
    assert all(len(key) == 64 and CASE not in key and "safeguarding" not in key for key in keys)
    assert hold_keys.hold_scope_key("safeguarding", CASE) in keys
    with pytest.raises(ValueError, match="origin"):
        hold_keys.hold_scope_key("other", CASE)


def test_a_newer_secret_leaves_the_names_of_holds_as_they_are(settings: Any) -> None:
    before = hold_keys.hold_scope_key("safeguarding", CASE), hold_keys.origin_tag("safeguarding")
    settings.SOURCE_KEY_DIGEST_KEYS = ["a-newer-secret", *settings.SOURCE_KEY_DIGEST_KEYS]
    assert (hold_keys.hold_scope_key("safeguarding", CASE), hold_keys.origin_tag("safeguarding")) == before
    assert [hold_keys.origin_of(hold_keys.origin_tag(origin)) for origin in hold_keys.ORIGINS] == list(
        hold_keys.ORIGINS
    )
    assert hold_keys.origin_of("unreadable") == "safeguarding"


def test_holds_of_different_origins_stand_side_by_side(person: AppUser, steward: AppUser, cleared: AppUser) -> None:
    now = timezone.now()
    first = place_hold(steward, "user", person.pk, "Court order", now=now)
    second, third = _statutory(steward, person, now), _safeguarding(cleared, person, now)
    assert first.hold_scope_key == hold_keys.manual_hold_key()
    assert len({first.hold_scope_key, second.hold_scope_key, third.hold_scope_key}) == 3
    with pytest.raises(ConflictError, match="already"):
        place_hold(steward, "user", person.pk, "Again", now=now)
    with pytest.raises(ConflictError, match="already"):
        _safeguarding(cleared, person, now)
    with pytest.raises(IntegrityError), transaction.atomic():
        LegalHold.objects.create(subject_kind="user", subject_id=person.pk, reason="r", placed_at=now)
    for hold in (first, second, third):
        assert is_held("user", person.pk)
        release_hold(cleared, hold.pk, now=now)
    assert not is_held("user", person.pk)


def test_a_hold_that_belongs_to_a_record_names_it(person: AppUser, steward: AppUser) -> None:
    now = timezone.now()
    with pytest.raises(ValueError, match="names the record"):
        place_hold(steward, "user", person.pk, "r", now=now, origin=Origin.STATUTORY_AWARD)
    with pytest.raises(ValueError, match="names the record"):
        place_hold(steward, "user", person.pk, "r", now=now, ref_id=CASE)


def test_records_are_kept_until_their_date(person: AppUser, steward: AppUser) -> None:
    now = timezone.now()
    ends = now + timedelta(days=7 * 365)
    with pytest.raises(ValidationError):
        _statutory(steward, person, now, retain_until=now)
    hold = _statutory(steward, person, now, retain_until=ends)
    with pytest.raises(ConflictError, match="set date"):
        release_hold(steward, hold.pk, now=ends - timedelta(microseconds=1))
    assert release_hold(steward, hold.pk, now=ends).released_at == ends


# Who learns of a safeguarding hold


def test_a_safeguarding_hold_does_not_exist_for_those_not_cleared(
    person: AppUser, steward: AppUser, cleared: AppUser, admins: tuple[AppUser, AppUser]
) -> None:
    now = timezone.now()
    with pytest.raises(PermissionDeniedError):
        _safeguarding(steward, person, now)
    hidden = _safeguarding(cleared, person, now)
    shown = place_hold(steward, "user", person.pk, "Court order", now=now)
    assert {hold.pk for hold in list_holds(cleared, PAGE, now=now).items} == {hidden.pk, shown.pk}
    for other in (steward, *admins):
        assert [hold.pk for hold in list_holds(other, PAGE, now=now).items] == [shown.pk]
        with pytest.raises(NotFoundError, match="Legal hold not found"):
            release_hold(other, hidden.pk, now=now)
    assert client_items(steward) == [str(shown.pk)]


def client_items(user: AppUser) -> list[str]:
    return [item["id"] for item in sign_in(user).get("/api/v1/legal-holds").json()["items"]]


def test_every_kind_of_hold_refuses_an_erasure_in_the_same_words(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], steward: AppUser, cleared: AppUser
) -> None:
    now, answers = timezone.now(), set()
    for place in (_statutory, _safeguarding):
        user = make_user()
        disable_user(admins[0], user.pk, "Left", now=now)
        place(cleared, user, now)
        refused = post(
            sign_in(steward),
            "/api/v1/erasures",
            {"subject_kind": "user", "subject_id": str(user.pk), "reason": "Asked"},
        )
        answers.add(
            (refused.status_code, refused.json()["error"]["message"], str(refused.json()["error"].get("details")))
        )
    assert answers == {(409, HOLD_REASON, "None")}


def test_a_blocked_erasure_looks_the_same_whatever_blocks_it(
    make_user: MakeUser, admins: tuple[AppUser, AppUser], steward: AppUser, cleared: AppUser
) -> None:
    now = timezone.now()
    for place in (_statutory, _safeguarding):
        user = make_user()
        disable_user(admins[0], user.pk, "Left", now=now)
        request_erasure(steward, "user", user.pk, "Asked", now=now)
        place(cleared, user, now)
    items = sign_in(steward).get("/api/v1/erasures").json()["items"]
    assert [(item["status"], item["status_reason"]) for item in items] == [("blocked_by_legal_hold", HOLD_REASON)] * 2


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database", "probe_role")
def test_the_database_itself_hides_safeguarding_holds_and_events(
    make_user: MakeUser, person: AppUser, steward: AppUser, cleared: AppUser
) -> None:
    now = timezone.now()
    hidden, shown = _safeguarding(cleared, person, now), place_hold(steward, "user", person.pk, "Order", now=now)
    flagged = make_user()
    grant(flagged, Role.RECORDS_STEWARD, has_safeguarding_grant=True)
    seen = {}
    for name, user in (("steward", steward), ("focal", cleared), ("flagged", flagged), ("nobody", make_user())):
        with as_probe(context_of(user)):
            seen[name] = set(LegalHold.objects.values_list("pk", flat=True))
            assert LegalHold.objects.update(reason="x") == 0
            assert not AuditEvent.objects.exists()
    both = {hidden.pk, shown.pk}
    assert seen == {"steward": {shown.pk}, "focal": both, "flagged": both, "nobody": set()}
    with as_probe(SYSTEM_CONTEXT):
        assert is_held("user", person.pk)
        assert AuditEvent.objects.filter(metadata__sensitivity="safeguarding").count() == 1


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database", "probe_role")
def test_no_later_policy_can_open_an_event_about_safeguarding(
    person: AppUser, steward: AppUser, cleared: AppUser
) -> None:
    now = timezone.now()
    _safeguarding(cleared, person, now)
    place_hold(steward, "user", person.pk, "Order", now=now)
    with connection.cursor() as cursor:
        cursor.execute("CREATE POLICY open_to_all ON platform_auditevent FOR SELECT USING (true)")
    counted = {}
    for name, user in (("steward", steward), ("cleared", cleared)):
        with as_probe(context_of(user)):
            counted[name] = AuditEvent.objects.filter(action="legal_hold.place").count()
    assert counted == {"steward": 1, "cleared": 2}


# Erasures that wait


def test_an_erasure_stops_at_a_hold_and_goes_on_after_the_last_one(
    person: AppUser, admins: tuple[AppUser, AppUser], steward: AppUser, cleared: AppUser, store: FileStore
) -> None:
    now = timezone.now()
    erasure = request_erasure(admins[0], "user", person.pk, "Asked", now=now)
    decide_erasure(admins[1], erasure.pk, approve=True, now=now)
    manual = place_hold(steward, "user", person.pk, "Court order", now=now)
    hidden = _safeguarding(cleared, person, now)
    assert _status(erasure) == ("blocked_by_legal_hold", "approved")
    assert approved_erasures() == []
    call_command("kh_run_erasures")
    with pytest.raises(ConflictError, match=HOLD_REASON):
        run_erasure(erasure.pk, store, now=now)

    release_hold(steward, manual.pk, now=now)
    assert _status(erasure) == ("blocked_by_legal_hold", "approved")
    assert not OutboxMessage.objects.filter(event_type="retention.erasure_unblocked").exists()
    release_hold(cleared, hidden.pk, now=now)
    assert _status(erasure) == ("approved", "approved")
    message = OutboxMessage.objects.get(event_type="retention.erasure_unblocked")
    assert message.payload["erasure_id"] == str(erasure.pk)
    event = AuditEvent.objects.get(action="erasure.unblocked_after_hold")
    assert (event.resource_id, event.metadata["status"]) == (str(erasure.pk), "approved")
    call_command("kh_run_erasures")
    assert _status(erasure)[0] == "completed"


def test_an_erasure_that_was_only_asked_for_waits_for_its_approval_again(
    person: AppUser, admins: tuple[AppUser, AppUser], steward: AppUser
) -> None:
    now = timezone.now()
    erasure = request_erasure(admins[0], "user", person.pk, "Asked", now=now)
    hold = place_hold(steward, "user", person.pk, "Court order", now=now)
    assert _status(erasure) == ("blocked_by_legal_hold", "requested")
    with pytest.raises(ConflictError, match=HOLD_REASON):
        decide_erasure(admins[1], erasure.pk, approve=True, now=now)
    with pytest.raises(ConflictError, match=HOLD_REASON):
        request_erasure(admins[1], "user", person.pk, "Once more", now=now)
    with pytest.raises(IntegrityError), transaction.atomic():
        ErasureRequest.objects.create(subject_kind="user", subject_id=person.pk, reason="r", requested_by=admins[1])
    release_hold(steward, hold.pk, now=now)
    assert _status(erasure) == ("requested", "requested")
    assert decide_erasure(admins[1], erasure.pk, approve=True, now=now).status == "approved"


@pytest.mark.parametrize("behind", [0, 1], ids=["who asked", "who approved"])
def test_those_behind_an_erasure_are_checked_again_once_a_hold_ends(
    behind: int, person: AppUser, admins: tuple[AppUser, AppUser], steward: AppUser, store: FileStore
) -> None:
    now = timezone.now()
    erasure = request_erasure(admins[0], "user", person.pk, "Asked", now=now)
    decide_erasure(admins[1], erasure.pk, approve=True, now=now)
    release_hold(steward, place_hold(steward, "user", person.pk, "Order", now=now).pk, now=now)
    change_account(admins[behind], recovery_pending=True)
    with pytest.raises(ConflictError, match="can no longer sign in"):
        run_erasure(erasure.pk, store, now=now)
    assert not RestoreTombstone.objects.filter(control_type="subject_erased").exists()
    # It does not stay open for ever: someone else can turn it down, and a new one be asked for.
    assert decide_erasure(admins[1 - behind], erasure.pk, approve=False, now=now).status == "rejected"


def test_a_blocked_erasure_can_be_turned_down_but_an_approved_one_cannot(
    person: AppUser, admins: tuple[AppUser, AppUser], steward: AppUser
) -> None:
    now = timezone.now()
    erasure = request_erasure(admins[0], "user", person.pk, "Asked", now=now)
    decide_erasure(admins[1], erasure.pk, approve=True, now=now)
    with pytest.raises(ConflictError, match="already been decided"):
        decide_erasure(admins[1], erasure.pk, approve=False, now=now)
    hold = place_hold(steward, "user", person.pk, "Order", now=now)
    assert decide_erasure(admins[1], erasure.pk, approve=False, now=now).status == "rejected"
    release_hold(steward, hold.pk, now=now)
    assert _status(erasure)[0] == "rejected"


# After a restore


def _state() -> list[Any]:
    holds = LegalHold.objects.order_by("subject_id", "hold_scope_key", "placed_at")
    return [
        list(holds.values("subject_id", "hold_scope_key", "hold_origin", "retain_until", "placed_at", "released_at")),
        list(ErasureRequest.objects.order_by("pk").values("pk", "status", "previous_open_status")),
    ]


def test_a_restore_replays_holds_and_releases_in_the_order_they_happened(
    person: AppUser, admins: tuple[AppUser, AppUser], steward: AppUser, cleared: AppUser, store: FileStore
) -> None:
    now = timezone.now()
    erasure = request_erasure(admins[0], "user", person.pk, "Asked", now=now)
    decide_erasure(admins[1], erasure.pk, approve=True, now=now)
    backup = transaction.savepoint()
    ends = now + timedelta(days=30)
    # Two placed and one ended within the same moment, which leaves only the kind of control to order them by.
    manual = place_hold(steward, "user", person.pk, "Order", now=now)
    kept = _safeguarding(cleared, person, now, retain_until=ends)
    release_hold(steward, manual.pk, now=now)
    again = place_hold(steward, "user", person.pk, "Second order", now=now + timedelta(minutes=1))
    release_hold(steward, again.pk, now=now + timedelta(minutes=2))
    export_pending_controls(store, now=now)
    copies = b"".join(path.read_bytes() for path in store.root.rglob("*.json"))
    assert b"safeguarding" not in copies
    assert CASE.encode() not in copies
    transaction.savepoint_rollback(backup)
    assert not LegalHold.objects.exists()

    later = now + timedelta(hours=1)
    assert replay_restore_controls(now=later, store=store).changes > 0
    standing = LegalHold.objects.get(released_at__isnull=True)
    assert (standing.hold_scope_key, standing.hold_origin) == (kept.hold_scope_key, "safeguarding")
    assert standing.retain_until == ends
    assert _status(erasure) == ("blocked_by_legal_hold", "approved")
    assert [hold.pk for hold in list_holds(cleared, PAGE, now=now).items] == [standing.pk]
    assert list_holds(admins[0], PAGE, now=now).items == []

    state = _state()
    repeat = replay_restore_controls(now=later + timedelta(hours=1), store=store)
    assert repeat.changes == 0
    assert _state() == state


def test_a_release_after_the_backup_lets_the_erasure_go_on(
    person: AppUser, admins: tuple[AppUser, AppUser], steward: AppUser, store: FileStore
) -> None:
    now = timezone.now()
    erasure = request_erasure(admins[0], "user", person.pk, "Asked", now=now)
    hold = place_hold(steward, "user", person.pk, "Order", now=now)
    backup = transaction.savepoint()
    release_hold(steward, hold.pk, now=now + timedelta(minutes=1))
    export_pending_controls(store, now=now)
    transaction.savepoint_rollback(backup)
    assert _status(erasure)[0] == "blocked_by_legal_hold"
    replay_restore_controls(now=now + timedelta(hours=1), store=store)
    assert _status(erasure) == ("requested", "requested")
    assert not is_held("user", person.pk)


def test_a_control_without_a_key_is_for_a_hold_placed_by_hand(person: AppUser) -> None:
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        for control_type, minutes in (("legal_hold_released", 0), ("legal_hold_placed", 0), ("legal_hold_placed", 5)):
            RestoreTombstone.objects.create(
                control_type=control_type,
                target_id=person.pk,
                target_kind="user",
                applied_at=now + timedelta(minutes=minutes),
            )
    replay_restore_controls(now=now + timedelta(hours=1))
    hold = LegalHold.objects.get()
    assert (hold.hold_origin, hold.hold_scope_key) == ("manual", hold_keys.manual_hold_key())
    assert hold.placed_at == now + timedelta(minutes=5)


def test_controls_of_one_moment_are_replayed_by_what_they_are() -> None:
    now, target = timezone.now(), uuid.uuid4()
    kinds = ["subject_erased", "legal_hold_released", "grant_revoked", "legal_hold_placed"]
    with rls_transaction(SYSTEM_CONTEXT):
        for kind in (*kinds, *reversed(kinds)):
            RestoreTombstone.objects.create(control_type=kind, target_id=target, applied_at=now)
        ordered = RestoreTombstone.objects.in_causal_order().values_list("control_type", flat=True)
        assert list(ordered) == [kind for kind in reversed(kinds) for _ in range(2)]


# Stored files


class Versioned:
    """Keeps what was removed, as the real store does for a day. ``during`` runs in the middle of a removal."""

    def __init__(self, keys: Iterable[str]) -> None:
        self.there, self.removed = set(keys), set[str]()
        self.during: Callable[[], object] = lambda: None
        self.is_down = False

    def put(self, key: str, chunks: object, content_type: str) -> Any: ...

    def open(self, key: str) -> Any:
        return nullcontext()

    def delete(self, key: str) -> None:
        self.during()
        self.there.discard(key)
        self.removed.add(key)

    def undelete(self, key: str) -> bool:
        if self.is_down:
            raise StorageError("down")
        if key in self.removed:
            self.removed.discard(key)
            self.there.add(key)
        return key in self.there


def _discarded(person: AppUser, now: datetime) -> tuple[str, str, str]:
    theirs, on_their_scope, other = (f"clean/{uuid.uuid4()}" for _ in range(3))
    with rls_transaction(SYSTEM_CONTEXT):
        DiscardedObject.add(theirs, now, record_id=person.pk)
        DiscardedObject.add(on_their_scope, now, scope_id=person.pk)
        DiscardedObject.add(other, now, record_id=uuid.uuid4())
    return theirs, on_their_scope, other


def test_the_sweep_leaves_the_files_of_people_under_a_hold(person: AppUser, steward: AppUser) -> None:
    now = timezone.now()
    keys = _discarded(person, now)
    files = Versioned(keys)
    hold = place_hold(steward, "user", person.pk, "Order", now=now)
    assert worker.sweep_discarded(now, files) == 1
    assert files.there == set(keys[:2])
    waiting = DiscardedObject.objects.filter(key__in=keys[:2])
    assert set(waiting.values_list("delete_after", flat=True)) == {now + timedelta(hours=24)}
    release_hold(steward, hold.pk, now=now)
    assert worker.sweep_discarded(now + timedelta(hours=24), files) == 2
    assert files.there == set()


def test_a_hold_brings_back_files_removed_the_day_before(person: AppUser, steward: AppUser) -> None:
    now = timezone.now()
    keys = _discarded(person, now)
    files = Versioned(keys)
    assert worker.sweep_discarded(now, files) == 3
    later = now + timedelta(hours=23)
    place_hold(steward, "user", person.pk, "Order", now=later)
    files.is_down = True
    worker.sweep_discarded(later, files)
    assert files.there == set()
    files.is_down = False
    worker.sweep_discarded(later, files)
    assert files.there == set(keys[:2])
    assert worker.sweep_discarded(later + timedelta(hours=25), files) == 0
    assert files.there == set(keys[:2])


@pytest.mark.parametrize("known_by", ["its request", "its destroyed key"])
def test_a_hold_after_an_erasure_brings_nothing_back(
    person: AppUser, admins: tuple[AppUser, AppUser], steward: AppUser, store: FileStore, known_by: str
) -> None:
    now = timezone.now()
    erasure = request_erasure(admins[0], "user", person.pk, "Asked", now=now)
    decide_erasure(admins[1], erasure.pk, approve=True, now=now)
    keys = _discarded(person, now)
    files = Versioned(keys)
    run_erasure(erasure.pk, store, now=now)
    assert _status(erasure)[0] == "completed"
    assert worker.sweep_discarded(now, files) == 3
    with rls_transaction(SYSTEM_CONTEXT):
        if known_by == "its request":
            SubjectKey.objects.filter(subject_id=person.pk).delete()
        else:
            ErasureRequest.objects.filter(pk=erasure.pk).delete()

    body = {"subject_kind": "user", "subject_id": str(person.pk), "reason": "Order"}
    refused = post(sign_in(steward), "/api/v1/legal-holds", body)
    assert refused.status_code == 409
    with pytest.raises(ConflictError, match="already begun"):
        place_hold(steward, "user", person.pk, "Order", now=now + timedelta(hours=23))
    assert not LegalHold.objects.exists()
    assert not DiscardedObject.objects.filter(recall=True).exists()
    worker.sweep_discarded(now + timedelta(hours=23), files)
    assert files.there == set()


def test_a_hold_placed_during_the_sweep_still_keeps_the_file(person: AppUser, steward: AppUser) -> None:
    now = timezone.now()
    keys = _discarded(person, now)
    files = Versioned(keys)

    def place_once() -> None:
        files.during = lambda: None
        place_hold(steward, "user", person.pk, "Order", now=now)

    files.during = place_once
    worker.sweep_discarded(now, files)
    assert files.there == set(keys[:2])


def test_a_removal_is_forgotten_once_it_cannot_be_undone(person: AppUser) -> None:
    now = timezone.now()
    files = Versioned(_discarded(person, now))
    worker.sweep_discarded(now, files)
    worker.sweep_discarded(now + timedelta(hours=23), files)
    assert DiscardedObject.objects.count() == 3
    worker.sweep_discarded(now + timedelta(hours=24), files)
    assert not DiscardedObject.objects.exists()


def test_a_sweep_that_stopped_halfway_asks_the_store_again(person: AppUser) -> None:
    now = timezone.now()
    files = Versioned(_discarded(person, now))

    def stop() -> None:
        raise SystemExit

    files.during = stop
    with pytest.raises(SystemExit):
        worker.sweep_discarded(now, files)
    files.during = lambda: None
    assert worker.sweep_discarded(now, files) == 0
    assert worker.sweep_discarded(now + SWEEP_LEASE, files) == 3


def test_every_new_field_is_classified() -> None:
    assert registry.unclassified() == []
