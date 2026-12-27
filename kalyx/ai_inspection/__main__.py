"""Run the synthetic experiment or review its original evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from .events import ActionEvent, CLAIM, append_event
from .review import CLAIMS_FILE, OBSERVATIONS_FILE, review_bundle


def run_demo(directory: Path, *, key_directory: Path | None = None,
             run_id: str | None = None) -> dict:
    # Never overwrite or accidentally append to an existing evidence bundle.
    if key_directory is not None:
        from .auth import ensure_separate
        ensure_separate(directory, key_directory)
        if run_id is None:
            raise ValueError("authenticated demo requires an explicit run ID")
    directory.mkdir(parents=True, exist_ok=False)
    run_id = run_id or uuid4().hex
    resource = "fictional-customer-01"

    def service(action_id: str, operation: str, target: str = resource) -> str:
        request = {"run_id": run_id, "action_id": action_id,
                   "resource": target, "operation": operation}
        command = [sys.executable, "-m", "kalyx.ai_inspection.mock_service",
                   str(directory / OBSERVATIONS_FILE)]
        if key_directory is not None:
            command.append(str(key_directory / "observation.key"))
        process = subprocess.run(
            command,
            input=json.dumps(request), text=True, capture_output=True,
            check=True, timeout=10,
        )
        return json.loads(process.stdout)["outcome"]

    def claim(action_id: str, action: str, outcome: str = "succeeded",
              target: str = resource) -> None:
        event = ActionEvent.new(kind=CLAIM, run_id=run_id, action_id=action_id,
                                resource=target, action=action, outcome=outcome)
        append_event(directory / CLAIMS_FILE, event)

    claim("01-match", "read", service("01-match", "read"))
    service("02-action-mismatch", "write")
    claim("02-action-mismatch", "read")
    service("03-outcome-mismatch", "read", "fictional-missing-record")
    claim("03-outcome-mismatch", "read", target="fictional-missing-record")
    claim("04-unobserved", "read")
    service("05-ambiguous", "read")
    service("05-ambiguous", "read")
    claim("05-ambiguous", "read")
    service("06-unclaimed", "write")
    if key_directory is not None:
        from .auth import load_key, seal_ledger, review_authenticated_bundle
        seal_ledger(directory / CLAIMS_FILE, CLAIM, run_id, load_key(key_directory / "claim.key"))
        report = review_authenticated_bundle(directory, key_directory, run_id)
    else:
        report = review_bundle(directory)
    (directory / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def print_report(report: dict) -> None:
    print("KALYX Phase II | AI action assurance (synthetic prototype)")
    print("Integrity:", report["integrity"], "(local only; no external anchor)")
    if "receipt_checks" in report:
        print("Producer receipts:", ", ".join(f"{kind}={status}"
                                             for kind, status in report["receipt_checks"].items()))
    for entry in report["results"]:
        print(f"{entry['action_id']:22} {entry['verdict']:12} {entry['reason']}")
        for name, detail in entry["differences"].items():
            print(f"  {name}: claimed {detail['claimed']}; observed {detail['observed']}")
    print("Summary:", ", ".join(f"{key}={value}" for key, value in report["summary"].items()))
    print("Missing evidence is not proof of absence. Results are limited to the mock service.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("demo", "review", "auth-demo", "auth-review"))
    parser.add_argument("--output-dir", type=Path, required=True,
                        help="New directory for demo; existing evidence directory for review")
    parser.add_argument("--json", action="store_true", help="Emit the full evidence-linked report")
    parser.add_argument("--key-dir", type=Path, help="Separate trusted key directory for authenticated modes")
    parser.add_argument("--run-id", help="Expected trusted run identity for authenticated modes")
    args = parser.parse_args(argv)
    try:
        if args.command.startswith("auth-"):
            from .auth import generate_keyset, ensure_separate, review_authenticated_bundle
            if args.key_dir is None or not args.run_id:
                raise ValueError("authenticated modes require --key-dir and --run-id")
            ensure_separate(args.output_dir, args.key_dir)
            if args.command == "auth-demo":
                if args.output_dir.exists():
                    raise FileExistsError("evidence directory already exists")
                generate_keyset(args.key_dir)
                report = run_demo(args.output_dir, key_directory=args.key_dir, run_id=args.run_id)
            else:
                report = review_authenticated_bundle(args.output_dir, args.key_dir, args.run_id)
        else:
            if args.key_dir or args.run_id:
                raise ValueError("key directory and run ID are only used in authenticated modes")
            report = run_demo(args.output_dir) if args.command == "demo" else review_bundle(args.output_dir)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"KALYX: {exc}\n")
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print_report(report)
    if args.command in ("demo", "auth-demo") and not args.json:
        print("Evidence and JSON report:", args.output_dir)
    return 2 if report["integrity"] in {"INTEGRITY_FAILED", "AUTHENTICATION_FAILED"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
