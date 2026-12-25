import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crow_os.contracts import ContractError, build_execution_envelope, validate_execution_envelope
from crow_os.ledger import Ledger
from crow_os.workflow import Workflow, WorkflowError


class ExecutionEnvelopeTests(unittest.TestCase):
    def test_builder_creates_versioned_trace_and_defaults(self):
        envelope = build_execution_envelope("job-123", "Analyze this system")
        self.assertEqual(envelope["contract_version"], "execution-envelope/1")
        self.assertEqual(envelope["job_id"], "job-123")
        self.assertEqual(envelope["runtime"], "crow-os")
        self.assertEqual(str(uuid.UUID(envelope["trace_id"])), envelope["trace_id"])
        self.assertIn("created_at", envelope)

    def test_valid_envelope_supports_delegation_and_resource_limits(self):
        envelope = build_execution_envelope(
            "child-1", "Run a bounded task",
            runtime="avrone", parent_job_id="parent-1", agent_id="researcher",
            mode="squad", requested_model="qwen2.5:3b",
            resources={"cpu_limit": 2, "memory_mb": 2048, "gpu_count": 0, "timeout_seconds": 900},
            idempotency_key="fleet-task-42",
            metadata={"origin": "crow-os", "attempt": 1},
        )
        self.assertEqual(validate_execution_envelope(envelope), envelope)
        self.assertEqual(envelope["parent_job_id"], "parent-1")
        self.assertEqual(envelope["resources"]["memory_mb"], 2048)

    def test_invalid_envelope_shapes_fail_closed(self):
        good = build_execution_envelope("job-1", "valid")
        bad = [
            dict(good, contract_version="execution-envelope/99"),
            dict(good, trace_id="not-a-uuid"),
            dict(good, runtime="unknown-runtime"),
            dict(good, objective=" " * 2),
            dict(good, resources={"memory_mb": True}),
            dict(good, resources={"cpu_limit": 0}),
            dict(good, metadata={"api_token": "must-not-be-stored"}),
            dict(good, unexpected="not-in-v1"),
        ]
        for envelope in bad:
            with self.subTest(envelope=envelope):
                with self.assertRaises(ContractError):
                    validate_execution_envelope(envelope)

    def test_deadline_must_not_precede_creation(self):
        with self.assertRaises(ContractError):
            build_execution_envelope(
                "job-2", "deadline test",
                created_at="2026-12-25T12:00:00Z",
                deadline_at="2026-12-25T11:59:59Z",
            )


class WorkflowEnvelopeTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger(Path(tempfile.mkdtemp()) / "ledger.jsonl")
        self.workflow = Workflow(self.ledger)

    def test_execution_envelope_is_attested_and_rebuilt_after_reload(self):
        job_id = self.workflow.create_job(
            "inspect the runtime",
            chain=["inspector", "governance"],
            runtime="grok-bot",
            agent_id="inspector",
            mode="deep",
            requested_model="qwen2.5:3b",
            resources={"cpu_limit": 1.5, "memory_mb": 1024},
            parent_job_id="parent-001",
            idempotency_key="traceable-task",
        )
        job = self.workflow.get(job_id)
        execution = job["execution"]
        self.assertEqual(execution["job_id"], job_id)
        self.assertEqual(execution["runtime"], "grok-bot")
        self.assertEqual(execution["agent_id"], "inspector")
        self.assertEqual(execution["parent_job_id"], "parent-001")
        self.assertTrue(self.ledger.verify()["ok"])
        reloaded = Workflow(self.ledger).get(job_id)
        self.assertEqual(reloaded["execution"], execution)

    def test_invalid_envelope_does_not_create_a_job_or_ledger_event(self):
        before = len(self.ledger.read())
        with self.assertRaises(WorkflowError):
            self.workflow.create_job("bad resource", resources={"memory_mb": True})
        self.assertEqual(len(self.ledger.read()), before)
        self.assertEqual(self.workflow.jobs(), [])


if __name__ == "__main__":
    unittest.main()
