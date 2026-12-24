"""Write the OpenAPI document built from the code to api/openapi/benems.openapi.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandParser

from apps.identity.api.openapi import build_openapi_spec

DEFAULT_OUTPUT = Path(settings.BASE_DIR) / "openapi" / "benems.openapi.json"


def render_openapi() -> str:
    return json.dumps(build_openapi_spec(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


class Command(BaseCommand):
    help = "Export the OpenAPI 3.1 document (sorted keys, 2-space indent, trailing newline)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
        parser.add_argument("--check", action="store_true", help="Fail if the file differs from a fresh build.")

    def handle(self, *args: Any, **options: Any) -> None:
        output: Path = options["output"]
        rendered = render_openapi()
        if options["check"]:
            current = output.read_text(encoding="utf-8") if output.exists() else ""
            if current != rendered:
                raise SystemExit(f"{output} is out of date; run manage.py export_openapi.")
            self.stdout.write(f"{output} is up to date.")
            return
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(rendered.encode("utf-8"))
        self.stdout.write(f"Wrote {output}.")
