"""Authentication acceptance tests using synthetic ledgers and disposable keys."""
import json
import subprocess
import sys

import pytest

from kalyx.ai_inspection.__main__ import run_demo
from kalyx.ai_inspection.auth import (
    generate_keyset, load_key, receipt_path, review_authenticated_bundle, seal_ledger,
)
from kalyx.ai_inspection.events import ActionEvent, CLAIM, OBSERVATION, append_event
from kalyx.ai_inspection.review import CLAIMS_FILE, OBSERVATIONS_FILE, review_bundle

RUN = "synthetic-run-001"


@pytest.fixture
def bundle(tmp_path):
    evidence, keys = tmp_path / "evidence", tmp_path / "keys"
    generate_keyset(keys)
    report = run_demo(evidence, key_directory=keys, run_id=RUN)
    return evidence, keys, report


def check(evidence, keys, run=RUN):
    return review_authenticated_bundle(evidence, keys, run)


def test_authenticated_demo_keeps_six_verdicts(bundle):
    evidence, keys, report = bundle
    assert report["integrity"] == "AUTHENTICATED_LOCAL_CHAINS_VALID"
    assert report["summary"] == {"AMBIGUOUS": 1, "MATCHED": 1, "MISMATCH": 2,
                                 "UNCLAIMED": 1, "UNOBSERVED": 1}
    assert report["receipt_checks"] == {"claim": "AUTHENTICATED", "observation": "AUTHENTICATED"}
    assert report == check(evidence, keys)
    assert not list(evidence.glob("*.key"))


@pytest.mark.parametrize("filename", [CLAIMS_FILE, OBSERVATIONS_FILE])
def test_missing_receipt_fails_closed(bundle, filename):
    evidence, keys, _ = bundle
    receipt_path(evidence / filename).unlink()
    report = check(evidence, keys)
    assert report["integrity"] == "AUTHENTICATION_FAILED"
    assert report["results"] == []


def test_valid_rechained_forgery_is_not_authenticated(bundle):
    evidence, keys, _ = bundle
    ledger = evidence / OBSERVATIONS_FILE
    original = json.loads(ledger.read_text().splitlines()[0])
    ledger.unlink()
    event = ActionEvent.new(kind=OBSERVATION, run_id=RUN, action_id=original["action_id"],
                            resource=original["resource"], action="write", outcome="succeeded")
    append_event(ledger, event)
    assert review_bundle(evidence)["integrity"] == "LOCAL_CHAINS_VALID"
    assert check(evidence, keys)["integrity"] == "AUTHENTICATION_FAILED"


def test_truncation_even_with_valid_chain_is_rejected(bundle):
    evidence, keys, _ = bundle
    ledger = evidence / CLAIMS_FILE
    ledger.write_bytes(b"\n".join(ledger.read_bytes().splitlines()[:-1]) + b"\n")
    assert review_bundle(evidence)["integrity"] == "LOCAL_CHAINS_VALID"
    assert check(evidence, keys)["integrity"] == "AUTHENTICATION_FAILED"


def test_wrong_key_fails(bundle):
    evidence, keys, _ = bundle
    (keys / "observation.key").write_bytes(b"x" * 32)
    assert check(evidence, keys)["integrity"] == "AUTHENTICATION_FAILED"


def test_cross_run_replay_fails(bundle):
    evidence, keys, _ = bundle
    assert check(evidence, keys, "different-run")["integrity"] == "AUTHENTICATION_FAILED"


def test_swapped_producer_receipt_fails(bundle):
    evidence, keys, _ = bundle
    receipt_path(evidence / OBSERVATIONS_FILE).write_bytes(receipt_path(evidence / CLAIMS_FILE).read_bytes())
    assert check(evidence, keys)["integrity"] == "AUTHENTICATION_FAILED"


def test_changed_receipt_claim_fails(bundle):
    evidence, keys, _ = bundle
    path = receipt_path(evidence / CLAIMS_FILE)
    receipt = json.loads(path.read_text())
    receipt["byte_count"] += 1
    path.write_text(json.dumps(receipt))
    assert check(evidence, keys)["integrity"] == "AUTHENTICATION_FAILED"


def test_even_valid_receipt_cannot_override_event_run_binding(bundle):
    evidence, keys, _ = bundle
    ledger = evidence / CLAIMS_FILE
    ledger.unlink()
    append_event(ledger, ActionEvent.new(kind=CLAIM, run_id="wrong-run", action_id="one",
                 resource="synthetic", action="read", outcome="succeeded"))
    seal_ledger(ledger, CLAIM, RUN, load_key(keys / "claim.key"))
    result = check(evidence, keys)
    assert result["integrity"] == "AUTHENTICATION_FAILED"
    assert not result["results"]


def test_keys_and_evidence_cannot_overlap(tmp_path):
    with pytest.raises(ValueError, match="separate"):
        review_authenticated_bundle(tmp_path, tmp_path / "keys", RUN)


def test_keyset_never_overwrites(bundle):
    _, keys, _ = bundle
    old = load_key(keys / "claim.key")
    with pytest.raises(FileExistsError):
        generate_keyset(keys)
    assert load_key(keys / "claim.key") == old


def test_cli_authenticated_review_rejects_missing_receipt(bundle):
    evidence, keys, _ = bundle
    receipt_path(evidence / OBSERVATIONS_FILE).unlink()
    result = subprocess.run([sys.executable, "-m", "kalyx.ai_inspection",
                             "auth-review", "--output-dir", str(evidence),
                             "--key-dir", str(keys), "--run-id", RUN, "--json"],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 2, result.stderr
    assert json.loads(result.stdout)["integrity"] == "AUTHENTICATION_FAILED"


def test_cli_requires_trusted_run_and_key_directory(tmp_path):
    result = subprocess.run([sys.executable, "-m", "kalyx.ai_inspection",
                             "auth-review", "--output-dir", str(tmp_path)],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 2
    assert "--key-dir and --run-id" in result.stderr
