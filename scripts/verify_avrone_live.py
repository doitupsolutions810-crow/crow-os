#!/usr/bin/env python3
"""Verify a real Crow OS -> AVRONE dispatch and its signed completion evidence.

The script prints no credentials or answer text. It exits non-zero unless the
remote execution, both dispatch receipts, artifact digest, and ledger all verify.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


def configure(args: argparse.Namespace) -> None:
    # Permit running inside the Grok Bot container without duplicating secrets
    # into another environment file. Explicit Crow OS variables always win.
    url = (os.environ.get("CROW_OS_AVRONE_URL") or
           os.environ.get("AVRONE_URL") or "").strip()
    token = (os.environ.get("CROW_OS_AVRONE_ADMIN_TOKEN") or
             os.environ.get("AVRONE_ADMIN_TOKEN") or "").strip()
    if not url:
        raise SystemExit("Missing CROW_OS_AVRONE_URL (or AVRONE_URL bridge alias)")
    if len(token) < 16:
        raise SystemExit(
            "Missing/invalid CROW_OS_AVRONE_ADMIN_TOKEN "
            "(or AVRONE_ADMIN_TOKEN bridge alias)"
        )
    os.environ["CROW_OS_AVRONE_URL"] = url
    os.environ["CROW_OS_AVRONE_ADMIN_TOKEN"] = token

    if args.allow_insecure_http:
        parts = urlsplit(url)
        # This convenience switch is deliberately limited to the local Docker
        # host bridge. Never use it to send an admin token to an arbitrary host.
        if parts.scheme != "http" or (parts.hostname or "").lower() != "host.docker.internal":
            raise SystemExit(
                "--allow-insecure-http is only allowed for "
                "http://host.docker.internal on the local Docker bridge"
            )
        os.environ["CROW_OS_AVRONE_ALLOW_INSECURE_HTTP"] = "true"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("squad", "deep"), default="squad")
    parser.add_argument(
        "--objective",
        default="Verify the authorized Crow OS to AVRONE integration. "
                "Return a concise completion confirmation.",
    )
    parser.add_argument(
        "--allow-insecure-http",
        action="store_true",
        help="one-run opt-in for the local host.docker.internal Docker bridge only",
    )
    args = parser.parse_args()
    configure(args)

    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "src"))
    from crow_os.runtime import Kernel  # noqa: E402

    with tempfile.TemporaryDirectory(prefix="crow-os-avrone-verify-") as raw_home:
        kernel = Kernel(Path(raw_home))
        job = kernel.run_avrone(args.objective, mode=args.mode)
        entries = kernel.ledger.read()
        verification = kernel.ledger.verify()
        job_id = job.get("job_id")
        output = kernel.outputs.get(job_id, {})
        run_id = output.get("remote_run_id")
        answer = output.get("artifact") or ""
        digest = hashlib.sha256(answer.encode("utf-8")).hexdigest() if answer else ""

        authorized = any(
            item.get("kind") == "runtime.dispatch.authorized"
            and item.get("raw", {}).get("job_id") == job_id
            for item in entries
        )
        completed_receipts = [
            item for item in entries
            if item.get("kind") == "runtime.dispatch.completed"
            and item.get("raw", {}).get("job_id") == job_id
        ]
        completed = bool(completed_receipts)
        receipt = completed_receipts[-1] if completed_receipts else {}
        receipt_raw = receipt.get("raw", {})
        receipt_matches = bool(
            completed and run_id and receipt_raw.get("remote_run_id") == run_id
            and digest and receipt_raw.get("answer_sha256") == digest
        )
        ledger_ok = bool(verification.get("ok")) and not verification.get("errors")
        checks = {
            "job_completed": job.get("status") == "completed",
            "correct_workflow": job.get("chain") == ["avrone", "governance"],
            "authorization_receipt": authorized,
            "remote_run_id": isinstance(run_id, str) and bool(run_id.strip()),
            "completion_receipt": completed,
            "receipt_matches_remote_result": receipt_matches,
            "artifact_present": bool(answer),
            "signed_ledger_valid": ledger_ok,
        }
        report = {
            "status": "passed" if all(checks.values()) else "failed",
            "job_id": job_id,
            "remote_run_id": run_id,
            "mode": args.mode,
            "artifact_chars": len(answer),
            "artifact_sha256": digest or None,
            "ledger_entries": verification.get("entries"),
            "ledger_errors": len(verification.get("errors", [])),
            "checks": checks,
        }
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
