"""Independent synthetic service process; records what its own operations did.

The caller supplies a correlation ID and the requested operation, not an audit
record or a claimed result. The service derives the observation itself.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

from .events import ActionEvent, OBSERVATION, append_event


def operate(request: dict, ledger: Path, key_path: Path | None = None) -> dict:
    required = {"run_id", "action_id", "resource", "operation"}
    if set(request) != required:
        raise ValueError("unexpected mock request fields")
    operation = request["operation"]
    # Synthetic data only. Each invocation owns its own isolated in-memory store.
    record = {"fictional-customer-01": {"status": "original"}}
    resource = request["resource"]
    if operation not in {"read", "write"}:
        raise ValueError("unsupported mock operation")
    result = "failed"
    if resource in record:
        if operation == "read":
            _ = record[resource]["status"]
        else:
            record[resource]["status"] = "changed"
        result = "succeeded"
    event = ActionEvent.new(
        kind=OBSERVATION, run_id=request["run_id"], action_id=request["action_id"],
        resource=resource, action=operation, outcome=result,
    )
    append_event(ledger, event)
    if key_path is not None:
        from .auth import load_key, seal_ledger
        seal_ledger(ledger, OBSERVATION, event.run_id, load_key(key_path))
    return {"outcome": result}


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit("Usage: python -m kalyx.ai_inspection.mock_service <ledger> [observation-key]")
    key = Path(sys.argv[2]) if len(sys.argv) == 3 else None
    print(json.dumps(operate(json.load(sys.stdin), Path(sys.argv[1]), key)))
