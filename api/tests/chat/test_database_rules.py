"""What the database itself allows, whatever the server's code asks of it."""

from __future__ import annotations

import os
import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, transaction
from django.utils import timezone
from psycopg import sql

from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.roles import Role
from apps.messaging.db.chat_access import DEVICE_SETTING
from apps.messaging.domain.chat_rules import Capacity, KdfProfile, RoomKind
from apps.messaging.models import (
    ChatEnvelope,
    ChatRoom,
    ChatRoomParticipant,
    ChatSafeguardingReport,
    ChatWelcome,
    DeviceKeyPackage,
    EncryptedKeyVault,
)
from apps.messaging.services.chat import reports, upkeep, vault
from apps.messaging.services.chat.rooms import Invitee
from apps.platform.db.append_only import RETENTION_PURGE_SETTING
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import LegalHold
from tests.chat.support import Talk, colleagues, device_of, end_access, grown_graduate, talk
from tests.chat.test_reports import custodian, reported
from tests.conftest import as_probe, context_of
from tests.people import new_beneficiary, new_school, staff

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("probe_role", "one_transaction_for_several"),
]


def run(statement: str, *values: Any) -> int:
    with connection.cursor() as cursor:
        cursor.execute(statement, values)
        return int(cursor.rowcount)


def test_a_member_reads_the_room_and_a_stranger_or_a_request_without_access_does_not() -> None:
    one, two = colleagues()
    room = talk(one, two)
    room.say(one)
    with as_probe(context_of(two.user)):
        assert ChatRoom.objects.count() == 1
        assert ChatRoomParticipant.objects.count() == 2
        assert ChatEnvelope.objects.count() == 2
    with as_probe(context_of(staff(Role.SYSTEM_ADMIN))):
        assert not ChatRoom.objects.exists()
        assert not ChatEnvelope.objects.exists()
    with as_probe(replace(context_of(two.user), active_grant_id=None)):
        assert not ChatRoom.objects.exists()
        assert not ChatEnvelope.objects.exists()
    with as_probe(None):
        assert not ChatRoomParticipant.objects.exists()


def test_ended_access_closes_the_room_at_once() -> None:
    one, two = colleagues()
    talk(one, two)
    before = context_of(two.user)
    end_access(two.user)
    with as_probe(before):
        assert not ChatRoom.objects.exists()


def test_a_months_part_is_closed_under_its_own_name() -> None:
    one, two = colleagues()
    talk(one, two)
    part = f"messaging_chatenvelope_{timezone.now():y%Ym%m}"
    with as_probe(context_of(one.user)), connection.cursor() as cursor:
        cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(part)))
        assert cursor.fetchone() == (0,)


@pytest.mark.parametrize("change", ["UPDATE {t} SET room_seq = room_seq", "DELETE FROM {t}", "TRUNCATE {t}"])
def test_a_stored_message_never_changes_and_leaves_only_by_retention(change: str) -> None:
    one, two = colleagues()
    talk(one, two)
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE messaging_chatenvelope ENABLE TRIGGER ALL")
    with (
        pytest.raises(DatabaseError, match=r"append-only|cannot|refuse"),
        rls_transaction(SYSTEM_CONTEXT),
    ):
        run(change.format(t="messaging_chatenvelope"))


def about_a_graduate() -> tuple[Talk, uuid.UUID]:
    school = new_school()
    user, row = grown_graduate(school)
    person = Invitee(user.pk, Capacity.BENEFICIARY)
    opener = device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, school))
    return talk(opener, person, kind=RoomKind.GRADUATE_SUPPORT, beneficiary_id=row.pk), row.pk


def test_what_was_said_with_a_graduate_is_kept_for_three_years() -> None:
    room, _ = about_a_graduate()
    young, old = aged(room, 400), aged(room, 3 * 365 + 40)
    assert upkeep.purge_old_messages(timezone.now()) == 1
    with rls_transaction(SYSTEM_CONTEXT):
        assert set(ChatEnvelope.objects.filter(room=room.room_id).values_list("id", flat=True)) == {young}
    with pytest.raises(DatabaseError, match="append-only"):
        ask_to_purge(young)
    assert old != young


def aged(room: Talk, days: int) -> uuid.UUID:
    """A message that was stored long ago, put there as a restore would."""
    moment = timezone.now() - timedelta(days=days)
    month = moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    following = (month + timedelta(days=32)).replace(day=1)
    envelope_id = uuid.uuid4()
    with connection.cursor() as cursor:
        cursor.execute(
            f"CREATE TABLE messaging_aged_{envelope_id.hex[:8]} PARTITION OF messaging_chatenvelope"
            f" FOR VALUES FROM ('{month.isoformat()}') TO ('{following.isoformat()}')"
        )
        cursor.execute("ALTER TABLE messaging_chatenvelope DISABLE TRIGGER messaging_guard_envelope")
        with rls_transaction(SYSTEM_CONTEXT):
            ChatEnvelope.objects.create(
                id=envelope_id,
                server_created_at=moment,
                room_id=room.room_id,
                room_seq=0,
                kind="application",
                epoch=0,
                sender_user=room.opener.user,
                sender_device_id=room.opener.id,
                mls_wire_bytes=os.urandom(80),
                linked_attachment_ids=[],
                franking_commitment=os.urandom(32),
                server_franking_key_id=1,
                server_franking_tag=os.urandom(32),
            )
        cursor.execute("ALTER TABLE messaging_chatenvelope ENABLE TRIGGER messaging_guard_envelope")
    return envelope_id


def ask_to_purge(envelope_id: uuid.UUID) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        run("SELECT set_config(%s, 'on', true)", RETENTION_PURGE_SETTING)
        run("DELETE FROM messaging_chatenvelope WHERE id = %s", envelope_id)


def test_old_messages_go_once_their_time_is_over() -> None:
    one, two = colleagues()
    room = talk(one, two)
    recent, _ = room.say(one)
    old = aged(room, 400)
    assert upkeep.purge_old_messages(timezone.now()) == 1
    with rls_transaction(SYSTEM_CONTEXT):
        assert not ChatEnvelope.objects.filter(id=old).exists()
        assert ChatEnvelope.objects.filter(id=recent.id).exists()


def test_the_title_goes_with_the_last_message() -> None:
    one, two = colleagues()
    silent, busy = talk(one, Invitee(two.user.pk), title="Term plans"), talk(one, two, title="Bus times")
    aged(silent, 400)
    aged(busy, 470)
    assert upkeep.purge_old_messages(timezone.now()) == 2
    assert (silent.row().sealed_title, busy.row().sealed_title != "") == ("", True)


@pytest.mark.parametrize("kind", ["chat_room", "user", "beneficiary"])
def test_a_held_message_stays_even_when_the_purge_asks_for_it(kind: str) -> None:
    room, beneficiary_id = about_a_graduate()
    old = aged(room, 3 * 365 + 40)
    held = {"chat_room": room.room_id, "user": room.opener.user.pk, "beneficiary": beneficiary_id}
    with rls_transaction(SYSTEM_CONTEXT):
        LegalHold.objects.create(
            subject_kind=kind,
            subject_id=held[kind],
            hold_scope_key="a" * 64,
            hold_origin="safeguarding",
            reason="Kept for an open case.",
            placed_by=room.opener.user,
            placed_at=timezone.now(),
        )
    assert upkeep.purge_old_messages(timezone.now()) == 0
    with pytest.raises(DatabaseError, match="append-only"):
        ask_to_purge(old)


def test_a_hold_on_the_record_that_was_kept_also_keeps_messages_filed_under_its_duplicate() -> None:
    room, duplicate_id = about_a_graduate()
    aged(room, 3 * 365 + 40)
    with rls_transaction(SYSTEM_CONTEXT):
        kept = new_beneficiary(Beneficiary.objects.get(pk=duplicate_id).school)
        Beneficiary.objects.filter(pk=duplicate_id).update(
            merged_into=kept,
            user=None,
            archived_at=timezone.now(),
            archive_reason="Merged as a duplicate.",
        )
        LegalHold.objects.create(
            subject_kind="beneficiary",
            subject_id=kept.pk,
            hold_scope_key="a" * 64,
            hold_origin="safeguarding",
            reason="Kept for an open case.",
            placed_by=room.opener.user,
            placed_at=timezone.now(),
        )
    assert upkeep.purge_old_messages(timezone.now()) == 0


def test_a_recent_message_stays_even_when_the_purge_asks_for_it() -> None:
    one, two = colleagues()
    room = talk(one, two)
    recent, _ = room.say(one)
    with pytest.raises(DatabaseError, match="append-only"):
        ask_to_purge(recent.id)


def test_a_reported_message_cannot_go_while_the_report_points_to_it() -> None:
    one, two = colleagues()
    room = talk(one, two)
    report = reports.submit_report(one.user, reported(room, two), now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        run("ALTER TABLE messaging_chatenvelope DISABLE TRIGGER USER")
    with pytest.raises(DatabaseError), transaction.atomic(), rls_transaction(SYSTEM_CONTEXT):
        run("DELETE FROM messaging_chatenvelope WHERE id = %s", report.reported_envelope_id)


def test_reports_are_closed_to_uncleared_administrators_and_to_the_accused() -> None:
    accused, reader, uncleared = custodian("Accused"), custodian("Reader"), staff(Role.SYSTEM_ADMIN)
    room = talk(device_of(uncleared), device_of(accused))
    reports.submit_report(
        uncleared,
        reports.NewReport(uuid.uuid4(), "A concern.", room.room_id, reported_user_id=accused.pk),
        now=timezone.now(),
    )
    seen = {}
    for name, person in {"accused": accused, "reader": reader, "uncleared": uncleared}.items():
        with as_probe(context_of(person)):
            seen[name] = ChatSafeguardingReport.objects.count()
    assert seen == {"accused": 0, "reader": 1, "uncleared": 0}


def test_a_welcome_opens_only_for_the_device_it_was_made_for() -> None:
    one, two = colleagues()
    other = device_of(two.user)
    talk(one, two)
    counts = []
    for device in (two, other):
        with as_probe(context_of(two.user)):
            run("SELECT set_config(%s, %s, true)", DEVICE_SETTING, str(device.id))
            counts.append(ChatWelcome.objects.count())
    with as_probe(context_of(one.user)):
        run("SELECT set_config(%s, %s, true)", DEVICE_SETTING, str(two.id))
        counts.append(ChatWelcome.objects.count())
    assert counts == [1, 0, 0]


def test_a_backup_opens_for_its_owner_only_and_takes_no_other_key_settings() -> None:
    one, two = colleagues()
    parts = {"salt": os.urandom(32), "nonce": bytes(12), "ciphertext": bytes(100), "key_commit_tag": os.urandom(32)}
    vault.store_vault(one.user, vault.SealedKeys(KdfProfile.RECOVERY_CODE, **parts), 0, now=timezone.now())
    with as_probe(context_of(two.user)):
        assert not EncryptedKeyVault.objects.exists()
    with as_probe(context_of(one.user)):
        assert EncryptedKeyVault.objects.count() == 1
    weak = EncryptedKeyVault(
        user=two.user, kdf_profile="argon2id_v1_1mib_t1_p1", version=1, updated_at=timezone.now(), **parts
    )
    with pytest.raises(DatabaseError), rls_transaction(SYSTEM_CONTEXT):
        weak.save(force_insert=True)


def test_the_key_log_only_grows_and_other_peoples_keys_stay_hidden() -> None:
    one, two = colleagues()
    changes = (
        "UPDATE messaging_chatkeytransparencyentry SET event = event",
        "DELETE FROM messaging_chatkeytransparencyentry",
    )
    for change in changes:
        with pytest.raises(DatabaseError, match="append-only"), rls_transaction(SYSTEM_CONTEXT):
            run(change)
    with as_probe(context_of(one.user)):
        assert not DeviceKeyPackage.objects.filter(device=two.id).exists()


def test_the_scheduled_command_prepares_months_and_does_the_rest_when_one_step_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    part = "messaging_chatenvelope_" + months_from_now(3)
    run(f"ALTER TABLE messaging_chatenvelope DETACH PARTITION {part}")
    run(f"DROP TABLE {part}")

    def fail(now: datetime) -> int:
        raise RuntimeError("This step fails.")

    monkeypatch.setattr(upkeep, "purge_old_messages", fail)
    monkeypatch.setattr(upkeep, "settle_rooms", fail)
    with caplog.at_level("INFO"), pytest.raises(CommandError):
        call_command("kh_tend_chat")
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [part])
        assert cursor.fetchone() == (True,)
    events = {getattr(record, "event", None): record for record in caplog.records}
    assert events["chat_months_ahead"].__dict__["months"] == 3
    assert "chat_upkeep_failed" in events


def months_from_now(count: int) -> str:
    at = timezone.now()
    year, month = divmod(at.year * 12 + at.month - 1 + count, 12)
    return f"y{year}m{month + 1:02}"


def test_months_are_ready_ahead_and_only_the_server_prepares_them() -> None:
    assert upkeep.provide_months(timezone.now()) == 3
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_inherits WHERE inhparent = 'messaging_chatenvelope'::regclass")
        (parts,) = cursor.fetchone()
    assert parts >= 4
    one, _ = colleagues()
    with pytest.raises(DatabaseError), as_probe(context_of(one.user)):
        run("SELECT messaging_add_envelope_months(3)")
