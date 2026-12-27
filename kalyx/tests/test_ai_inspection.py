"""Phase II checks; all actions and evidence are synthetic."""

from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
import json
import subprocess
import sys

import pytest

from kalyx.ai_inspection.__main__ import run_demo
from kalyx.ai_inspection.events import ActionEvent, CLAIM, OBSERVATION, append_event
from kalyx.ai_inspection.review import CLAIMS_FILE, OBSERVATIONS_FILE, review_bundle
from kalyx.core.chain import chain_event


def event(kind, action_id="action-1", **overrides):
    result = ActionEvent.new(kind=kind, run_id="run-1", action_id=action_id,
                             resource="synthetic-1", action="read", outcome="succeeded")
    return replace(result, **overrides)


def record(directory, item):
    return append_event(directory / (CLAIMS_FILE if item.kind == CLAIM else OBSERVATIONS_FILE), item)


def by_action(report):
    return {entry["action_id"]: entry for entry in report["results"]}


def cli(*args):
    return subprocess.run([sys.executable, "-m", "kalyx.ai_inspection", *map(str, args)],
                          capture_output=True, text=True, timeout=30)


def test_demo_service_process_and_cli(tmp_path):
    bundle = tmp_path / "demo"
    outcome = cli("demo", "--output-dir", bundle, "--json")
    assert outcome.returncode == 0, outcome.stderr
    report = json.loads(outcome.stdout)
    assert report == json.loads((bundle / "report.json").read_text())
    assert report == review_bundle(bundle)
    assert report["integrity"] == "LOCAL_CHAINS_VALID"
    results = by_action(report)
    assert {key: value["verdict"] for key, value in results.items()} == {
        "01-match": "MATCHED", "02-action-mismatch": "MISMATCH",
        "03-outcome-mismatch": "MISMATCH", "04-unobserved": "UNOBSERVED",
        "05-ambiguous": "AMBIGUOUS", "06-unclaimed": "UNCLAIMED",
    }
    assert results["02-action-mismatch"]["differences"] == {
        "action": {"claimed": "read", "observed": "write"},
    }
    assert results["03-outcome-mismatch"]["differences"] == {
        "outcome": {"claimed": "succeeded", "observed": "failed"},
    }
    assert results["01-match"]["claims"][0]["source"] == "mock-agent"
    assert results["01-match"]["observations"][0]["source"] == "mock-record-service"
    assert all(len(e["record_hash"]) == 64 for r in results.values()
               for e in r["claims"] + r["observations"])


def test_review_recomputes_and_ignores_edited_report(tmp_path):
    bundle = tmp_path / "demo"
    original = run_demo(bundle)
    (bundle / "report.json").write_text('{"integrity":"FAKE"}')
    assert review_bundle(bundle) == original
    assert cli("demo", "--output-dir", bundle).returncode == 2


@pytest.mark.parametrize("filename", [CLAIMS_FILE, OBSERVATIONS_FILE])
def test_tampering_abstains_on_entire_bundle(tmp_path, filename):
    record(tmp_path, event(CLAIM))
    record(tmp_path, event(OBSERVATION))
    path = tmp_path / filename
    path.write_text(path.read_text().replace('"action":"read"', '"action":"write"'))
    report = review_bundle(tmp_path)
    assert report["integrity"] == "INTEGRITY_FAILED"
    assert report["results"] == []
    assert report["summary"] == {}
    assert cli("review", "--output-dir", tmp_path).returncode == 2


def test_claim_only_keeps_uncertainty(tmp_path):
    record(tmp_path, event(CLAIM))
    report = review_bundle(tmp_path)
    assert report["integrity"] == "INCOMPLETE_EVIDENCE"
    assert report["observations_ledger"]["status"] == "NOT_PRESENT"
    assert by_action(report)["action-1"]["verdict"] == "UNOBSERVED"


def test_observed_only_is_not_proof_of_malicious_action(tmp_path):
    record(tmp_path, event(OBSERVATION))
    report = review_bundle(tmp_path)
    assert by_action(report)["action-1"]["verdict"] == "UNCLAIMED"


def test_missing_bundle_has_no_verdicts(tmp_path):
    report = review_bundle(tmp_path)
    assert report["integrity"] == "INCOMPLETE_EVIDENCE"
    assert report["results"] == []


def test_two_runs_never_correlate(tmp_path):
    record(tmp_path, event(CLAIM, run_id="a"))
    record(tmp_path, event(OBSERVATION, run_id="b"))
    assert {r["verdict"] for r in review_bundle(tmp_path)["results"]} == {
        "UNOBSERVED", "UNCLAIMED",
    }


def test_two_distinct_simultaneous_actions_match_independently(tmp_path):
    for action_id in ("one", "two"):
        record(tmp_path, event(CLAIM, action_id))
    for action_id in ("two", "one"):
        record(tmp_path, event(OBSERVATION, action_id))
    assert review_bundle(tmp_path)["summary"] == {"MATCHED": 2}


def test_duplicate_event_id_across_actions_is_ambiguous(tmp_path):
    item = event(CLAIM)
    record(tmp_path, item)
    record(tmp_path, replace(item, action_id="other"))
    record(tmp_path, event(OBSERVATION))
    assert review_bundle(tmp_path)["summary"] == {"AMBIGUOUS": 2}


def test_replayed_event_is_ambiguous(tmp_path):
    item = event(CLAIM)
    record(tmp_path, item)
    record(tmp_path, item)
    record(tmp_path, event(OBSERVATION))
    result = by_action(review_bundle(tmp_path))["action-1"]
    assert result["reason"] == "DUPLICATE_EVENT_ID"
    assert result["verdict"] == "AMBIGUOUS"


def test_timing_mismatch_is_ambiguous(tmp_path):
    now = datetime.now(timezone.utc)
    record(tmp_path, event(CLAIM, occurred_at=now.isoformat()))
    record(tmp_path, event(OBSERVATION, occurred_at=(now - timedelta(minutes=6)).isoformat()))
    assert by_action(review_bundle(tmp_path))["action-1"]["reason"] == "OUTSIDE_CORRELATION_WINDOW"


def test_resource_conflict_is_mismatch(tmp_path):
    record(tmp_path, event(CLAIM))
    record(tmp_path, event(OBSERVATION, resource="different"))
    result = by_action(review_bundle(tmp_path))["action-1"]
    assert result["verdict"] == "MISMATCH"
    assert result["differences"]["resource"] == {"claimed": "synthetic-1", "observed": "different"}


def test_reported_failure_matches_observed_failure(tmp_path):
    record(tmp_path, event(CLAIM, outcome="failed"))
    record(tmp_path, event(OBSERVATION, outcome="failed"))
    assert review_bundle(tmp_path)["summary"] == {"MATCHED": 1}


@pytest.mark.parametrize("overrides", [
    {"source": "untrusted"}, {"version": True}, {"resource": "private data with spaces"},
    {"occurred_at": "2026-12-25T00:00:00"}, {"action": "delete"},
])
def test_contract_rejects_invalid_events(overrides):
    with pytest.raises(ValueError):
        event(CLAIM, **overrides)


def test_locally_valid_but_wrong_schema_is_not_trusted(tmp_path):
    data = asdict(event(CLAIM))
    data["extra"] = "unexpected"
    chain_event(data, ledger_path=tmp_path / CLAIMS_FILE)
    assert review_bundle(tmp_path)["integrity"] == "INTEGRITY_FAILED"


def test_observation_in_claims_file_is_not_accepted(tmp_path):
    append_event(tmp_path / CLAIMS_FILE, event(OBSERVATION))
    assert review_bundle(tmp_path)["integrity"] == "INTEGRITY_FAILED"


def test_partial_write_is_not_trusted(tmp_path):
    path = tmp_path / CLAIMS_FILE
    record(tmp_path, event(CLAIM))
    path.write_bytes(path.read_bytes()[:-1])
    assert review_bundle(tmp_path)["integrity"] == "INTEGRITY_FAILED"
