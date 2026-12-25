"""Concurrency tests for the capability broker's persisted state."""
import tempfile
import threading
import unittest
from pathlib import Path

from crow_os.capabilities import Broker

SECRET = b"capability-issue-concurrency-secret-32"
RIGHTS = [{"method": "EXECUTE", "resource": "jobs.worker"}]


class CapabilityIssuanceConcurrencyTests(unittest.TestCase):
    def test_parallel_issuance_preserves_the_signed_shared_state(self):
        state_path = Path(tempfile.mkdtemp()) / "broker_state.json"
        broker = Broker(SECRET, state_path=state_path)
        workers = 12
        issues_per_worker = 16
        barrier = threading.Barrier(workers)
        result_lock = threading.Lock()
        issued = []
        errors = []

        def issue_many(worker_id):
            try:
                barrier.wait(timeout=10)
                local = [
                    broker.issue(
                        f"worker-{worker_id}", RIGHTS,
                        ttl_seconds=300, rate_limit=1)
                    for _ in range(issues_per_worker)
                ]
                with result_lock:
                    issued.extend(local)
            except Exception as exc:  # capture worker failures for the assertion
                with result_lock:
                    errors.append(f"{type(exc).__name__}: {exc}")

        threads = [
            threading.Thread(target=issue_many, args=(i,), daemon=True)
            for i in range(workers)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        alive = [thread.name for thread in threads if thread.is_alive()]
        self.assertEqual(alive, [], f"issuance threads did not finish: {alive}")
        self.assertEqual(errors, [], f"concurrent issue() errors: {errors}")
        self.assertEqual(len(issued), workers * issues_per_worker)

        # Reconstructing a broker verifies the persisted HMAC signature.
        # The previous implementation could sign a dictionary snapshot,
        # then allow another thread to mutate that dictionary before the
        # serialized JSON was written, leaving a valid-looking but
        # unverifiable state file or losing lineage entries.
        restored = Broker(SECRET, state_path=state_path)
        self.assertEqual(len(restored._lineage), len(issued))
        self.assertEqual(len(restored._root_limits), len(issued))

        # Every issued root remains usable exactly once after reload.
        for cap in issued:
            self.assertEqual(
                restored.authorize(cap, "EXECUTE", "jobs.worker")["status"],
                "ok")


if __name__ == "__main__":
    unittest.main()
