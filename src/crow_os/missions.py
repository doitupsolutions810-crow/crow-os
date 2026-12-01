"""Saved swarms and mission observation using the existing signed ledger."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import uuid

from .agents import AgentError

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,119}")
_SOURCE = "crow-os/kernel"


class MissionError(ValueError):
    pass


def _fingerprint(agent):
    return hashlib.sha256(json.dumps(agent, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class MissionRegistry:
    """The local operator chooses existing agents; no new authority is minted."""
    def __init__(self, kernel):
        self.kernel = kernel
        self.lock = threading.RLock()

    def _entries(self):
        return self.kernel.ledger.verified_read()

    @staticmethod
    def _swarms(entries):
        return {e["raw"]["id"]: e["raw"] for e in entries
                if e["source"] == _SOURCE and e["kind"] == "swarm.created"}

    def list(self):
        return list(self._swarms(self._entries()).values())

    def _capture(self, ids):
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 8 or
                any(not isinstance(a, str) or not _ID.fullmatch(a) for a in ids) or
                len(set(ids)) != len(ids)):
            raise MissionError("select 1..8 distinct registered agent ids")
        try:
            agents = {a: self.kernel.agents.get(a) for a in ids}
        except AgentError as exc:
            raise MissionError("swarm member not found") from exc
        if any(not isinstance(v, dict) or v.get("id") != a
               for a, v in agents.items()):
            raise MissionError("invalid agent definition")
        return agents

    def create(self, name, ids):
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
            raise MissionError("swarm name must be 1..60 characters")
        with self.lock, self.kernel.agents.lock:
            self._entries()
            agents = self._capture(ids)
            swarm = {"id": uuid.uuid4().hex, "name": name.strip(),
                     "agents": list(ids),
                     "fingerprints": {a: _fingerprint(v) for a, v in agents.items()}}
            self.kernel.ledger.append(_SOURCE, "swarm.created", swarm)
            return swarm

    def prepare(self, swarm_id, objective, tools_enabled=True):
        if not isinstance(objective, str) or not objective.strip() or len(objective) > 10000:
            raise MissionError("objective must be 1..10000 characters")
        if type(tools_enabled) is not bool:
            raise MissionError("tools must be a boolean")
        with self.lock, self.kernel.agents.lock:
            swarm = self._swarms(self._entries()).get(swarm_id)
            if swarm is None:
                raise MissionError("unknown swarm")
            captured = self._capture(swarm["agents"])
            if {a: _fingerprint(v) for a, v in captured.items()} != swarm["fingerprints"]:
                raise MissionError("member definition changed; create a new swarm")
            job_id = self.kernel.workflow.create_job(objective, chain=["fleet", "governance"])
            self.kernel.ledger.append(_SOURCE, "mission.dispatched", {
                "job_id": job_id, "swarm_id": swarm_id, "name": swarm["name"],
                "agents": swarm["agents"], "tools_enabled": tools_enabled})
            return job_id, captured

    def recent(self):
        return [e["raw"] for e in self._entries()
                if e["source"] == _SOURCE and e["kind"] == "mission.dispatched"][-50:][::-1]

    def observe(self, mission_id):
        entries = self._entries()
        mission = next((e["raw"] for e in entries
                        if e["source"] == _SOURCE and e["kind"] == "mission.dispatched"
                        and e["raw"].get("job_id") == mission_id), None)
        if mission is None:
            raise MissionError("unknown mission")
        nodes = {mission_id}
        links = []
        for e in entries:
            raw = e["raw"]
            if (e["source"] == _SOURCE and e["kind"] in ("fleet.member", "agent.spawned")
                    and raw.get("parent_job_id") in nodes):
                nodes.add(raw["child_job_id"])
                links.append({"parent": raw["parent_job_id"], "child": raw["child_job_id"],
                              "agent": raw["agent"], "kind": e["kind"]})
        statuses = {j: "unknown" for j in nodes}
        chains = {}
        timeline = []
        allowed = {"job.created", "job.step", "job.failed", "tool.invoked",
                   "agent.spawned", "fleet.member", "agent.delegation_denied",
                   "mission.dispatched"}
        for e in entries:
            raw, kind = e["raw"], e["kind"]
            jid = raw.get("job_id") or raw.get("child_job_id")
            if jid not in nodes or kind not in allowed:
                continue
            if kind == "job.created":
                statuses[jid] = "running"
                chains[jid] = len(raw.get("chain") or [])
            elif kind == "job.step" and raw.get("step", -1) + 1 >= chains.get(jid, 999):
                statuses[jid] = "completed"
            elif kind == "job.failed":
                statuses[jid] = "failed"
            # No raw objectives, tool response payloads or model text.
            timeline.append({"seq": e["seq"], "ts": e["ts"], "kind": kind,
                             "job_id": jid, "source": e["source"], "digest": e["digest"],
                             "detail": {key: raw[key] for key in
                                        ("agent", "role", "tool", "step", "reason",
                                         "parent_job_id", "granted_tools") if key in raw}})
        return {"mission": mission, "ledger_verified": True, "status": statuses[mission_id],
                "nodes": [{"id": j, "status": statuses[j]} for j in sorted(nodes)],
                "edges": links, "events": timeline[-200:], "event_count": len(timeline)}
