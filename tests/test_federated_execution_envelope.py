import tempfile
import time
import unittest
from pathlib import Path

from crow_os.contracts import build_execution_envelope
from crow_os.federation import FederationError, Identity, verify_incoming
from crow_os.runtime import Kernel


class FederatedExecutionEnvelopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "sender").mkdir()
        self.sender = Identity(root / "sender", "home-a")
        self.receiver = Kernel(root / "receiver")
        self.receiver.peers.register(
            "home-a", "https://home-a.example.test", self.sender.pubkey_hex)

    def tearDown(self):
        self.tmp.cleanup()

    def signed_payload(self, *, agent="researcher", objective="analyze the system",
                       execution=None):
        body = {
            "from": self.sender.name,
            "agent": agent,
            "objective": objective,
            "ts": int(time.time()),
        }
        if execution is not None:
            body["execution"] = execution
        return {**body, "sig": self.sender.sign(body)}

    def test_signed_envelope_is_verified_before_replay_storage(self):
        envelope = build_execution_envelope(
            "dispatch-1", "analyze the system",
            runtime="crow-os", trace_id="123e4567-e89b-42d3-a456-426614174000",
            parent_job_id="origin-parent", agent_id="researcher",
            mode="deep", requested_model="qwen2.5:3b",
            resources={"cpu_limit": 1.5, "memory_mb": 1024, "gpu_count": 0},
            metadata={"purpose": "federated test"},
        )
        payload = self.signed_payload(execution=envelope)
        peer = verify_incoming(self.receiver.peers, payload)
        self.assertEqual(peer["name"], "home-a")
        self.assertEqual(payload["execution"], envelope)
        self.receiver.peers.check_replay(payload)
        with self.assertRaisesRegex(FederationError, "replayed"):
            self.receiver.peers.check_replay(payload)

    def test_tampered_execution_envelope_fails_signature_verification(self):
        envelope = build_execution_envelope(
            "dispatch-2", "analyze the system", runtime="crow-os",
            agent_id="researcher",
        )
        payload = self.signed_payload(execution=envelope)
        payload["execution"]["resources"] = {"memory_mb": 4096}
        with self.assertRaisesRegex(FederationError, "signature"):
            verify_incoming(self.receiver.peers, payload)

    def test_signed_envelope_must_match_agent_and_objective_before_replay(self):
        wrong_agent = build_execution_envelope(
            "dispatch-3", "analyze the system", runtime="crow-os",
            agent_id="different-agent",
        )
        payload = self.signed_payload(execution=wrong_agent)
        with self.assertRaisesRegex(FederationError, "agent_id"):
            verify_incoming(self.receiver.peers, payload)

        wrong_objective = build_execution_envelope(
            "dispatch-4", "other objective", runtime="crow-os",
            agent_id="researcher",
        )
        payload = self.signed_payload(execution=wrong_objective)
        with self.assertRaisesRegex(FederationError, "objective"):
            verify_incoming(self.receiver.peers, payload)

    def test_legacy_signed_dispatch_without_envelope_remains_accepted(self):
        payload = self.signed_payload()
        peer = verify_incoming(self.receiver.peers, payload)
        self.assertEqual(peer["name"], "home-a")
        self.assertNotIn("execution", payload)

    def test_receiver_keeps_trace_parent_and_dispatch_identity_in_its_ledger_job(self):
        agent = self.receiver.agents.create(
            "Researcher", "Review evidence and produce a concise report.")
        trace_id = "123e4567-e89b-42d3-a456-426614174111"
        envelope = build_execution_envelope(
            "dispatch-5", "review this repository",
            runtime="crow-os", trace_id=trace_id,
            parent_job_id="sender-job-42", agent_id=agent["id"],
            mode="deep", requested_model="qwen2.5:3b",
            resources={"cpu_limit": 1, "memory_mb": 1024, "gpu_count": 0},
            metadata={"campaign": "contract-test"},
        )

        def fake_run_agent(objective, agent_id, **kwargs):
            job_id = kwargs["job_id"]
            self.receiver.workflow.report(job_id, agent_id, True, "agent output")
            self.receiver.workflow.report(job_id, "governance", True, "ledger verified")
            self.receiver.outputs[job_id] = {"artifact": "federated result"}
            return self.receiver.workflow.get(job_id)

        self.receiver.run_agent = fake_run_agent
        result = self.receiver.federation_receive(
            "home-a", agent["id"], "review this repository",
            agent=agent, execution=envelope,
        )
        job = result["job"]
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["execution"]["trace_id"], trace_id)
        self.assertEqual(job["execution"]["parent_job_id"], "sender-job-42")
        self.assertEqual(job["execution"]["agent_id"], agent["id"])
        self.assertEqual(job["execution"]["runtime"], "crow-os")
        self.assertEqual(job["execution"]["metadata"]["remote_dispatch_id"], "dispatch-5")
        self.assertEqual(job["execution"]["metadata"]["federated_from"], "home-a")
        self.assertEqual(result["dispatch"]["dispatch_id"], "dispatch-5")
        self.assertEqual(result["dispatch"]["trace_id"], trace_id)
        event = next(
            entry for entry in self.receiver.ledger.read()
            if entry["kind"] == "federation.received"
        )
        self.assertEqual(event["raw"]["job_id"], job["job_id"])
        self.assertEqual(event["raw"]["trace_id"], trace_id)
        self.assertTrue(self.receiver.ledger.verify()["ok"])

    def test_receiver_rejects_envelope_mismatch_before_attesting(self):
        agent = self.receiver.agents.create("Researcher", "Review evidence.")
        bad = build_execution_envelope(
            "dispatch-6", "different objective", runtime="crow-os",
            agent_id=agent["id"],
        )
        before = len(self.receiver.ledger.read())
        with self.assertRaisesRegex(FederationError, "does not match"):
            self.receiver.federation_receive(
                "home-a", agent["id"], "actual objective",
                agent=agent, execution=bad,
            )
        after = self.receiver.ledger.read()[before:]
        self.assertFalse(any(x["kind"] == "federation.received" for x in after))
        self.assertEqual(self.receiver.workflow.jobs(), [])


if __name__ == "__main__":
    unittest.main()
