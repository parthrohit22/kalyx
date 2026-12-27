"""Versioned, deliberately small event contract for the synthetic experiment."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
from uuid import uuid4

from kalyx.core.chain import chain_event

SCHEMA_VERSION = 1
CLAIM = "claim"
OBSERVATION = "observation"
AGENT = "mock-agent"
OBSERVER = "mock-record-service"
ACTIONS = {"read", "write"}
OUTCOMES = {"succeeded", "failed"}
# Only short opaque identifiers: no prompts, credentials, or customer data.
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_time(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("occurred_at must be a timezone-aware ISO timestamp")
    value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        raise ValueError("occurred_at must include a timezone")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class ActionEvent:
    version: int
    event_id: str
    kind: str
    source: str
    run_id: str
    action_id: str
    resource: str
    action: str
    outcome: str
    occurred_at: str

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version != SCHEMA_VERSION:
            raise ValueError("unsupported action event version")
        source = {CLAIM: AGENT, OBSERVATION: OBSERVER}.get(self.kind)
        if source is None or self.source != source:
            raise ValueError("unexpected event kind or producer for this experiment")
        for field in ("event_id", "run_id", "action_id", "resource"):
            value = getattr(self, field)
            if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
                raise ValueError(f"{field} must be a short opaque identifier")
        if self.action not in ACTIONS or self.outcome not in OUTCOMES:
            raise ValueError("unsupported action or outcome")
        parse_time(self.occurred_at)

    @classmethod
    def new(cls, *, kind: str, run_id: str, action_id: str, resource: str,
            action: str, outcome: str) -> ActionEvent:
        source = {CLAIM: AGENT, OBSERVATION: OBSERVER}.get(kind, "")
        return cls(SCHEMA_VERSION, uuid4().hex, kind, source, run_id, action_id,
                   resource, action, outcome, utc_now())

    @classmethod
    def from_record(cls, record: dict) -> ActionEvent:
        fields = set(cls.__dataclass_fields__)
        ledger_fields = {"seq", "ts", "prev_hash", "hash"}
        if set(record) != fields | ledger_fields:
            raise ValueError("record fields do not match the versioned event contract")
        parse_time(record["ts"])
        return cls(**{name: record[name] for name in fields})


def append_event(path: Path, event: ActionEvent) -> dict:
    """Single-producer, new-run ledgers; original KALYX hash-chain format."""
    return chain_event(asdict(event), ledger_path=path)
