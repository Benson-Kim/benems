"""The signed audit batch format and its offline verification.

A batch is one text object. Line 1 is the envelope: the manifest and its signature, both Base64.
Every further line is one audit event as canonical JSON. The manifest covers the exact event bytes and
names the manifest before it, so batches form a chain of their own on top of the event chain.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import uuid
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from apps.platform.services.audit import GENESIS_HASH, canonical_event_hash

FORMAT = "benems.audit-batch.v1"
KEY_PREFIX = "audit/v1/"
NO_PREVIOUS_MANIFEST = "0" * 64
_EVENT_FIELDS = (
    "id",
    "created_at",
    "actor_id",
    "actor_role",
    "action",
    "resource_type",
    "resource_id",
    "outcome",
    "policy_id",
    "request_id",
    "ip_hash",
    "metadata",
    "sequence",
    "prev_hash",
    "event_hash",
)

Verify = Callable[[bytes, bytes], bool]


class BatchFormatError(ValueError):
    pass


def canonical_json(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def object_key(lineage: int, batch_number: int) -> str:
    return f"{KEY_PREFIX}{lineage:06d}/{batch_number:012d}.jsonl"


def recomputed_hash(event: Mapping[str, Any]) -> str:
    return canonical_event_hash(
        sequence=event["sequence"],
        prev_hash=event["prev_hash"],
        event_id=uuid.UUID(event["id"]),
        created_at=datetime.fromisoformat(event["created_at"]),
        actor_id=uuid.UUID(event["actor_id"]) if event["actor_id"] else None,
        actor_role=event["actor_role"],
        action=event["action"],
        resource_type=event["resource_type"],
        resource_id=event["resource_id"],
        outcome=event["outcome"],
        policy_id=event["policy_id"],
        request_id=event["request_id"],
        ip_hash=event["ip_hash"],
        metadata=event["metadata"],
    )


def broken_link(events: Sequence[Mapping[str, Any]], prev_hash: str, first_sequence: int) -> str | None:
    """The first event that is altered, missing or out of place after ``prev_hash``, or None."""
    for sequence, event in enumerate(events, first_sequence):
        if event["sequence"] != sequence:
            return f"expected event {sequence}, found {event['sequence']}"
        if event["prev_hash"] != prev_hash:
            return f"event {sequence} does not follow the event before it"
        if recomputed_hash(event) != event["event_hash"]:
            return f"event {sequence} was altered"
        prev_hash = event["event_hash"]
    return None


@dataclass(frozen=True, slots=True)
class Manifest:
    lineage: int
    batch_number: int
    first_sequence: int
    last_sequence: int
    first_prev_hash: str
    last_event_hash: str
    events_sha256: str
    previous_manifest_sha256: str
    key_id: str
    sealed_at: str

    def to_bytes(self) -> bytes:
        return canonical_json({"format": FORMAT, **{name: getattr(self, name) for name in self.__slots__}})

    @classmethod
    def from_bytes(cls, raw: bytes) -> Manifest:
        value = json.loads(raw)
        if not isinstance(value, dict) or value.pop("format", None) != FORMAT:
            raise BatchFormatError("unknown batch format")
        if set(value) != set(cls.__slots__):
            raise BatchFormatError("unexpected manifest fields")
        for name, expected in cls.__annotations__.items():
            if type(value[name]).__name__ != expected:
                raise BatchFormatError(f"manifest field {name} has the wrong type")
        return cls(**value)


def events_bytes(events: Iterable[Mapping[str, Any]]) -> bytes:
    return b"".join(canonical_json(event) + b"\n" for event in events)


def envelope(manifest: bytes, signature: bytes) -> str:
    parts = {"manifest": base64.b64encode(manifest).decode(), "signature": base64.b64encode(signature).decode()}
    return canonical_json(parts).decode("ascii")


@dataclass(frozen=True, slots=True)
class ParsedBatch:
    key: str
    manifest: Manifest
    manifest_sha256: str
    events: list[dict[str, Any]]


def parse_batch(key: str, body: bytes, verify: Verify) -> ParsedBatch:
    """Check one object on its own: signature, name, event bytes and the event chain inside it."""
    try:
        head, _, rest = body.partition(b"\n")
        parts = json.loads(head)
        manifest_bytes = base64.b64decode(parts["manifest"], validate=True)
        signature = base64.b64decode(parts["signature"], validate=True)
    except (ValueError, KeyError, TypeError, binascii.Error):
        raise BatchFormatError("unreadable envelope") from None
    if not verify(signature, manifest_bytes):
        raise BatchFormatError("signature does not match")
    manifest = Manifest.from_bytes(manifest_bytes)
    if key != object_key(manifest.lineage, manifest.batch_number):
        raise BatchFormatError(f"holds batch {manifest.lineage}/{manifest.batch_number}, not the one it is named for")
    if hashlib.sha256(rest).hexdigest() != manifest.events_sha256:
        raise BatchFormatError("events do not match the signed manifest")
    events = [json.loads(line) for line in rest.splitlines()]
    if not events or any(set(event) != set(_EVENT_FIELDS) for event in events):
        raise BatchFormatError("events are missing or have unexpected fields")
    problem = broken_link(events, manifest.first_prev_hash, manifest.first_sequence)
    if problem:
        raise BatchFormatError(problem)
    if events[-1]["sequence"] != manifest.last_sequence or events[-1]["event_hash"] != manifest.last_event_hash:
        raise BatchFormatError("last event does not match the manifest")
    return ParsedBatch(key, manifest, hashlib.sha256(manifest_bytes).hexdigest(), events)


@dataclass(slots=True)
class VerificationReport:
    batches: int = 0
    events: int = 0
    last_sequence: int = 0
    head_hash: str = GENESIS_HASH
    # Sequences after which a later lineage starts again: one entry per restore.
    restarts: list[int] = field(default_factory=list)
    # Restarts with no older batch after the same event. Either nothing was shipped between the backup and
    # the restore, or those batches are missing from this set.
    restarts_to_explain: list[int] = field(default_factory=list)
    # Hash of the newest event in each lineage, to compare with earlier reports.
    lineage_heads: dict[int, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    @property
    def intact(self) -> bool:
        return self.batches > 0 and not self.problems


def _note_restarts(report: VerificationReport, siblings: Sequence[ParsedBatch], parent: ParsedBatch | None) -> None:
    lineages = {item.manifest.lineage for item in siblings}
    if len(lineages) != len(siblings):
        report.problems.append(f"{siblings[1].key}: a second batch claims the same place")
    parent_lineage = parent.manifest.lineage if parent else 1
    after = siblings[0].manifest.first_sequence - 1
    report.restarts.extend(after for lineage in lineages if lineage != parent_lineage)
    if parent_lineage not in lineages:
        report.restarts_to_explain.append(after)


def _link_problem(batch: Manifest, parent: Manifest | None) -> str | None:
    if parent is None:
        if batch.previous_manifest_sha256 != NO_PREVIOUS_MANIFEST:
            return "the batch before it is missing"
        if (batch.batch_number, batch.first_sequence, batch.first_prev_hash) != (1, 1, GENESIS_HASH):
            return "does not start at the first event"
        return None
    if batch.lineage < parent.lineage or batch.batch_number != parent.batch_number + 1:
        return "is out of order"
    if batch.first_sequence != parent.last_sequence + 1 or batch.first_prev_hash != parent.last_event_hash:
        return "does not continue from the last event of the batch before it"
    return None


def verify_batches(
    objects: Iterable[tuple[str, bytes]], verify: Verify, *, expected_heads: Collection[str] = ()
) -> VerificationReport:
    """Verify a full set of batches without a network or a database.

    A set cut off at its end is still a valid chain, and so is an older lineage cut off before a restore.
    Only ``expected_heads`` can reveal that: the newest event must be the last one here, and any other,
    such as the last event in an earlier report, must be somewhere in the set.
    """
    report = VerificationReport()
    parsed: dict[str, ParsedBatch] = {}
    for key, body in objects:
        try:
            batch = parse_batch(key, body, verify)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            report.problems.append(f"{key}: {exc}")
            continue
        if batch.manifest_sha256 in parsed:
            report.problems.append(f"{key}: the same batch is here twice")
            continue
        parsed[batch.manifest_sha256] = batch

    not_seen = set(expected_heads)
    children: defaultdict[str, list[ParsedBatch]] = defaultdict(list)
    ordered = sorted(parsed.values(), key=lambda item: (item.manifest.lineage, item.manifest.batch_number))
    for batch in ordered:
        manifest = batch.manifest
        parent = parsed.get(manifest.previous_manifest_sha256)
        problem = _link_problem(manifest, parent.manifest if parent else None)
        if problem:
            report.problems.append(f"{batch.key}: {problem}")
        children[manifest.previous_manifest_sha256].append(batch)
        report.batches += 1
        report.events += len(batch.events)
        not_seen.difference_update(event["event_hash"] for event in batch.events)
        report.lineage_heads[manifest.lineage] = manifest.last_event_hash
    for previous, siblings in children.items():
        _note_restarts(report, siblings, parsed.get(previous))
    if ordered:
        head = ordered[-1].manifest
        report.last_sequence, report.head_hash = head.last_sequence, head.last_event_hash
    else:
        report.problems.append("no readable batches")
    if expected_heads and report.head_hash not in expected_heads:
        report.problems.append("the newest batch does not end at the expected event; newer batches may be missing")
    if not_seen:
        report.problems.append("an expected event is in none of these batches; some are missing")
    return report
