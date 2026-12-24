from __future__ import annotations

from apps.identity.api.routing import Route
from apps.imports.api import views

_ONE = "imports/<uuid:import_id>"
_ONE_DOC = "/api/v1/imports/{import_id}"

ROUTES: tuple[Route, ...] = (
    Route("imports", "/api/v1/imports", "imports", {"GET": views.list_imports, "POST": views.create_import}),
    Route(_ONE, _ONE_DOC, "import", {"GET": views.get_import}),
    Route(
        f"{_ONE}/rows",
        f"{_ONE_DOC}/rows",
        "import-rows",
        {"GET": views.list_import_rows, "POST": views.add_import_rows},
    ),
    Route(f"{_ONE}/preview", f"{_ONE_DOC}/preview", "import-preview", {"POST": views.preview_import}),
    Route(f"{_ONE}/commit", f"{_ONE_DOC}/commit", "import-commit", {"POST": views.commit_import}),
    Route(f"{_ONE}/discard", f"{_ONE_DOC}/discard", "import-discard", {"POST": views.discard_import}),
)
