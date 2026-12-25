"""Role-checked workflow.

Fixes the swarm coordinator audit finding: completion is gated by role,
not by event count. A job advances only when the role that owns the
current step reports; duplicates and out-of-role events are rejected.
All state transitions are written to the ledger, so a restart loses
nothing.
"""
from __future__ import annotations

import uuid
from typing import Any

from .contracts import ContractError, build_execution_envelope
from .ledger import Ledger

CHAIN = ["debugger", "coder", "tester", "governance"]


class WorkflowError(Exception):
    pass


class Workflow:
    def __init__(self, ledger: Ledger):
        self.ledger = ledger

    def _jobs(self) -> dict[str, dict[str, Any]]:
        jobs: dict[str, dict[str, Any]] = {}
        for e in self.ledger.read():
            if e["kind"] == "job.created":
                jobs[e["raw"]["job_id"]] = {
                    "job_id": e["raw"]["job_id"],
                    "objective": e["raw"]["objective"],
                    "step": 0,
                    "status": "running",
                    # Per-job chain (v0.8): custom agents run their own
                    # chain; entries record it at creation. Legacy
                    # entries fall back to the squad CHAIN.
                    "chain": e["raw"].get("chain") or list(CHAIN),
                    "execution": e["raw"].get("execution"),
                }
            elif e["kind"] == "job.step":
                job = jobs.get(e["raw"]["job_id"])
                if job:
                    job["step"] = e["raw"]["step"] + 1
                    if job["step"] >= len(job["chain"]):
                        job["status"] = "completed"
            elif e["kind"] == "job.failed":
                job = jobs.get(e["raw"]["job_id"])
                if job:
                    job["status"] = "failed"
        return jobs

    def jobs(self) -> list[dict[str, Any]]:
        return list(self._jobs().values())

    def create_job(
        self,
        objective: str,
        chain: list[str] | None = None,
        *,
        runtime: str = "crow-os",
        trace_id: str | None = None,
        parent_job_id: str | None = None,
        agent_id: str | None = None,
        mode: str | None = None,
        requested_model: str | None = None,
        resources: dict[str, Any] | None = None,
        deadline_at: str | None = None,
        idempotency_key: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        # The blank-objective invariant lives here, not just in the HTTP
        # layer: every caller (CLI, server, worker) gets it (probe P9).
        if not isinstance(objective, str) or not objective.strip():
            raise WorkflowError("objective must be a non-empty string")
        chain = list(chain) if chain else list(CHAIN)
        if (not chain or any(not isinstance(r, str) or not r.strip() for r in chain)
                or len(set(chain)) != len(chain)):
            raise WorkflowError("chain must be distinct non-empty roles")
        # Governance is not optional: whatever runs, the trust layer
        # has the last word (custom agents included).
        if chain[-1] != "governance":
            raise WorkflowError("every chain must end with governance")
        job_id = uuid.uuid4().hex[:12]
        try:
            execution = build_execution_envelope(
                job_id, objective, runtime=runtime, trace_id=trace_id,
                parent_job_id=parent_job_id, agent_id=agent_id, mode=mode,
                requested_model=requested_model, resources=resources,
                deadline_at=deadline_at, idempotency_key=idempotency_key,
                metadata=metadata,
            )
        except ContractError as error:
            raise WorkflowError(f"invalid execution envelope: {error}") from None
        self.ledger.append("crow-os", "job.created", {
            "job_id": job_id, "objective": objective, "chain": chain,
            "execution": execution,
        })
        return job_id

    def get(self, job_id: str) -> dict[str, Any]:
        job = self._jobs().get(job_id)
        if job is None:
            raise WorkflowError(f"unknown job: {job_id}")
        return job

    def expected_role(self, job_id: str) -> str:
        job = self.get(job_id)
        if job["status"] != "running":
            raise WorkflowError(f"job {job_id} is {job['status']}")
        return job["chain"][job["step"]]

    def report(self, job_id: str, role: str, passed: bool, note: str = "") -> dict[str, Any]:
        job = self.get(job_id)
        if job["status"] != "running":
            raise WorkflowError(f"job {job_id} is {job['status']}")
        expected = job["chain"][job["step"]]
        if role != expected:
            raise WorkflowError(
                f"step {job['step']} belongs to {expected}, not {role}")
        if not passed:
            self.ledger.append("crow-os", "job.failed",
                               {"job_id": job_id, "role": role, "note": note})
            return self.get(job_id)
        self.ledger.append("crow-os", "job.step",
                           {"job_id": job_id, "step": job["step"],
                            "role": role, "note": note})
        return self.get(job_id)
