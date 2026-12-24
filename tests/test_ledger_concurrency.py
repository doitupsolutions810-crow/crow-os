"""Concurrent ledger verification regression tests."""
from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crow_os.ledger import Ledger
from crow_os.signers import HmacSigner


class LedgerConcurrentVerificationTests(unittest.TestCase):
    def test_parallel_appends_and_governance_verification_share_a_snapshot_lock(self):
        ledger = Ledger(
            Path(tempfile.mkdtemp()) / "ledger.jsonl",
            signer=HmacSigner(b"ledger-concurrency-regression-secret"),
        )
        worker_count = 6
        entries_per_worker = 80
        barrier = threading.Barrier(worker_count)
        failures: list[dict] = []
        failures_lock = threading.Lock()

        def append_and_verify(worker: int) -> None:
            barrier.wait(timeout=5)
            for index in range(entries_per_worker):
                ledger.append("test/worker", "entry", {
                    "worker": worker,
                    "index": index,
                    "payload": "x" * 256,
                })
                # Repeated verification overlaps other workers' appends.
                if index % 3 == 0:
                    verdict = ledger.verify()
                    if not verdict["ok"]:
                        with failures_lock:
                            failures.append(verdict)

        threads = [
            threading.Thread(target=append_and_verify, args=(worker,))
            for worker in range(worker_count)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(failures, [])
        final = ledger.verify()
        self.assertTrue(final["ok"], final["errors"])
        self.assertEqual(final["entries"], worker_count * entries_per_worker)

    def test_verify_still_reports_malformed_lines_without_raising(self):
        path = Path(tempfile.mkdtemp()) / "ledger.jsonl"
        ledger = Ledger(path)
        ledger.append("test", "valid", {"value": 1})
        with ledger._lock:
            with path.open("a") as stream:
                stream.write('{"truncated":')
        verdict = ledger.verify()
        self.assertFalse(verdict["ok"])
        self.assertTrue(any("malformed JSON" in error for error in verdict["errors"]))


if __name__ == "__main__":
    unittest.main()
