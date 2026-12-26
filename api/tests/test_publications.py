"""Preparing and publishing figures: two people, nothing recoverable, and no name kept."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta
from typing import Any

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, override_settings
from django.utils import timezone

from apps.identity.api import decorators
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, UserSession
from apps.platform.domain.errors import ConflictError
from apps.platform.models import AuditEvent
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.publications.domain.figures import EarlierFigures
from apps.publications.models import DRAFT_LIFETIME, MembershipKey, PublicationSnapshot, SnapshotCohort
from apps.publications.services import membership, snapshots
from tests.conftest import post, sign_in, under
from tests.file_world import Graduates, graduates

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]


@pytest.fixture
def source() -> Iterator[Graduates]:
    with graduates() as people:
        yield people


def _prepare(client: Client) -> Any:
    return post(client, "/api/v1/publications", {"source": "test-graduates"})


def _publish(client: Client, publication_id: str) -> Any:
    return post(client, f"/api/v1/publications/{publication_id}/publish")


def _shown(figures: dict[str, Any]) -> dict[str, str]:
    return {cell["label"]: cell["text"] for cell in [figures["total"], *figures["tables"][0]["cells"]]}


@pytest.fixture
def team(make_user: MakeUser) -> tuple[Client, Client]:
    return sign_in(make_user(Role.CONTENT_EDITOR)), sign_in(make_user(Role.CONTENT_APPROVER))


def test_figures_are_prepared_by_one_person_and_published_by_another(
    team: tuple[Client, Client], source: Graduates, make_user: MakeUser
) -> None:
    editor, approver = team
    reader = sign_in(make_user(Role.SCHOOL_LIAISON))
    source.set(y2023=3, y2024=12, y2025=40)
    draft = _prepare(editor)
    assert draft.status_code == 201
    assert _shown(draft.json()["figures"]) == {
        "Total": "55",
        "y2023": "Suppressed",
        "y2024": "Suppressed",
        "y2025": "40",
    }
    publication_id = draft.json()["id"]
    assert reader.get("/api/v1/public-figures").json() == {"smallest_group": 5, "items": []}
    published = _publish(approver, publication_id)
    assert (published.status_code, published.json()["status"]) == (200, "published")
    assert published.json()["figures"]["tables"] == draft.json()["figures"]["tables"]
    current = reader.get("/api/v1/public-figures").json()["items"]
    assert [_shown(item)["Total"] for item in current] == ["55"]
    assert _publish(approver, publication_id).status_code == 409


def test_nobody_publishes_figures_they_prepared(make_user: MakeUser, source: Graduates) -> None:
    source.set(a=20)
    both = make_user(Role.CONTENT_EDITOR, Role.CONTENT_APPROVER)
    client = sign_in(both)
    publication_id = _prepare(client).json()["id"]
    assert _publish(client, publication_id).status_code == 403
    with rls_transaction(SYSTEM_CONTEXT), pytest.raises(IntegrityError), transaction.atomic():
        PublicationSnapshot.objects.filter(pk=publication_id).update(
            status="published", sequence=1, published_by=both, published_at=timezone.now()
        )


def test_neither_hidden_values_nor_names_are_stored(team: tuple[Client, Client], source: Graduates) -> None:
    source.set(rare=3, small=7, large=40)
    _publish(team[1], _prepare(team[0]).json()["id"])
    with rls_transaction(SYSTEM_CONTEXT):
        snapshot = PublicationSnapshot.objects.get()
        stored = json.dumps([snapshot.figures, SnapshotCohort.objects.get().members])
        events = json.dumps(list(AuditEvent.objects.values_list("metadata", flat=True)))
        assert len(SnapshotCohort.objects.get().members) == 50
        assert MembershipKey.objects.get().sealed_key
    for person in source.groups:
        assert person not in stored
        assert person not in events
    values = [cell["value"] for cell in snapshot.figures["tables"][0]["cells"]]
    assert sorted(value for value in values if value is not None) == [40]


def test_a_change_of_a_few_people_is_not_visible_in_the_next_figures(
    team: tuple[Client, Client], source: Graduates
) -> None:
    editor, approver = team
    source.set(a=20, b=30)
    _publish(approver, _prepare(editor).json()["id"])
    source.set(a=20, b=32)
    second = _prepare(editor).json()
    assert _shown(second["figures"]) == {"Total": "Suppressed"}
    assert _publish(approver, second["id"]).status_code == 200
    source.set(a=20, b=33)
    assert _shown(_prepare(editor).json()["figures"]) == {"Total": "Suppressed"}, "the first still counts"
    source.set(a=20, b=40)
    assert _shown(_prepare(editor).json()["figures"])["Total"] == "60"


@pytest.mark.parametrize("discard", [False, True])
def test_two_drafts_do_not_show_which_group_one_person_joined(
    team: tuple[Client, Client], source: Graduates, discard: bool
) -> None:
    editor, _ = team
    source.set(a=20, b=30)
    first = _prepare(editor).json()
    assert _shown(first["figures"])["b"] == "30"
    if discard:
        assert post(editor, f"/api/v1/publications/{first['id']}/discard").status_code == 200
    source.set(a=20, b=31)
    assert _shown(_prepare(editor).json()["figures"]) == {"Total": "Suppressed"}


def test_figures_prepared_at_the_same_moment_are_not_both_kept(
    make_user: MakeUser, source: Graduates, monkeypatch: pytest.MonkeyPatch
) -> None:
    source.set(a=20, b=30)
    first, second = make_user(Role.CONTENT_EDITOR), make_user(Role.CONTENT_EDITOR)
    read = membership.earlier_figures

    def interrupted(recalled: membership.Recalled) -> list[EarlierFigures]:
        monkeypatch.setattr(membership, "earlier_figures", read)
        with under(None):
            snapshots.prepare_figures(second, source.key)
        return read(recalled)

    monkeypatch.setattr(membership, "earlier_figures", interrupted)
    with pytest.raises(ConflictError):
        snapshots.prepare_figures(first, source.key)


def test_a_publication_during_the_search_leaves_no_draft_behind(
    make_user: MakeUser, source: Graduates, monkeypatch: pytest.MonkeyPatch
) -> None:
    source.set(a=20, b=30)
    editor, approver = make_user(Role.CONTENT_EDITOR), make_user(Role.CONTENT_APPROVER)
    waiting = snapshots.prepare_figures(editor, source.key)
    read = membership.earlier_figures

    def interrupted(recalled: membership.Recalled) -> list[EarlierFigures]:
        with under(None):
            snapshots.publish_figures(approver, waiting.pk)
        return read(recalled)

    monkeypatch.setattr(membership, "earlier_figures", interrupted)
    with pytest.raises(ConflictError):
        snapshots.prepare_figures(editor, source.key)
    with rls_transaction(SYSTEM_CONTEXT):
        assert SnapshotCohort.objects.count() == 1


def test_sending_the_same_request_again_prepares_one_draft(team: tuple[Client, Client], source: Graduates) -> None:
    source.set(a=20)
    body, key = {"source": source.key}, uuid.uuid4().hex
    first, again = (post(team[0], "/api/v1/publications", body, key=key) for _ in range(2))
    assert (first.status_code, again.status_code) == (201, 201)
    assert first.json()["id"] == again.json()["id"]
    with rls_transaction(SYSTEM_CONTEXT):
        assert PublicationSnapshot.objects.count() == 1
    assert team[0].post("/api/v1/publications", body, content_type="application/json").status_code == 400


def test_discarding_needs_a_fresh_second_factor(make_user: MakeUser, source: Graduates) -> None:
    source.set(a=20)
    editor = make_user(Role.CONTENT_EDITOR)
    publication_id = _prepare(sign_in(editor)).json()["id"]
    stale = sign_in(editor, step_up=False)
    UserSession.objects.filter(user=editor).update(mfa_verified_at=None)
    refused = post(stale, f"/api/v1/publications/{publication_id}/discard")
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "step_up_required")


def test_reading_and_preparing_are_limited(
    team: tuple[Client, Client], source: Graduates, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decorators, "check_rate_limit", lambda key, limit, window: check_rate_limit(key, 2, window))
    assert [team[0].get("/api/v1/public-figures").status_code for _ in range(3)] == [200, 200, 429]
    assert [_prepare(team[0]).status_code for _ in range(3)] == [400, 400, 429], "nobody to count, and still counted"


def test_figures_prepared_before_another_publication_must_be_prepared_again(
    team: tuple[Client, Client], source: Graduates
) -> None:
    editor, approver = team
    source.set(a=20, b=30)
    first = _prepare(editor).json()["id"]
    source.set(a=20, b=31)
    second = _prepare(editor).json()["id"]
    assert _publish(approver, first).status_code == 200
    late = _publish(approver, second)
    assert late.status_code == 409
    assert "Prepare them again" in late.json()["error"]["message"]


def test_without_its_key_nothing_new_can_be_prepared(
    team: tuple[Client, Client], source: Graduates, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor, approver = team
    source.set(a=20)
    _publish(approver, _prepare(editor).json()["id"])
    # The database refuses to remove the key, so this stands for a backup restored without it.
    monkeypatch.setattr(MembershipKey, "objects", MembershipKey.objects.none())
    assert _prepare(editor).status_code == 409


def test_the_key_survives_a_change_of_encryption_keys(team: tuple[Client, Client], source: Graduates) -> None:
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    editor, approver = team
    source.set(a=20)
    with override_settings(MFA_ENCRYPTION_KEYS=[old]):
        _publish(approver, _prepare(editor).json()["id"])
    with override_settings(MFA_ENCRYPTION_KEYS=[new, old]):
        call_command("kh_reseal_secrets")
    source.set(a=21)
    with override_settings(MFA_ENCRYPTION_KEYS=[new]):
        assert _shown(_prepare(editor).json()["figures"])["Total"] == "Suppressed"


def test_drafts_lapse_and_can_be_discarded(team: tuple[Client, Client], source: Graduates) -> None:
    editor, approver = team
    source.set(a=20)
    discarded, lapsed = _prepare(editor).json()["id"], _prepare(editor).json()["id"]
    assert post(approver, f"/api/v1/publications/{discarded}/discard").json()["status"] == "discarded"
    assert _publish(approver, discarded).status_code == 409
    with rls_transaction(SYSTEM_CONTEXT):
        PublicationSnapshot.objects.filter(pk=lapsed).update(prepared_at=timezone.now() - DRAFT_LIFETIME)
    assert _publish(approver, lapsed).status_code == 409
    snapshots.remove_lapsed(timezone.now() + timedelta(seconds=1))
    with rls_transaction(SYSTEM_CONTEXT):
        assert SnapshotCohort.objects.count() == 2, "later figures are still compared with what was read"
        assert set(PublicationSnapshot.objects.values_list("status", flat=True)) == {"discarded"}


def test_roles_without_a_part_in_publishing_are_refused(
    make_user: MakeUser, team: tuple[Client, Client], source: Graduates
) -> None:
    source.set(a=20)
    publication_id = _prepare(team[0]).json()["id"]
    outsider = sign_in(make_user(Role.EVENT_COORDINATOR))
    assert _prepare(outsider).status_code == 403
    assert outsider.get("/api/v1/publications/sources").status_code == 403
    assert _publish(outsider, publication_id).status_code == 403
    assert _publish(team[0], publication_id).status_code == 403
    assert post(outsider, f"/api/v1/publications/{publication_id}/discard").status_code == 403
    assert Client().get("/api/v1/public-figures").status_code == 401
    assert [item["key"] for item in team[0].get("/api/v1/publications/sources").json()["items"]] == [source.key]


def test_the_export_of_public_figures_holds_only_what_is_public(
    make_user: MakeUser, team: tuple[Client, Client], source: Graduates
) -> None:
    source.set(rare=3, small=7, large=40)
    _publish(team[1], _prepare(team[0]).json()["id"])
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    body = {"dataset": "public-counts", "format": "csv", "purpose": "Figures for the website"}
    made = post(client, "/api/v1/exports", body).json()
    assert (made["approval_required"], made["personal_records"], made["row_count"]) == (False, 0, 4)
    call_command("process_files", "--once")
    response: Any = client.post(f"/api/v1/exports/{made['id']}/download", {}, content_type="application/json")
    lines = b"".join(response.streaming_content).decode("utf-8-sig").splitlines()
    day = timezone.now().date().isoformat()
    assert [line.replace('"', "") for line in lines[1:]] == [
        f"Graduates,Everyone,Total,50,{day}",
        f"Graduates,By year,large,40,{day}",
        f"Graduates,By year,rare,Suppressed,{day}",
        f"Graduates,By year,small,Suppressed,{day}",
    ]
