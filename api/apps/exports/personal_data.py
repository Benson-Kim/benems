from __future__ import annotations

from django.utils import timezone

from apps.exports.services.erasure import withdraw_personal_exports
from apps.platform.services.personal_data import PersonalData, registry

_CODES = "Holds codes and identifiers only"
_EVIDENCE = "Evidence of what left the system and why, which the database never lets anyone change"

registry.declare(
    PersonalData(
        "exports.Export",
        keep={
            "dataset": _CODES,
            "dataset_label": _CODES,
            "columns": _CODES,
            "status": _CODES,
            "output_key": _CODES,
            "purpose": _EVIDENCE,
            "decision_note": _EVIDENCE,
        },
        erase_with=lambda subject: withdraw_personal_exports(now=timezone.now()),
    ),
    PersonalData("exports.ExportScope", keep={"scope_type": "Says where the rows are from, not whom they are about"}),
    PersonalData("exports.ExportRows", keep={"rows": "Deleted when the export is withdrawn"}),
)
