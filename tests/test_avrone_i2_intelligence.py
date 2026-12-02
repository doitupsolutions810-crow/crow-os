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
from crow_os.signers import HmacSigner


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


if __name__ == "__main__":
    unittest.main()
