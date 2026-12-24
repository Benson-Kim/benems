"""The published figures as an export. Only what is already public is in it."""

from __future__ import annotations

from collections.abc import Iterator

from apps.exports.domain.datasets import Column, Reach, Row, RowScope, Sensitivity
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import ScopeType
from apps.publications.domain.figures import SUPPRESSED
from apps.publications.services.snapshots import current_figures

_ORGANIZATION = RowScope(ScopeType.ORGANIZATION)


class PublicCounts:
    key = "public-counts"
    label = "Public figures"
    row_scope = "The newest published public figures"
    columns = (
        Column("title", "Figures", Sensitivity.NONE),
        Column("table", "Table", Sensitivity.NONE),
        Column("group", "Group", Sensitivity.NONE),
        Column("people", "People", Sensitivity.NONE),
        Column("published", "Published", Sensitivity.NONE),
    )
    withheld = ("Every group of fewer than five people", "Everyone's name and record")
    read_action = Action.EXPORT_REQUEST
    row_sensitivity = Sensitivity.NONE

    def rows(self, reach: Reach) -> Iterator[Row]:
        for snapshot in current_figures():
            day = snapshot.published_at.date() if snapshot.published_at else None
            counts = [("Everyone", "Total", snapshot.figures["total"])]
            for table in snapshot.figures["tables"]:
                counts += [(table["title"], cell["label"], cell["value"]) for cell in table["cells"]]
            for table_title, group, value in counts:
                shown = SUPPRESSED if value is None else value
                yield Row(_ORGANIZATION, (snapshot.title, table_title, group, shown, day))
