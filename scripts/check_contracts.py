"""Check the OpenAPI contracts: each validates, a pinned pack that is present matches its checksums,
and no contract changed incompatibly since a base git ref."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from openapi_spec_validator import validate
from openapi_spec_validator.exceptions import OpenAPISpecValidatorError
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError
from referencing.exceptions import Unresolvable

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_GLOBS = ("docs/*/contracts/*.openapi.json", "api/openapi/*.openapi.json")
AS_BUILT_DIR = "api/openapi"
ACCEPTED_CHANGES = f"{AS_BUILT_DIR}/accepted-changes.txt"
PINNED_PACKS = ("docs/KenyaHELP_Developer_Handoff_v1_1",)
SUMS_FILE = "SHA256SUMS.txt"
SUM_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})  \*?(.+)$")
OASDIFF_HINT = "install oasdiff 1.46.0 from https://github.com/oasdiff/oasdiff/releases and put it on PATH"


def contract_files(root: Path) -> list[Path]:
    return sorted({path for pattern in CONTRACT_GLOBS for path in root.glob(pattern)})


def load_json(raw: bytes) -> Any:
    return json.loads(raw.decode("utf-8-sig"))


def spec_problems(path: Path) -> list[str]:
    try:
        spec = load_json(path.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        return [f"{path.name}: not valid JSON ({error})"]
    try:
        validate(spec)
    except OpenAPIValidationError as error:
        return [f"{path.name}: {error.message}"]
    except (OpenAPISpecValidatorError, Unresolvable) as error:
        return [f"{path.name}: {error}"]
    return []


def checksum_problems(pack: Path) -> list[str]:
    sums = pack / SUMS_FILE
    if not sums.is_file():
        return [f"{pack.name}: {SUMS_FILE} is missing"]
    problems: list[str] = []
    listed: set[str] = set()
    pack_root = pack.resolve()
    for lineno, raw_line in enumerate(sums.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        match = SUM_LINE_RE.match(line)
        if match is None:
            problems.append(f"{pack.name}: malformed line {lineno} in {SUMS_FILE}")
            continue
        expected, raw_name = match.groups()
        name = raw_name.replace("\\", "/")
        while name.startswith("./"):
            name = name[2:]
        if name in listed:
            problems.append(f"{pack.name}/{name}: duplicate entry in {SUMS_FILE}")
            continue
        listed.add(name)
        target = (pack / name).resolve()
        if not target.is_relative_to(pack_root):
            problems.append(f"{pack.name}/{name}: points outside the pack")
        elif not target.is_file():
            problems.append(f"{pack.name}/{name}: listed in {SUMS_FILE} but missing")
        elif hashlib.sha256(target.read_bytes()).hexdigest() != expected.lower():
            problems.append(f"{pack.name}/{name}: does not match {SUMS_FILE}")
    for path in sorted(pack.rglob("*")):
        name = path.relative_to(pack).as_posix()
        if path.is_file() and name != SUMS_FILE and name not in listed:
            problems.append(f"{pack.name}/{name}: not listed in {SUMS_FILE}")
    return problems


def git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)


def ref_exists(root: Path, ref: str) -> bool:
    return git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode == 0


def changed_contracts(root: Path, ref: str, files: list[Path]) -> list[tuple[Path, bytes]]:
    changed: list[tuple[Path, bytes]] = []
    for path in files:
        before = git(root, "show", f"{ref}:{path.relative_to(root).as_posix()}")
        if before.returncode != 0:
            continue
        try:
            before_doc = load_json(before.stdout)
            current_doc = load_json(path.read_bytes())
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if before_doc != current_doc:
            changed.append((path, before.stdout))
    return changed


def breaking_problems(root: Path, ref: str, files: list[Path]) -> list[str]:
    changed = changed_contracts(root, ref, files)
    if not changed:
        return []
    oasdiff = shutil.which("oasdiff")
    if oasdiff is None:
        names = ", ".join(path.name for path, _ in changed)
        return [f"{names} changed since {ref}; {OASDIFF_HINT}"]
    accepted = root / ACCEPTED_CHANGES
    options = ["--fail-on", "ERR", *(["--err-ignore", str(accepted)] if accepted.is_file() else [])]
    problems: list[str] = []
    for path, before in changed:
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch) / path.name
            base.write_bytes(before)
            try:
                result = subprocess.run([oasdiff, "breaking", str(base), str(path), *options], check=False)
            except OSError as error:
                problems.append(f"{path.name}: failed to run oasdiff ({error})")
                continue
        if result.returncode != 0:
            problems.append(f"{path.name}: breaking changes since {ref} (oasdiff output above)")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="", help="git ref to diff the contracts against, such as origin/main")
    args = parser.parse_args(argv)

    files = contract_files(ROOT)
    problems: list[str] = []
    for path in files:
        problems += spec_problems(path)
    present_packs = [pack for pack in PINNED_PACKS if (ROOT / pack).is_dir()]
    for pack in present_packs:
        problems += checksum_problems(ROOT / pack)
    if args.base and not ref_exists(ROOT, args.base):
        problems.append(f"base ref {args.base} does not exist")
    elif args.base:
        problems += breaking_problems(ROOT, args.base, files)

    print(f"contracts validated: {', '.join(path.relative_to(ROOT).as_posix() for path in files) or 'none'}")
    print(f"pinned packs checked: {', '.join(present_packs) or 'none'}")
    print(f"breaking-change base: {args.base or 'none (no base ref)'}")
    for pack in sorted(set(PINNED_PACKS) - set(present_packs)):
        print(f"note: {pack} is not in this checkout (internal, not in the public repository)")
    if not any(path.is_relative_to(ROOT / AS_BUILT_DIR) for path in files):
        print(f"note: no as-built OpenAPI in {AS_BUILT_DIR} yet, so there is no route-to-contract drift check")
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
