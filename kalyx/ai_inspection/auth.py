"""Experimental HMAC-authenticated ledger receipts; no external trust anchor."""

from __future__ import annotations

from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .events import CLAIM, OBSERVATION, IDENTIFIER
from .review import CLAIMS_FILE, OBSERVATIONS_FILE, review_bundle

KEY_BYTES = 32
DOMAIN = b"KALYX-AI-RECEIPT-V1\x00"
FILES = {CLAIM: CLAIMS_FILE, OBSERVATION: OBSERVATIONS_FILE}


def _key_path(directory: Path, kind: str) -> Path:
    if kind not in FILES:
        raise ValueError("unknown producer kind")
    return directory / f"{kind}.key"


def load_key(path: Path) -> bytes:
    key = path.read_bytes()
    if len(key) != KEY_BYTES:
        raise ValueError("receipt key must be 32 bytes")
    return key


def ensure_separate(directory: Path, key_directory: Path) -> None:
    evidence, keys = directory.resolve(), key_directory.resolve()
    if evidence == keys or evidence in keys.parents or keys in evidence.parents:
        raise ValueError("keys and evidence must be in separate directories")


def generate_keyset(directory: Path) -> None:
    """Create a fresh, separate key directory; never overwrite existing keys."""
    directory.mkdir(parents=True, mode=0o700, exist_ok=False)
    for kind in FILES:
        path = _key_path(directory, kind)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(os.urandom(KEY_BYTES))


def receipt_path(ledger: Path) -> Path:
    return ledger.with_suffix(".receipt.json")


def _payload(raw: bytes, kind: str, run_id: str) -> dict:
    if kind not in FILES or not isinstance(run_id, str) or not IDENTIFIER.fullmatch(run_id):
        raise ValueError("invalid producer kind or run identity")
    return {"version": 1, "algorithm": "HMAC-SHA256", "kind": kind,
            "run_id": run_id, "byte_count": len(raw),
            "ledger_sha256": sha256(raw).hexdigest()}


def _mac(payload: dict, key: bytes) -> str:
    if len(key) != KEY_BYTES:
        raise ValueError("receipt key must be 32 bytes")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(key, DOMAIN + encoded, sha256).hexdigest()


def seal_ledger(ledger: Path, kind: str, run_id: str, key: bytes) -> None:
    """Producer authenticates its current exact ledger bytes, not its truthfulness."""
    payload = _payload(ledger.read_bytes(), kind, run_id)
    receipt = {**payload, "mac": _mac(payload, key)}
    destination = receipt_path(ledger)
    # Atomic replacement: a stale receipt is safer than accepting a partial one.
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                                prefix=".receipt-", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(receipt, stream, sort_keys=True)
            stream.write("\n")
        os.replace(temporary, destination)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def verify_receipt(raw: bytes, receipt: dict, kind: str, run_id: str, key: bytes) -> bool:
    expected = _payload(raw, kind, run_id)
    if not isinstance(receipt, dict) or set(receipt) != set(expected) | {"mac"}:
        return False
    # JSON booleans are not integers; bind every field's type as well as value.
    if any(type(receipt[name]) is not type(value) or receipt[name] != value
           for name, value in expected.items()):
        return False
    mac = receipt["mac"]
    return isinstance(mac, str) and mac.isascii() and hmac.compare_digest(mac, _mac(expected, key))


def review_authenticated_bundle(directory: Path, key_directory: Path,
                                expected_run_id: str) -> dict:
    """Strict mode: both trusted keys and receipts required; no silent downgrade."""
    ensure_separate(directory, key_directory)
    snapshots = {}
    checks = {}
    for kind, filename in FILES.items():
        ledger = directory / filename
        try:
            raw = ledger.read_bytes()
            key = load_key(_key_path(key_directory, kind))
            receipt = json.loads(receipt_path(ledger).read_text(encoding="utf-8"))
            valid = bool(raw) and verify_receipt(raw, receipt, kind, expected_run_id, key)
            checks[kind] = "AUTHENTICATED" if valid else "RECEIPT_MISMATCH"
            if valid:
                snapshots[filename] = raw
        except (OSError, ValueError, TypeError, UnicodeError):
            checks[kind] = "MISSING_OR_INVALID_RECEIPT_OR_KEY"
    limitations = [
        "Symmetric HMAC keys: any holder of a producer key can forge that producer's receipt.",
        "Keys and producers share a local OS account in this synthetic demo; isolation is not enforced.",
        "Trusted keys and expected run identity must be provided outside the evidence bundle.",
        "An authentic receipt is not proof of complete observation or truthful producer behavior.",
        "No independent checkpoint, replay-resistant external store, public signature or real AI.",
    ]
    if any(value != "AUTHENTICATED" for value in checks.values()):
        return {"schema_version": 2, "scope": "synthetic authenticated local receipts",
                "integrity": "AUTHENTICATION_FAILED", "receipt_checks": checks,
                "results": [], "summary": {}, "limitations": limitations}
    # Reconcile the exact snapshots authenticated above using the baseline verifier.
    with TemporaryDirectory(prefix="kalyx-ai-auth-") as temporary:
        snapshot_dir = Path(temporary)
        for filename, raw in snapshots.items():
            (snapshot_dir / filename).write_bytes(raw)
        report = review_bundle(snapshot_dir)
    if report["integrity"] == "LOCAL_CHAINS_VALID":
        # The signed run identifier must also agree with all underlying events.
        if any(event["run_id"] != expected_run_id
               for result in report["results"]
               for event in result["claims"] + result["observations"]):
            report.update(integrity="AUTHENTICATION_FAILED", results=[], summary={})
            checks["run_binding"] = "EVENT_RUN_MISMATCH"
        else:
            report["integrity"] = "AUTHENTICATED_LOCAL_CHAINS_VALID"
    report["schema_version"] = 2
    report["receipt_checks"] = checks
    report["limitations"] = limitations + report["limitations"]
    return report
