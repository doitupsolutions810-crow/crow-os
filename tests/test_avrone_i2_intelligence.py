import sys
import json
import tempfile
import os
import subprocess
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crow_os.runtime import Kernel
from crow_os.intelligence import (
    EVENT_SCHEMA,
    IntelligenceEventError,
    append_intelligence_event,
    validate_event,
)
from crow_os.ledger import Ledger
from crow_os.signers import Ed25519Signer, HmacSigner
from crow_os.checkpoint import CheckpointError, create_checkpoint, verify_checkpoint


class AvroneI2EventContractTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "events.jsonl"
        self.ledger = Ledger(self.path, signer=HmacSigner(b"avrone-i2-test-signing-key-32bytes"))

    def event(self):
        return {
            "schema": EVENT_SCHEMA,
            "event_id": "evt-001",
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "task_id": "task-001",
            "producer": "research-worker-1",
            "correlation_id": "corr-001",
            "event_type": "research.source.captured",
            "data_classification": "public",
            "payload": {"source_id": "src-001", "content_sha256": "a" * 64},
        }

    def test_valid_event_is_appended_and_signed(self):
        entry = append_intelligence_event(self.ledger, self.event())
        self.assertEqual(entry["kind"], "research.source.captured")
        self.assertEqual(entry["raw"]["schema"], EVENT_SCHEMA)
        self.assertIn("sig", entry)
        self.assertTrue(self.ledger.verify()["ok"])

    def test_invalid_event_is_rejected_before_ledger_write(self):
        event = self.event()
        event["data_classification"] = "restricted"
        with self.assertRaises(IntelligenceEventError):
            append_intelligence_event(self.ledger, event)
        self.assertFalse(self.path.exists())

    def test_unknown_fields_and_unknown_event_types_fail_closed(self):
        event = self.event()
        event["untrusted_flag"] = True
        with self.assertRaises(IntelligenceEventError):
            validate_event(event)
        event = self.event()
        event["event_type"] = "deployment.production"
        with self.assertRaises(IntelligenceEventError):
            validate_event(event)

    def test_timezone_is_required(self):
        event = self.event()
        event["occurred_at"] = "2026-12-02T10:00:00"
        with self.assertRaises(IntelligenceEventError):
            validate_event(event)


    def test_repository_helper_appends_signed_event_to_kernel_ledger(self):
        home = Path(tempfile.mkdtemp())
        kernel = Kernel(home, production=False)
        secret_path = home / "broker.secret"
        if os.name == "posix":
            self.assertEqual(secret_path.stat().st_mode & 0o777, 0o600)
        script = Path(__file__).resolve().parents[1] / "tools" / "append_avrone_i2_event.py"
        env = os.environ.copy()
        env["CROW_OS_HOME"] = str(home)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        result = subprocess.run(
            [sys.executable, str(script)],
            input=json.dumps(self.event()),
            text=True,
            capture_output=True,
            env=env,
            check=True,
            timeout=10
        )
        response = json.loads(result.stdout)
        self.assertTrue(response["ok"])
        self.assertTrue(response["signed"])
        verified = Ledger(kernel.ledger.path, signer=HmacSigner(secret_path.read_bytes())).verify()
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["entries"], 1)



    def test_claim_adjudication_event_is_supported(self):
        event = self.event()
        event["event_type"] = "research.claim.adjudicated"
        entry = append_intelligence_event(self.ledger, event)
        self.assertEqual(entry["kind"], "research.claim.adjudicated")
        self.assertTrue(self.ledger.verify()["ok"])

    def test_market_price_observation_event_is_supported(self):
        event = self.event()
        event["event_type"] = "market.price.observed"
        entry = append_intelligence_event(self.ledger, event)
        self.assertEqual(entry["kind"], "market.price.observed")
        self.assertTrue(self.ledger.verify()["ok"])

    def test_oversized_payload_is_rejected(self):
        event = self.event()
        event["payload"] = {"blob": "x" * (256 * 1024 + 1)}
        with self.assertRaises(IntelligenceEventError):
            validate_event(event)

    def test_public_checkpoint_verifies_and_rejects_tampering(self):
        append_intelligence_event(self.ledger, self.event())
        signer = Ed25519Signer.generate()
        verifier = Ed25519Signer.verifier(signer.public_key())
        checkpoint = create_checkpoint(
            self.path, b"avrone-i2-test-signing-key-32bytes", signer)
        self.assertEqual(verify_checkpoint(checkpoint, verifier)["entries"], 1)
        altered = dict(checkpoint, ledger=checkpoint["ledger"].replace("src-001", "src-002"))
        with self.assertRaisesRegex(CheckpointError, "signature"):
            verify_checkpoint(altered, verifier)
        with self.assertRaisesRegex(CheckpointError, "signature"):
            verify_checkpoint(checkpoint, Ed25519Signer.generate())
        body = {key: altered[key] for key in ("schema", "entries", "ledger")}
        altered["signature"] = signer.sign(body)
        with self.assertRaisesRegex(CheckpointError, "invalid checkpoint ledger"):
            verify_checkpoint(altered, verifier)

    def test_checkpoint_rejects_corrupt_or_empty_ledger(self):
        signer = Ed25519Signer.generate()
        self.path.touch()
        with self.assertRaises(CheckpointError):
            create_checkpoint(self.path, b"avrone-i2-test-signing-key-32bytes", signer)
        append_intelligence_event(self.ledger, self.event())
        with self.assertRaises(CheckpointError):
            create_checkpoint(self.path, b"wrong-secret-at-least-16-bytes", signer)
        self.path.write_text(self.path.read_text().replace("src-001", "src-002"))
        with self.assertRaises(CheckpointError):
            create_checkpoint(self.path, b"avrone-i2-test-signing-key-32bytes", signer)


if __name__ == "__main__":
    unittest.main()
