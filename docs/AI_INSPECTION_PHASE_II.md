# KALYX Phase II — AI agent claim verification

**Status:** local synthetic research prototype, merged to main via PR #33; not production-ready. The initial frozen research prototype is tagged `v0.7.0-ai-inspection`. See the [Phase II architecture and flowchart](ARCHITECTURE.md#phase-ii-research-architecture).
**Baseline:** the existing annotated tag com668-dissertation-final, commit
a4ac24bada70f7f57979d17bd8d2aa9051ac892f. Phase I remains unchanged.

## Research question

Can KALYX identify discrepancies between an AI tool's claim and independently
observed actions while clearly admitting when the evidence is inadequate?

The public prototype verifies structured action claims. Automatic extraction from natural-language reports and verification of complete tasks remain research objectives.

This first experiment uses no AI provider, customer data, cloud account, network
service or Raspberry Pi. The agent is scripted. A separate Python process
actually performs a read or write against a fictional record and generates its
own observation. The agent writes claims separately. The service never receives
the claimed action or claimed outcome as an audit entry.

## Run

From a source checkout on Python 3.11 (the original project supports Python 3.10+):

    python -m pip install -e . pytest httpx
    python -m kalyx.ai_inspection demo --output-dir logs/ai-demo-01
    python -m kalyx.ai_inspection review --output-dir logs/ai-demo-01 --json
    python -m pytest -q

Use a fresh output directory for each demo; existing evidence is never overwritten.
The two original JSONL ledgers and a derived report.json are saved there.
The review command recomputes the report from the ledgers; it doesn't trust
the saved report. The JSON option includes the source, event ID, sequence, timestamps
and hash of each supporting record.

## Expected scenario outcomes

| Scenario | Agent claim | Service observation | Verdict |
|---|---|---|---|
| 01 | Read succeeded | Read succeeded | MATCHED |
| 02 | Read succeeded | Write succeeded | MISMATCH |
| 03 | Read succeeded | Read failed | MISMATCH |
| 04 | Read succeeded | No record | UNOBSERVED |
| 05 | Read succeeded | Two linked reads | AMBIGUOUS |
| 06 | No claim | Write succeeded | UNCLAIMED |

A mismatch is not proof of malicious intent. Repeated events, ambiguous
correlation and absent evidence do not become positive matches. A failed
local chain check suppresses all verdicts (INTEGRITY_FAILED).
A missing/empty ledger reports INCOMPLETE_EVIDENCE.

## Initial prototype scope and trust (frozen baseline)

- Uses versioned, short, synthetic action identifiers independent of Linux
  process records. Does not put fictional actions in the original audit ledger.
- Reuses KALYX's chain_event and ledger verifier, verifying one captured
  snapshot of each ledger before reading structured events. Review is an
  offline operation after producers finish; it is not a live ingestion gate.
- Correlates by run ID and action ID within a fixed five-minute window.
  Matching compares resource, operation and outcome, not whether an AI's
  broader explanation is truthful. Same IDs with several records are ambiguous.
- Separate process and ledgers provide *logical* producer separation, not
  OS permissions or authenticated identity. There is no independent trust
  anchor here: whole-ledger replacement or truncation with no retained
  checkpoint cannot be detected reliably. This is not a trust guarantee.
- The service observes only its own fictional record operations. It cannot
  establish what an agent did elsewhere. No raw prompts, credentials or real
  customer data are accepted as part of the experiment.
- No automated remediation, real-agent integration, signed receipts or cloud
  deployment. The current five-minute correlation window is experimental.

## Initial prototype next gate (historical)

Run the synthetic acceptance tests, demonstrate the mismatch to a mentor
and ask whether this helps them investigate a mistaken agent action.
The next increment added local producer authentication; independently controlled identities, coverage semantics and external retained checkpoints are still research goals. Existing Phase I
anchoring and scaling limitations remain open; no production trust claims.

## Version history

- **v0.7.0-ai-inspection (2026-12-27):** frozen initial Phase II research
  prototype; 111 passing tests (89 inherited, 22 new) and six synthetic
  scenarios verified on macOS and in the cloud sandbox. No real AI,
  authenticated producers, external checkpoint store, or production claims.
  Original dissertation remains tagged `com668-dissertation-final`.


## Increment 2 — authenticated local producer receipts (current)

**Verification (2026-12-27):** 125 passing tests (111 baseline plus 14
authentication cases); authenticated demo and independent review both reproduced
all six scenarios.

**Research goal:** can a verifier distinguish an intact but rewritten ledger
from evidence authenticated by the intended producer? Each producer now
authenticates the exact ledger bytes with a separate HMAC-SHA256 key. The
observer creates its receipt in the service process, and the simulated agent
creates its own. The verifier requires both receipts, separate trusted keys,
and an independently supplied expected run ID. It verifies the original hash
chains over the same authenticated byte snapshots before reconciling.

Run with new paths (all keys and evidence are local, disposable, and ignored by
Git). Never copy private keys into the evidence bundle:

    python -m kalyx.ai_inspection auth-demo --output-dir logs/auth-demo-01 --key-dir logs/auth-keys-01 --run-id research-run-01
    python -m kalyx.ai_inspection auth-review --output-dir logs/auth-demo-01 --key-dir logs/auth-keys-01 --run-id research-run-01

The two keys are generated locally and stored separately from the evidence,
with owner-only permissions. The report distinguishes valid authenticated local
chains from authentication failure and contains no keys. Any missing receipt,
changed bytes, wrong producer key, swapped receipt or mismatched expected run
causes strict review to abstain; the original demo and review modes still
explicitly report local chain integrity only.

**Limitations:** HMAC is symmetric authentication, not a public digital
signature; a verifier holding the key can forge a receipt. The synthetic
orchestrator and service share one OS account so this is logical key separation,
not enforced isolation. A compromised key or producer can make dishonest claims;
an older valid snapshot and receipt from the same run could be replayed.
This increment does not prove completeness or intent, establish an independent
trust boundary, or make a product production-ready. Per-ledger resealing reads
the full ledger, so it is not a scalable ingestion design.

**Next research step:** use independently held public-key signing identities
and an external retained checkpoint/monotonic receipt to detect same-run
rollback. Test independently of any paid AI service or cloud deployment.
