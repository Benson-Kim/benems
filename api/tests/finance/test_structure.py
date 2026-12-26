"""What must stay true of the code itself: layers, stored personal data and the roles the database knows."""

from __future__ import annotations

import ast
from importlib import import_module
from pathlib import Path

import pytest

from apps.exports.domain.datasets import dataset
from apps.finance.exports import DATASETS
from apps.identity.domain.policy import RULES, Action
from apps.platform.services.personal_data import registry

APP = Path(__file__).resolve().parents[2] / "apps" / "finance"
DOMAIN = sorted((APP / "domain").glob("*.py"))
VIEWS = sorted((APP / "api" / "views").glob("*.py"))
STANDARD = {"__future__", "uuid", "collections", "dataclasses", "datetime", "enum", "typing", "zoneinfo"}
RULES_MIGRATION = import_module("apps.finance.migrations.0002_finance_rules")


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name} uses a relative import"
            found.add(node.module or "")
    return found


@pytest.mark.parametrize("path", DOMAIN, ids=lambda path: path.name)
def test_the_domain_imports_only_plain_python_and_domain_code(path: Path) -> None:
    allowed = ("apps.platform.domain", "apps.finance.domain")
    assert {n for n in _imports(path) if n.split(".")[0] not in STANDARD and not n.startswith(allowed)} == set()


@pytest.mark.parametrize("path", VIEWS, ids=lambda path: path.name)
def test_views_never_query(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr in {"objects", "_default_manager"}]
    assert not [n for n in _imports(path) if n.startswith(("django.db", "apps.finance.models"))]


def test_there_is_something_to_check() -> None:
    assert {path.name for path in DOMAIN} >= {"enums.py", "errors.py", "rules.py"}
    assert {path.name for path in VIEWS} >= {"allocations.py", "budgets.py", "pools.py"}


def test_finance_stands_apart_from_the_mission_records() -> None:
    for path in APP.rglob("*.py"):
        assert not [name for name in _imports(path) if name.startswith("apps.missions")], path


def test_every_stored_field_is_classified() -> None:
    assert registry.unclassified(["finance"]) == []


def test_all_four_datasets_can_be_exported() -> None:
    keys = {"finance_budget_lines", "finance_records", "finance_allocations", "finance_pool_movements"}
    assert {item.key for item in DATASETS} == keys
    assert all(dataset(key) is not None for key in keys)


@pytest.mark.parametrize(
    ("copied", "actions"),
    [
        ("FINANCE_VIEW", [Action.FINANCE_VIEW]),
        ("POOL_VIEW", [Action.FINANCE_POOL_VIEW]),
        ("POOL_MANAGE", [Action.FINANCE_POOL_MANAGE]),
        ("WITHDRAW_REQUEST", [Action.FINANCE_POOL_WITHDRAW_REQUEST]),
        ("WITHDRAW_DECIDE", [Action.FINANCE_POOL_WITHDRAW_APPROVE]),
        ("BUDGET_EDIT", [Action.BUDGET_EDIT]),
        ("BUDGET_DELETE", [Action.BUDGET_DELETE]),
        ("ALLOCATION_EDIT", [Action.ALLOCATION_EDIT]),
        ("ALLOCATION_DISBURSE", [Action.ALLOCATION_DISBURSE]),
        ("ALLOCATION_DELETE", [Action.ALLOCATION_DELETE]),
        (
            "ALLOCATION_CHANGE",
            [
                Action.ALLOCATION_EDIT,
                Action.ALLOCATION_APPROVE,
                Action.ALLOCATION_WITHDRAW_APPROVAL,
                Action.ALLOCATION_ARCHIVE,
                Action.ALLOCATION_DISBURSE,
            ],
        ),
    ],
)
def test_the_database_knows_the_same_roles_as_the_policy(copied: str, actions: list[Action]) -> None:
    roles = {role.value for action in actions for role in RULES[action].roles}
    assert set(getattr(RULES_MIGRATION, copied)) == roles
