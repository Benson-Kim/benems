"""The domain layer knows nothing of the web, the database or other modules, proven from its source."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from django.db.models import ForeignObjectRel

from apps.teams.models import TeamMember, TeamMemberVolunteerRole

APP = Path(__file__).resolve().parents[2] / "apps" / "missions"
DOMAIN = sorted((APP / "domain").glob("*.py"))
VIEWS = [*sorted((APP / "api").glob("*.py")), *sorted((APP / "api" / "schemas").glob("*.py"))]
ALLOWED = ("apps.platform.domain", "apps.missions.domain")
STANDARD = {
    "__future__",
    "uuid",
    "collections",
    "dataclasses",
    "datetime",
    "enum",
    "typing",
    "zoneinfo",
    "csv",
    "hashlib",
    "io",
    "json",
    "re",
}


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name} uses a relative import"
            found.add(node.module or "")
    return found


def test_there_is_a_domain_to_check() -> None:
    assert {path.name for path in DOMAIN} >= {"digest.py", "enums.py", "errors.py", "pack.py", "rules.py"}


@pytest.mark.parametrize("path", DOMAIN, ids=lambda path: path.name)
def test_the_domain_imports_only_plain_python_and_domain_code(path: Path) -> None:
    outside = {name for name in _imports(path) if name.split(".")[0] not in STANDARD and not name.startswith(ALLOWED)}
    assert outside == set()


@pytest.mark.parametrize("path", VIEWS, ids=lambda path: path.name)
def test_the_api_layer_never_queries(path: Path) -> None:
    managers = [
        node.lineno
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute) and node.attr in {"objects", "_default_manager"}
    ]
    assert managers == []
    assert not any(name.startswith(("django.db", "apps.missions.models")) for name in _imports(path))


def test_every_link_to_a_member_can_be_followed_back() -> None:
    """Unlinking an account looks through these links for records that name the member, and never sees a hidden one."""
    links = [one for one in TeamMember._meta.get_fields(include_hidden=True) if isinstance(one, ForeignObjectRel)]
    hidden = {str(one.field) for one in links if one.hidden and one.related_model is not TeamMemberVolunteerRole}
    assert hidden == set()
