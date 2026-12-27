"""Offline reconciliation of locally hash-chained, separately produced records."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from kalyx.services.ledger import verify_ledger_state
from .events import ActionEvent, CLAIM, OBSERVATION, parse_time

CLAIMS_FILE = "claims.jsonl"
OBSERVATIONS_FILE = "observations.jsonl"
WINDOW_SECONDS = 300
LIMITATIONS = [
    "Synthetic application only; no production or real AI actions.",
    "Local hash-chain verification is not source authentication or external anchoring.",
    "The mock service observes only its own operations, not other systems.",
    "A missing record does not prove an action never occurred.",
    "A discrepancy is evidence to investigate, not proof of intent or compromise.",
    "An attacker who can replace both local histories can defeat this prototype.",
]


def read_verified(path: Path, expected_kind: str) -> tuple[list[dict], dict]:
    """Verify a single captured byte snapshot before using its records.

    Reuse the original KALYX verifier on the snapshot, not a second live read.
    Store its status file in a temporary directory so the inputs stay read-only.
    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return [], {"status": "NOT_PRESENT", "valid": False, "record_count": 0}
    except OSError:
        return [], {"status": "INTEGRITY_FAILED", "valid": False,
                    "reason": "UNREADABLE_LEDGER"}
    if not raw:
        return [], {"status": "EMPTY", "valid": False, "record_count": 0}
    try:
        # A partial final line or unexpected blank record is not a clean ledger.
        if not raw.endswith(b"\n") or any(not line.strip() for line in raw.splitlines()):
            raise ValueError("incomplete or blank ledger record")
        with TemporaryDirectory(prefix="kalyx-ai-verify-") as temp:
            snapshot = Path(temp) / "snapshot.jsonl"
            snapshot.write_bytes(raw)
            check = verify_ledger_state(
                ledger_path=snapshot,
                status_path=Path(temp) / "status.json",
            )
        if not check["valid"]:
            return [], {"status": "INTEGRITY_FAILED", "valid": False,
                        "reason": check["reason"], "failure_index": check["failure_index"]}
        records = [json.loads(line) for line in raw.decode("utf-8").splitlines()]
        for index, record in enumerate(records, start=1):
            event = ActionEvent.from_record(record)
            if event.kind != expected_kind or type(record["seq"]) is not int or record["seq"] != index:
                raise ValueError("record source or sequence does not match the ledger")
    except (ValueError, TypeError, KeyError, UnicodeError, OSError) as exc:
        return [], {"status": "INTEGRITY_FAILED", "valid": False, "reason": str(exc)}
    return records, {"status": "VALID", "valid": True, "record_count": len(records),
                     "last_hash": check["last_valid_hash"]}


def _evidence(record: dict) -> dict:
    event = ActionEvent.from_record(record)
    return {**asdict(event), "record_hash": record["hash"],
            "sequence": record["seq"], "recorded_at": record["ts"]}


def reconcile(claims: list[dict], observations: list[dict],
              *, window_seconds: int = WINDOW_SECONDS) -> list[dict]:
    if window_seconds < 0:
        raise ValueError("window must not be negative")
    groups: dict[tuple[str, str], dict[str, list[dict]]] = defaultdict(
        lambda: {CLAIM: [], OBSERVATION: []}
    )
    seen_ids = Counter(record["event_id"] for record in claims + observations)
    for kind, records in ((CLAIM, claims), (OBSERVATION, observations)):
        for record in records:
            groups[(record["run_id"], record["action_id"])][kind].append(record)
    results = []
    for (run_id, action_id), group in sorted(groups.items()):
        left, right = group[CLAIM], group[OBSERVATION]
        differences: dict = {}
        if any(seen_ids[r["event_id"]] > 1 for r in left + right):
            verdict, reason = "AMBIGUOUS", "DUPLICATE_EVENT_ID"
        elif len(left) > 1 or len(right) > 1:
            verdict, reason = "AMBIGUOUS", "MULTIPLE_EVENTS_FOR_ACTION"
        elif not left:
            verdict, reason = "UNCLAIMED", "OBSERVATION_WITHOUT_CLAIM"
        elif not right:
            verdict, reason = "UNOBSERVED", "CLAIM_WITHOUT_OBSERVATION"
        elif abs((parse_time(left[0]["occurred_at"]) -
                  parse_time(right[0]["occurred_at"])).total_seconds()) > window_seconds:
            verdict, reason = "AMBIGUOUS", "OUTSIDE_CORRELATION_WINDOW"
        else:
            differences = {
                field: {"claimed": left[0][field], "observed": right[0][field]}
                for field in ("resource", "action", "outcome")
                if left[0][field] != right[0][field]
            }
            if differences:
                verdict, reason = "MISMATCH", "CONTRADICTORY_LINKED_RECORDS"
            else:
                verdict, reason = "MATCHED", "CORROBORATED_WITHIN_OBSERVED_SCOPE"
        results.append({
            "run_id": run_id, "action_id": action_id, "verdict": verdict,
            "reason": reason, "differences": differences,
            "claims": [_evidence(r) for r in left],
            "observations": [_evidence(r) for r in right],
        })
    return results


def review_bundle(directory: Path) -> dict:
    claims, claim_check = read_verified(directory / CLAIMS_FILE, CLAIM)
    observations, observation_check = read_verified(directory / OBSERVATIONS_FILE, OBSERVATION)
    failed = any(c["status"] == "INTEGRITY_FAILED" for c in (claim_check, observation_check))
    results = [] if failed else reconcile(claims, observations)
    return {
        "schema_version": 1,
        "scope": "synthetic record-service read/write outcomes",
        "integrity": "INTEGRITY_FAILED" if failed else (
            "LOCAL_CHAINS_VALID" if claim_check["valid"] and observation_check["valid"]
            else "INCOMPLETE_EVIDENCE"
        ),
        "claims_ledger": claim_check,
        "observations_ledger": observation_check,
        "correlation_window_seconds": WINDOW_SECONDS,
        "summary": dict(sorted(Counter(r["verdict"] for r in results).items())),
        "results": results,
        "limitations": LIMITATIONS,
    }
