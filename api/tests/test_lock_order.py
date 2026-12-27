from __future__ import annotations

import uuid
from collections.abc import Callable
from functools import partial

import pytest
from django.db import connection, transaction

from apps.identity.services.locking import hold_accounts, lock_accounts, lock_admin_roster, lock_scope_name
from apps.identity.services.scopes import hold_scope
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockOrderViolationError, LockRank, assert_lock_rank
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.publications.services.snapshots import lock_publications
from apps.retention.services.locks import lock_holds, lock_subject
from tests.people import new_account

pytestmark = pytest.mark.django_db

ANYONE = uuid.UUID(int=1)
# In the order they must be taken.
LOCKS: list[tuple[str, Callable[[], object]]] = [
    ("subject", lambda: lock_subject("beneficiary", ANYONE)),
    ("legal holds", lock_holds),
    ("publications", lock_publications),
    ("administrator roster", lock_admin_roster),
    ("scope name", lambda: lock_scope_name("EVENT", "Camp")),
    ("accounts", lambda: lock_accounts(ANYONE)),
    ("scope", lambda: hold_scope(ANYONE)),
    ("audit chain", lambda: record_audit_event(action="test", resource_type="test", outcome="success")),
]


def test_the_ranks_are_the_agreed_eleven() -> None:
    assert [(rank.name, rank.value) for rank in LockRank] == [
        ("IDEMPOTENCY", 1),
        ("SUBJECT_HOLD_PUBLICATION", 2),
        ("ROSTER_AND_SCOPE_NAME", 3),
        ("ACCOUNTS", 4),
        ("SCOPE_NODE", 5),
        ("GOVERNANCE_CONTAINER", 6),
        ("GRANTS_DEVICES_RULES", 7),
        ("DOMAIN_AGGREGATE", 8),
        ("OUTBOX", 9),
        ("KEY_TRANSPARENCY", 10),
        ("AUDIT_CHAIN", 11),
    ]


def test_every_lock_can_be_taken_in_order_and_again() -> None:
    with transaction.atomic():
        for _, take in LOCKS:
            take()
            take()


@pytest.mark.parametrize("later", range(1, len(LOCKS)), ids=[name for name, _ in LOCKS[1:]])
def test_no_lock_follows_one_that_must_come_after_it(later: int) -> None:
    for name, take_earlier in LOCKS[:later]:
        with transaction.atomic():
            LOCKS[later][1]()
            with pytest.raises(LockOrderViolationError):
                take_earlier()
            assert name


def test_holding_accounts_has_the_rank_of_locking_them() -> None:
    with transaction.atomic():
        hold_accounts(ANYONE)
        lock_accounts(ANYONE)
        with pytest.raises(LockOrderViolationError):
            lock_admin_roster()


@pytest.mark.parametrize("held", LockRank)
def test_every_rank_refuses_the_ones_before_it(held: LockRank) -> None:
    with transaction.atomic():
        assert_lock_rank(held, "held")
        for wanted in LockRank:
            if wanted < held:
                with pytest.raises(LockOrderViolationError, match=wanted.name):
                    assert_lock_rank(wanted, "wanted")
        assert_lock_rank(held, "held again")


def test_a_nested_block_belongs_to_the_transaction_around_it() -> None:
    with transaction.atomic():
        with transaction.atomic():
            lock_accounts(ANYONE)
        with pytest.raises(LockOrderViolationError):
            lock_admin_roster()


def test_a_lock_that_is_held_can_be_taken_again_later() -> None:
    other = uuid.UUID(int=2)
    with transaction.atomic():
        lock_subject("beneficiary", ANYONE)
        lock_accounts(ANYONE)
        lock_accounts(other)
        record_audit_event(action="test", resource_type="test", outcome="success")
        lock_accounts(ANYONE, other)
        lock_subject("beneficiary", ANYONE)
        with pytest.raises(LockOrderViolationError):
            lock_accounts(ANYONE, uuid.UUID(int=3))
        with pytest.raises(LockOrderViolationError):
            lock_subject("beneficiary", other)


def test_reads_are_counted_before_the_audit_chain_is_held() -> None:
    person = new_account()
    count = partial(guard_sensitive_read, actor_id=person.pk, resource_type="test")
    with transaction.atomic():
        record_audit_event(action="test", resource_type="test", outcome="success")
        with pytest.raises(LockOrderViolationError):
            count(record_ids=[ANYONE])
    with transaction.atomic():
        count(record_ids=[ANYONE])
        record_audit_event(action="test", resource_type="test", outcome="success")
        count(record_ids=[uuid.UUID(int=2)])


def test_sharing_an_account_is_not_holding_it_alone() -> None:
    with transaction.atomic():
        hold_accounts(ANYONE)
        record_audit_event(action="test", resource_type="test", outcome="success")
        hold_accounts(ANYONE)
        with pytest.raises(LockOrderViolationError):
            lock_accounts(ANYONE)


def test_the_next_transaction_starts_afresh() -> None:
    for _ in range(2):
        with transaction.atomic():
            lock_admin_roster()
            lock_accounts(ANYONE)


@pytest.mark.django_db(transaction=True)
def test_a_lock_outside_a_transaction_is_not_remembered() -> None:
    assert not connection.in_atomic_block
    assert_lock_rank(LockRank.AUDIT_CHAIN, "audit chain")
    with transaction.atomic():
        assert_lock_rank(LockRank.IDEMPOTENCY, "idempotency key")


def test_the_check_is_off_where_people_are_served(settings: pytest.FixtureRequest) -> None:
    settings.CHECK_LOCK_ORDER = False  # type: ignore[attr-defined]
    with transaction.atomic():
        assert_lock_rank(LockRank.AUDIT_CHAIN, "audit chain")
        assert_lock_rank(LockRank.IDEMPOTENCY, "idempotency key")
