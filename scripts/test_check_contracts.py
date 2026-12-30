import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

import check_contracts
from check_contracts import breaking_problems, changed_contracts, checksum_problems, spec_problems


def minimal_spec(**paths: Any) -> dict[str, Any]:
    return {"openapi": "3.1.0", "info": {"title": "BeneMS", "version": "1"}, "paths": paths}


def write_json(path: Path, value: Any, indent: int | None = None) -> Path:
    path.write_text(json.dumps(value, indent=indent), encoding="utf-8")
    return path


def make_pack(root: Path, files: dict[str, bytes]) -> Path:
    pack = root / "pack"
    pack.mkdir()
    for name, content in files.items():
        (pack / name).parent.mkdir(parents=True, exist_ok=True)
        (pack / name).write_bytes(content)
    sums = "".join(f"{hashlib.sha256(content).hexdigest()}  {name}\n" for name, content in files.items())
    (pack / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")
    return pack


def test_a_minimal_spec_validates(tmp_path: Path) -> None:
    assert spec_problems(write_json(tmp_path / "a.openapi.json", minimal_spec())) == []


def test_a_spec_without_info_is_refused(tmp_path: Path) -> None:
    spec = minimal_spec()
    del spec["info"]
    problems = spec_problems(write_json(tmp_path / "a.openapi.json", spec))
    assert problems == ["a.openapi.json: 'info' is a required property"]


def test_an_unresolved_reference_is_refused(tmp_path: Path) -> None:
    response = {"description": "ok", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Nope"}}}}
    spec = minimal_spec(**{"/a": {"get": {"operationId": "a", "responses": {"200": response}}}})
    [problem] = spec_problems(write_json(tmp_path / "a.openapi.json", spec))
    assert "Nope" in problem


def test_invalid_json_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "a.openapi.json"
    path.write_text("{", encoding="utf-8")
    [problem] = spec_problems(path)
    assert problem.startswith("a.openapi.json: not valid JSON")


def test_an_intact_pack_passes(tmp_path: Path) -> None:
    assert checksum_problems(make_pack(tmp_path, {"README.md": b"pack\r\n", "adrs/ADR-001.md": b"adr"})) == []


def test_a_changed_missing_or_unlisted_file_is_reported(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, {"README.md": b"pack", "adrs/ADR-001.md": b"adr"})
    (pack / "README.md").write_bytes(b"pack, edited")
    (pack / "adrs" / "ADR-001.md").unlink()
    (pack / "extra.md").write_bytes(b"extra")
    assert checksum_problems(pack) == [
        "pack/README.md: does not match SHA256SUMS.txt",
        "pack/adrs/ADR-001.md: listed in SHA256SUMS.txt but missing",
        "pack/extra.md: not listed in SHA256SUMS.txt",
    ]


def test_a_listed_path_outside_the_pack_is_refused(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, {})
    (tmp_path / "outside.md").write_bytes(b"x")
    (pack / "SHA256SUMS.txt").write_text(f"{hashlib.sha256(b'x').hexdigest()}  ../outside.md\n", encoding="utf-8")
    assert checksum_problems(pack) == ["pack/../outside.md: points outside the pack"]


def test_a_missing_checksum_file_is_reported(tmp_path: Path) -> None:
    pack = tmp_path / "pack"
    pack.mkdir()
    assert checksum_problems(pack) == ["pack: SHA256SUMS.txt is missing"]


def test_a_checkout_without_the_internal_pack_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(check_contracts, "ROOT", tmp_path)
    assert check_contracts.main([]) == 0
    assert "is not in this checkout" in capsys.readouterr().out


def test_a_present_pack_that_fails_its_checksums_fails_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack = tmp_path / check_contracts.PINNED_PACKS[0]
    pack.mkdir(parents=True)
    (pack / "README.md").write_bytes(b"pack")
    monkeypatch.setattr(check_contracts, "ROOT", tmp_path)
    assert check_contracts.main([]) == 1


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def snapshot(repo: Path) -> str:
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    return subprocess.run(
        ["git", "-C", str(repo), "write-tree"], check=True, capture_output=True, text=True
    ).stdout.strip()


def test_only_contracts_whose_content_changed_are_diffed(repo: Path) -> None:
    same = write_json(repo / "same.openapi.json", minimal_spec())
    edited = write_json(repo / "edited.openapi.json", minimal_spec())
    base = snapshot(repo)
    write_json(same, minimal_spec(), indent=2)
    write_json(edited, minimal_spec(**{"/a": {}}))
    new = write_json(repo / "new.openapi.json", minimal_spec())
    assert [path.name for path, _ in changed_contracts(repo, base, [edited, new, same])] == ["edited.openapi.json"]


def test_malformed_and_duplicate_checksum_lines_are_reported(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, {"README.md": b"pack"})
    digest = hashlib.sha256(b"pack").hexdigest()
    (pack / "SHA256SUMS.txt").write_text(
        f"{digest}  ./README.md\n{digest}  README.md\nnot-a-valid-line\n",
        encoding="utf-8",
    )
    assert checksum_problems(pack) == [
        "pack/README.md: duplicate entry in SHA256SUMS.txt",
        "pack: malformed line 3 in SHA256SUMS.txt",
    ]


def test_changed_contracts_ignores_invalid_json_without_crashing(repo: Path) -> None:
    broken = write_json(repo / "broken.openapi.json", minimal_spec())
    base = snapshot(repo)
    broken.write_text("{", encoding="utf-8")
    assert changed_contracts(repo, base, [broken]) == []


def test_breaking_problems_reports_when_oasdiff_is_missing(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    edited = write_json(repo / "edited.openapi.json", minimal_spec())
    base = snapshot(repo)
    write_json(edited, minimal_spec(**{"/a": {}}))
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    [problem] = breaking_problems(repo, base, [edited])
    assert "edited.openapi.json changed since" in problem


@pytest.mark.parametrize("listed", [True, False])
def test_accepted_changes_are_passed_on_only_when_there_is_a_list(
    repo: Path, monkeypatch: pytest.MonkeyPatch, listed: bool
) -> None:
    edited = write_json(repo / "edited.openapi.json", minimal_spec())
    base = snapshot(repo)
    write_json(edited, minimal_spec(**{"/a": {}}))
    accepted = repo / check_contracts.ACCEPTED_CHANGES
    if listed:
        accepted.parent.mkdir(parents=True)
        accepted.write_text("", encoding="utf-8")
    run = subprocess.run
    calls: list[list[str]] = []

    def record(command: list[str], **options: Any) -> subprocess.CompletedProcess[Any]:
        if command[0] != "oasdiff":
            return run(command, **options)
        calls.append(command)
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(shutil, "which", lambda name: name)
    monkeypatch.setattr(subprocess, "run", record)
    [problem] = breaking_problems(repo, base, [edited])
    assert "breaking changes since" in problem
    [command] = calls
    assert command[4:] == ["--fail-on", "ERR", *(["--err-ignore", str(accepted)] if listed else [])]


def test_only_known_additions_are_accepted_as_breaking_changes() -> None:
    lines = (check_contracts.ROOT / check_contracts.ACCEPTED_CHANGES).read_text(encoding="utf-8").splitlines()
    entries = [line for line in lines if any(word.startswith("/") for word in line.split())]
    assert len(entries) == len(set(entries)) == 271
    for currency in ("EUR", "GBP"):
        assert sum(f" added the new `{currency}` enum value to the " in entry for entry in entries) == 35
    for kind in ("GRADUATE", "COMMITTEE", "DONOR_PARTNER"):
        assert sum(f" added the new `{kind}` enum value to the " in entry for entry in entries) == 13
    assert sum(" added the new `survey_evidence` enum value to the " in entry for entry in entries) == 4
    for kind in ("FX_TRANSFER_IN", "FX_TRANSFER_OUT"):
        assert sum(f" added the new `{kind}` enum value to the " in entry for entry in entries) == 2
    links = [entry for entry in entries if entry.split()[1].startswith("/api/v1/collaboration-links")]
    for shared in ("`finance_budget` enum value", "`finance_donor_grant` enum value", "record_title` to the response"):
        assert sum(shared in entry for entry in links) == 6
    for field, answers in (("governance_line_id", 5), ("encumbered_minor", 6), ("restriction", 6)):
        assert sum(f"{field}` to the response" in entry for entry in entries) == answers
    checked = [entry for entry in entries if entry.split()[1] == "/api/v1/survey-builder/validate"]
    assert len(checked) == 2
    for problem in ("unknown_figure", "figure_not_allowed"):
        assert (
            sum(f" added the new `{problem}` enum value to the `problems/items/code` " in entry for entry in checked)
            == 1
        )
    case = [entry for entry in entries if entry.split()[1] == "/api/v1/scholarship-applications/{application_id}"]
    assert len(case) == 2
    assert all("open_question`" in entry or "may_follow_a_score`" in entry for entry in case)
    waiting = [entry for entry in entries if entry.split()[1].startswith("/api/v1/erasures")]
    assert len(waiting) == 8
    assert all("`blocked_by_legal_hold`" in entry or "status_reason`" in entry for entry in waiting)
    for role in (
        "Committee member",
        "Committee observer",
        "External guest",
        "Finance approver",
        "Finance officer",
        "Guardian proxy",
    ):
        assert sum(f" added the new `{role}` enum value to the " in entry for entry in entries) == 7
    # The lists of committee members name every role too.
    assert sum(" added the new `Donor partner` enum value to the " in entry for entry in entries) == 11
    assert sum(" added the new `donor_report` enum value to the " in entry for entry in entries) == 4
    for field, answers in (
        ("birth_details", 9),
        ("is_resource_pinned", 4),
        ("grant_valid_days", 3),
        ("is_open_to_donors", 5),
    ):
        added = [
            entry for entry in entries if " added the required property `" in entry and f"{field}` to the " in entry
        ]
        assert len(added) == answers
    introductions = [entry for entry in entries if "`definition/introduction` response" in entry]
    assert len(introductions) == 10
    assert {entry.split(" added ")[0] for entry in entries if "`definition/steps` to the response" in entry} == {
        "GET /api/v1/portal/surveys/{assignment_id}",
        "PUT /api/v1/portal/surveys/{assignment_id}/draft",
        "POST /api/v1/portal/surveys/{assignment_id}/submit",
        "GET /api/v1/survey-builder/instruments/{instrument_id}/versions/{version_id}",
        "GET /api/v1/survey-submissions/{submission_id}",
    }
