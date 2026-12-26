"""The domain layer knows nothing of the web, the database or the settings, proven from its source."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "apps" / "scholarships"
DOMAIN = sorted((APP / "domain").glob("*.py"))
VIEWS = sorted((APP / "api").glob("views_*.py"))
ALLOWED = ("apps.platform.domain", "apps.scholarships.domain")
STANDARD = {"__future__", "uuid", "collections", "dataclasses", "datetime", "enum", "types", "typing", "zoneinfo"}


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
    outside = {name for name in _imports(path) if name.split(".")[0] not in STANDARD and not name.startswith(ALLOWED)}
    assert outside == set()


def test_there_is_a_domain_to_check() -> None:
    assert {path.name for path in DOMAIN} >= {"enums.py", "errors.py", "ports.py", "rules.py"}


@pytest.mark.parametrize("path", VIEWS, ids=lambda path: path.name)
def test_views_never_query(path: Path) -> None:
    managers = [
        node.lineno
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute) and node.attr in {"objects", "_default_manager"}
    ]
    assert managers == []
    assert not any(
        name.startswith("django.db") or name.startswith("apps.scholarships.models") for name in _imports(path)
    )
