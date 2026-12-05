#!/usr/bin/env python3
"""Export an HMAC-verified ledger snapshot or verify it with a public key."""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey,
)

from crow_os.checkpoint import create_checkpoint, verify_checkpoint
from crow_os.signers import Ed25519Signer


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("--home", required=True, type=Path)
    export.add_argument("--private-key", required=True, type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("--public-key", required=True, type=Path)
    args = parser.parse_args()

    if args.command == "export":
        secret = args.home / "broker.secret"
        ledger_path = args.home / "ledger.jsonl"
        if secret.is_symlink() or not secret.is_file():
            raise ValueError("broker.secret must be an existing regular file")
        if ledger_path.is_symlink() or not ledger_path.is_file():
            raise ValueError("ledger.jsonl must be an existing regular file")
        if os.name == "posix" and stat.S_IMODE(secret.stat().st_mode) & 0o077:
            raise ValueError("broker.secret permissions must be owner-only")
        key = serialization.load_pem_private_key(args.private_key.read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError("private key must be Ed25519 PEM")
        checkpoint = create_checkpoint(
            ledger_path, secret.read_bytes(), Ed25519Signer(private_key=key),
        )
        print(json.dumps(checkpoint, sort_keys=True))
    else:
        key = serialization.load_pem_public_key(args.public_key.read_bytes())
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError("public key must be Ed25519 PEM")
        result = verify_checkpoint(json.load(sys.stdin), Ed25519Signer.verifier(key))
        print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        sys.stderr.write(f"{type(error).__name__}: {error}\n")
        raise SystemExit(1)
