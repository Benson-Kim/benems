"""Committee budgets over the API, as the people on a committee use them."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.finance.db import budget_rules
from apps.finance.domain import budget_governance as domain
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role
from tests.finance.budget_support import Board, funded, lines_of, new_board
from tests.finance.support import REASON, Treasury, across, open_books
from tests.people import send as send_to
from tests.people import signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
BUSES = {"category": "TRAVEL", "description": "Buses", "amount_minor": 1_000_000, "is_admin_overhead": False}
LUNCHES = {**BUSES, "category": "MEALS", "description": "Lunches"}


@pytest.fixture
def board(db: None) -> Board:
    return new_board()


def send(client: Client, path: str, body: object | None = None, **extra: Any) -> Any:
    return send_to(client, f"/api/v1/finance/{path}", body, **extra)


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.content
    return response.json()


def read(client: Client, path: str, **query: Any) -> Any:
    return ok(client.get(f"/api/v1/finance/{path}", query))


def terms(board: Board, **extra: Any) -> dict[str, Any]:
    today = timezone.localdate()
    return {
        "workspace_id": str(board.place.pk),
        "hierarchy_level": "COMMITTEE",
        "currency": "KES",
        "title": "Travel this year",
        "starts_on": today.isoformat(),
        "ends_on": today.replace(year=today.year + 1, day=1).isoformat(),
        "minor_virement_max_minor": 100_000,
        "parent_id": None,
        "subject_id": None,
        **extra,
    }


def test_a_budget_goes_from_a_draft_to_reserved_money(board: Board) -> None:
    treasurer, chair = signed_in(board.treasurer), signed_in(board.chair)
    budget = ok(send(treasurer, "budgets", terms(board)), 201)
    path = f"budgets/{budget['id']}"
    assert (budget["status"], budget["own_office"], budget["lines"]) == ("DRAFT", "treasurer", [])
    budget = ok(send(treasurer, f"{path}/lines", {"lines": [BUSES, LUNCHES]}, method="put", version=1))
    budget = ok(send(treasurer, f"{path}/submit", version=budget["version"]))

    item = board.adopted()
    [unused] = read(chair, "unused-motions", workspace_id=str(board.place.pk))["items"]
    assert unused["id"] == str(item.pk)
    budget = ok(send(chair, f"{path}/ratify", {"motion_id": unused["id"]}, version=budget["version"]))
    assert (budget["status"], budget["ratified_motion_title"]) == ("ACTIVE", item.title)

    pool = funded()
    [usable] = read(treasurer, f"{path}/usable-pools")["items"]
    assert usable["id"] == str(pool.pk)
    assert "balance_minor" not in usable
    line = f"governance-lines/{budget['lines'][0]['id']}"
    order = {
        "fund_pool_id": usable["id"],
        "source_type": "PURCHASE_COMMITMENT",
        "source_id": None,
        "description": "Bus hire order",
        "amount_minor": 400_000,
    }
    held = ok(send(treasurer, f"{line}/encumbrances", order), 201)
    held = ok(
        send(
            treasurer,
            f"encumbrances/{held['id']}/release",
            {"amount_minor": 100_000, "reason": REASON},
            version=held["version"],
        )
    )
    assert (held["remaining_minor"], held["released_minor"]) == (300_000, 100_000)
    assert [row["kind"] for row in read(chair, f"encumbrances/{held['id']}/events")["items"]] == [
        "RESERVED",
        "RELEASED",
    ]
    [listed] = read(chair, "budgets")["items"]
    assert listed["totals"]["encumbered_minor"] == 300_000


def test_a_motion_that_was_used_answers_409(board: Board) -> None:
    item = board.adopted()
    board.ratify(board.sent(), item)
    budget = board.sent()
    response = send(
        signed_in(board.chair), f"budgets/{budget.pk}/ratify", {"motion_id": str(item.pk)}, version=budget.version
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "motion_already_used"


def test_an_override_and_a_move_are_asked_for_and_agreed(board: Board) -> None:
    treasurer, chair = signed_in(board.treasurer), signed_in(board.chair)
    [source, target] = lines_of(board.active())
    more = ok(
        send(
            treasurer,
            f"governance-lines/{source.pk}/variance-overrides",
            {"amount_minor": 50_000, "reason": REASON},
        ),
        201,
    )
    more = ok(send(chair, f"variance-overrides/{more['id']}/approve", {"motion_id": None}, version=1))
    assert more["status"] == "APPROVED"
    assert len(read(chair, f"governance-lines/{source.pk}/variance-overrides")["items"]) == 1

    move = ok(
        send(
            treasurer,
            "virements",
            {
                "source_line_id": str(source.pk),
                "target_line_id": str(target.pk),
                "amount_minor": 50_000,
                "reason": REASON,
            },
        ),
        201,
    )
    assert move["tier"] == "INTRA_MINOR"
    move = ok(send(chair, f"virements/{move['id']}/approve", {"motion_id": None}, version=1))
    assert move["status"] == "EXECUTED"
    [listed] = read(chair, "virements", budget_id=str(source.budget_id))["items"]
    assert listed["id"] == move["id"]


def test_a_committee_that_is_shown_a_budget_sees_figures_and_nobody_else_sees_it(board: Board) -> None:
    second, third = new_board(), new_board()
    budget = board.active()
    board.encumber(lines_of(budget)[0], funded())
    board.share(budget, second)
    reader, outsider = signed_in(second.treasurer), signed_in(third.treasurer)
    shown = read(reader, f"budgets/{budget.pk}")
    assert (shown["is_shared"], shown["own_office"], shown["prepared_by"]) == (True, None, None)
    assert [shown[name] for name in ("ratified_motion_id", "submitted_at", "ratified_at", "parent_id")] == [None] * 4
    assert shown["lines"][0]["encumbered_minor"] == 100_000
    assert read(reader, f"governance-lines/{shown['lines'][0]['id']}/encumbrances")["items"] == []
    [link] = ok(reader.get("/api/v1/collaboration-links"))["items"]
    assert (link["resource_type"], link["record_title"]) == ("finance_budget", budget.title)
    assert read(outsider, "budgets")["items"] == []
    assert outsider.get(f"/api/v1/finance/budgets/{budget.pk}").status_code == 404
    assert send(outsider, f"budgets/{budget.pk}/submit", version=budget.version).status_code in {403, 404}


def test_keepers_of_the_funds_read_budgets_and_change_none(board: Board) -> None:
    keeper, budget = signed_in(across(Role.LEADERSHIP_COORDINATOR)), board.draft()
    assert read(keeper, f"budgets/{budget.pk}")["own_office"] is None
    assert send(keeper, f"budgets/{budget.pk}/submit", version=budget.version).status_code == 403
    assert signed_in(across(Role.CONTENT_EDITOR)).get("/api/v1/finance/budgets").status_code == 403


def test_a_write_needs_every_term_and_the_version_it_was_made_from(board: Board) -> None:
    treasurer, budget = signed_in(board.treasurer), board.draft()
    incomplete = {key: value for key, value in terms(board).items() if key in {"title", "starts_on", "ends_on"}}
    assert send(treasurer, f"budgets/{budget.pk}", incomplete, method="put", version=2).status_code == 400
    full = {
        key: value for key, value in terms(board).items() if key not in {"workspace_id", "hierarchy_level", "currency"}
    }
    assert send(treasurer, f"budgets/{budget.pk}", full, method="put", version=1).status_code == 412
    assert ok(send(treasurer, f"budgets/{budget.pk}", full, method="put", version=2))["title"] == "Travel this year"


def test_a_pool_keeps_the_conditions_it_was_opened_with(board: Board) -> None:
    officer = across(Role.LEADERSHIP_COORDINATOR)
    open_books(officer)
    keeper = signed_in(officer)
    conditions = {
        "kind": "DONOR_RESTRICTED_PURPOSE",
        "allowed_committee_ids": [str(board.place.pk)],
        "allowed_categories": ["MEALS"],
        "max_admin_overhead_bps": 1_000,
        "available_from": None,
        "expires_on": None,
    }
    pool = ok(
        send(keeper, "pools", {"code": "MEALS", "name": "Meals", "currency": "KES", "restriction": conditions}), 201
    )
    assert (pool["restriction"], pool["encumbered_minor"]) == (conditions, 0)
    unknown = {**conditions, "allowed_committee_ids": ["00000000-0000-4000-8000-000000000000"]}
    body = {"code": "OTHER", "name": "Other", "currency": "KES", "restriction": unknown}
    assert send(keeper, "pools", body).status_code == 400


def test_an_event_line_counts_against_a_ceiling_its_staff_can_choose(board: Board, treasury: Treasury) -> None:
    budget = board.active(level=domain.BudgetHierarchyLevel.EVENT, subject_id=treasury.event.pk)
    budgeter, base = signed_in(treasury.budgeter), f"events/{treasury.event.pk}"
    offered = read(budgeter, f"{base}/ceilings")["items"]
    assert {row["id"] for row in offered} == {str(line.pk) for line in lines_of(budget)}
    body = {
        "category": "TRAVEL",
        "description": "Buses",
        "currency": "KES",
        "planned_minor": 10_000,
        "governance_line_id": offered[0]["id"],
    }
    assert ok(send(budgeter, f"{base}/budget-lines", body), 201)["governance_line_id"] == offered[0]["id"]


def test_only_a_treasurer_lists_what_a_budget_can_be_for(board: Board, treasury: Treasury) -> None:
    query = {"workspace_id": str(board.place.pk), "level": "EVENT", "search": treasury.event.name}
    found = read(signed_in(board.treasurer), "budget-subjects", **query)["items"]
    assert {"id": str(treasury.event.pk), "name": treasury.event.name} in found
    assert read(signed_in(board.treasurer), "budget-subjects", **{**query, "level": "COMMITTEE"})["items"] == []
    for person in (board.chair, new_board().treasurer):
        refused = signed_in(person).get("/api/v1/finance/budget-subjects", query)
        assert refused.status_code in {403, 404}


def test_an_allocation_is_named_when_money_is_reserved_for_it(board: Board) -> None:
    [line, _], pool = lines_of(board.active()), funded()
    body = {
        "fund_pool_id": str(pool.pk),
        "source_type": "MISSION_ALLOCATION",
        "source_id": None,
        "description": "Buses for the visit",
        "amount_minor": 1_000,
    }
    refused = send(signed_in(board.treasurer), f"governance-lines/{line.pk}/encumbrances", body)
    assert refused.status_code == 400, refused.content


def test_the_database_holds_the_same_limits_as_the_rules() -> None:
    assert (budget_rules.BPS, budget_rules.MAX_VARIANCE_BPS, budget_rules.MAX_MINOR_VIREMENT_BPS) == (
        domain.BPS,
        domain.MAX_VARIANCE_BPS,
        domain.MAX_MINOR_VIREMENT_BPS,
    )
    assert set(budget_rules.KEEPERS) == {str(role) for role in RULES[Action.FINANCE_POOL_VIEW].roles}
