# KALYX Phase II — AI execution assurance

**Status:** local synthetic research prototype, not production-ready.
**Baseline:** the existing annotated tag com668-dissertation-final, commit
a4ac24bada70f7f57979d17bd8d2aa9051ac892f. Phase I remains unchanged.

## Question

Can KALYX identify discrepancies between an AI tool's claim and independently
observed actions while clearly admitting when the evidence is inadequate?

This first experiment uses no AI provider, customer data, cloud account, network
service or Raspberry Pi. The agent is scripted. A separate Python process
actually performs a read or write against a fictional record and generates its
own observation. The agent writes claims separately. The service never receives
the claimed action or claimed outcome as an audit entry.

## Run

From this worktree on Python 3.11 (the original project supports Python 3.10+):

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

## Scope and trust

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

## Next gate

Run the synthetic acceptance tests, demonstrate the mismatch to a mentor
and ask whether this helps them investigate a mistaken agent action.
Only after that, design authenticated producers, coverage/receipt semantics,
and an independent checkpoint store with separate credentials. Existing Phase I
anchoring and scaling limitations remain open; no production trust claims.

## Version history

- **v0.7.0-ai-inspection (2026-12-27):** frozen initial Phase II research
  prototype; 111 passing tests (89 inherited, 22 new) and six synthetic
  scenarios verified on macOS and in the cloud sandbox. No real AI,
  authenticated producers, external checkpoint store, or production claims.
  Original dissertation remains tagged `com668-dissertation-final`.
