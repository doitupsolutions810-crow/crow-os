"""Operator-signed, publicly verifiable checkpoints of the HMAC ledger."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .ledger import Ledger
from .signers import Ed25519Signer, HmacSigner

SCHEMA = "crow-os.ledger-checkpoint/v1"


class CheckpointError(ValueError):
    pass


def create_checkpoint(path: Path, secret: bytes,
                      signer: Ed25519Signer) -> dict[str, Any]:
    ledger = Ledger(path, HmacSigner(secret))
    text = ledger.snapshot()
    result = ledger.verify_text(text)
    if not result["ok"] or result["entries"] == 0:
        raise CheckpointError(f"ledger snapshot verification failed: {result}")
    body = {"schema": SCHEMA, "entries": result["entries"], "ledger": text}
    return {**body, "signature": signer.sign(body)}


def verify_checkpoint(checkpoint: Any, verifier: Ed25519Signer) -> dict[str, Any]:
    if not isinstance(checkpoint, dict) or set(checkpoint) != {
        "schema", "entries", "ledger", "signature"
    }:
        raise CheckpointError("invalid checkpoint fields")
    if (checkpoint["schema"] != SCHEMA
            or type(checkpoint["entries"]) is not int
            or checkpoint["entries"] < 1
            or not isinstance(checkpoint["ledger"], str)
            or not isinstance(checkpoint["signature"], str)):
        raise CheckpointError("invalid checkpoint values")
    body = {key: checkpoint[key] for key in ("schema", "entries", "ledger")}
    if not verifier.verify(body, checkpoint["signature"]):
        raise CheckpointError("invalid checkpoint signature")
    result = Ledger(".").verify_text(checkpoint["ledger"])
    if not result["ok"] or result["entries"] != checkpoint["entries"]:
        raise CheckpointError(f"invalid checkpoint ledger: {result}")
    return result
