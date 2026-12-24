from __future__ import annotations

from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route
from apps.schools.api import views

ROUTES: tuple[Route, ...] = (
    route("schools", "schools", GET=views.list_schools, POST=views.create_school),
    route("schools/{school_id}", "school", GET=views.get_school, PATCH=views.update_school),
    route("schools/{school_id}/archive", "school-archive", POST=views.archive_school),
    route("schools/{school_id}/restore", "school-restore", POST=views.restore_school),
)
