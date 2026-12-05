#!/usr/bin/env python3
"""Append one validated AVRONE-I2 event to an existing Crow OS signed ledger.

The signing key is read only from the selected Crow OS home. It is never
accepted in the event payload, printed, or logged.
"""
from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

from crow_os.intelligence import append_intelligence_event
from crow_os.ledger import Ledger
from crow_os.signers import HmacSigner


def main() -> int:
    home_value = os.environ.get("CROW_OS_HOME", "").strip()
    if not home_value:
        raise SystemExit("CROW_OS_HOME is required")
    home = Path(home_value).expanduser().resolve()
    secret_path = home / "broker.secret"
    ledger_path = home / "ledger.jsonl"

    if secret_path.is_symlink() or not secret_path.is_file():
        raise SystemExit("Crow OS broker.secret must be an existing regular file")
    if ledger_path.is_symlink() or not ledger_path.is_file():
        raise SystemExit("Crow OS ledger.jsonl must be an existing regular file")
    if os.name == "posix":
        mode = stat.S_IMODE(secret_path.stat().st_mode)
        if mode & 0o077:
            raise SystemExit("Crow OS broker.secret permissions must be owner-only (0600)")
    secret = secret_path.read_bytes()
    if len(secret) < 16:
        raise SystemExit("Crow OS broker.secret is too short")

    raw = sys.stdin.read(300_000)
    if not raw or len(raw.encode("utf-8")) > 256 * 1024:
        raise SystemExit("event input is empty or exceeds 256 KiB")
    event = json.loads(raw)
    ledger = Ledger(ledger_path, signer=HmacSigner(secret))
    entry = append_intelligence_event(ledger, event)
    result = {
        "ok": True,
        "sequence": entry["seq"],
        "digest": entry["digest"],
        "kind": entry["kind"],
        "signed": bool(entry.get("sig"))
    }
    sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        # Do not print submitted event bodies or key material.
        sys.stderr.write(type(error).__name__ + ": " + str(error)[:512] + "\n")
        raise SystemExit(1)
