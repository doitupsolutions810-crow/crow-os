"""Shared, provenance-preserving research signals for Crow OS.

Signals are discoverable across agents but are not silently copied into
any agent's private memory. The signed ledger remains the source of truth.
"""
from __future__ import annotations

import hashlib
import math
import re
import threading
import uuid
from typing import Any

from .agents import AgentRegistry
from .ledger import Ledger


_TOPIC_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}\Z")
EVENT_KIND = "knowledge.signal.published"
IMPORT_EVENT_KIND = "knowledge.signal.imported"
REVIEW_EVENT_KIND = "knowledge.signal.reviewed"


class KnowledgeError(ValueError):
    """Invalid or unavailable shared-knowledge operation."""


def _text(value: Any, field: str, maximum: int, *, multiline: bool = False) -> str:
    if not isinstance(value, str):
        raise KnowledgeError(f"{field} must be a string")
    value = value.strip()
    allowed = "\n\t" if multiline else ""
    if not value or len(value) > maximum:
        raise KnowledgeError(f"{field} must contain 1..{maximum} characters")
    if any(not char.isprintable() and char not in allowed for char in value):
        raise KnowledgeError(f"{field} contains control characters")
    return value


def _topics(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 8:
        raise KnowledgeError("topics must be a list of at most 8 tags")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise KnowledgeError("topic tags must be strings")
        tag = item.strip().lower()
        if not _TOPIC_RE.fullmatch(tag):
            raise KnowledgeError("topic tags must be 1..40 lowercase letters, digits, dots, underscores or hyphens")
        if tag not in result:
            result.append(tag)
    return result


def _evidence(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 8:
        raise KnowledgeError("evidence must be a list of at most 8 references")
    result: list[str] = []
    for item in value:
        reference = _text(item, "evidence reference", 512)
        if reference not in result:
            result.append(reference)
    return result


class KnowledgeSignals:
    """Append-only cross-agent findings with explicit provenance and bounded fields."""

    MAX_SIGNALS = 200

    def __init__(self, agents: AgentRegistry, ledger: Ledger):
        self.agents = agents
        self.ledger = ledger
        self._import_lock = threading.Lock()

    def publish(self, agent_id: str, title: str, finding: str,
                evidence: Any = None, topics: Any = None,
                source_job_id: str | None = None) -> dict[str, Any]:
        title = _text(title, "title", 160)
        if source_job_id is not None:
            source_job_id = _text(source_job_id, "source_job_id", 64)
        finding = _text(finding, "finding", 5_000, multiline=True)
        references = _evidence(evidence)
        tags = _topics(topics)
        # Keep identity/lifecycle validation atomic with the ledger append:
        # a concurrent delete or pause cannot leave a signal published by
        # an agent that ceased to be eligible before its event was recorded.
        with self.agents.lock:
            agent = self.agents.get_for_execution(agent_id)
            event = self.ledger.append("crow-os/knowledge", EVENT_KIND, {
                "signal_id": uuid.uuid4().hex,
                "agent": agent["id"],
                "job_id": source_job_id,
                "title": title,
                "finding": finding,
                "evidence": references,
                "topics": tags,
                # A published signal is a candidate, not an automatically trusted fact.
                "status": "candidate",
            })
        return self._present(event)

    @staticmethod
    def validate_remote_signal(value: Any) -> dict[str, Any]:
        """Validate bounded peer data before the receiver writes anything."""
        if not isinstance(value, dict):
            raise KnowledgeError("remote signal must be an object")
        allowed_fields = {
            "id", "created_at", "ledger_seq", "ledger_digest", "agent",
            "job_id", "title", "finding", "evidence", "topics",
        }
        missing = allowed_fields - set(value)
        if missing:
            names = ", ".join(sorted(missing))
            raise KnowledgeError(f"remote signal is missing required fields: {names}")
        unexpected = set(value) - allowed_fields
        if unexpected:
            names = ", ".join(sorted(str(name)[:80] for name in unexpected)[:8])
            raise KnowledgeError(f"remote signal has unsupported fields: {names}")
        source_id = value.get("id")
        if not isinstance(source_id, str) or not re.fullmatch(r"[0-9a-f]{32}", source_id):
            raise KnowledgeError("remote signal id is invalid")
        created_at = value.get("created_at")
        if (isinstance(created_at, bool) or not isinstance(created_at, (int, float))
                or not math.isfinite(created_at) or created_at < 0):
            raise KnowledgeError("remote signal timestamp must be a finite non-negative number")
        ledger_seq = value.get("ledger_seq")
        if isinstance(ledger_seq, bool) or not isinstance(ledger_seq, int) or ledger_seq < 0:
            raise KnowledgeError("remote signal ledger sequence is invalid")
        ledger_digest = value.get("ledger_digest")
        if not isinstance(ledger_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", ledger_digest):
            raise KnowledgeError("remote signal ledger digest is invalid")
        agent = _text(value.get("agent"), "remote agent id", 48)
        job_id = value.get("job_id")
        if job_id is not None:
            job_id = _text(job_id, "remote job id", 64)
        evidence = _evidence(value.get("evidence"))
        if value.get("evidence") != evidence:
            raise KnowledgeError("remote evidence references must be normalized and unique")
        topics = _topics(value.get("topics"))
        if value.get("topics") != topics:
            raise KnowledgeError("remote topic tags must be normalized and unique")
        return {
            "id": source_id, "created_at": float(created_at),
            "ledger_seq": ledger_seq, "ledger_digest": ledger_digest,
            "agent": agent, "job_id": job_id,
            "title": _text(value.get("title"), "title", 160),
            "finding": _text(value.get("finding"), "finding", 5_000, multiline=True),
            "evidence": evidence,
            "topics": topics,
        }

    def export_signals(self, limit: int = 10) -> list[dict[str, Any]]:
        """Export only this home's original publications, never imports or reviews."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
            raise KnowledgeError("export limit must be an integer from 1 to 10")
        events = [entry for entry in self.ledger.read()
                  if entry.get("kind") == EVENT_KIND and isinstance(entry.get("raw"), dict)]
        result = []
        for entry in events[-limit:]:
            signal = self._present(entry)
            result.append({key: signal[key] for key in (
                "id", "created_at", "ledger_seq", "ledger_digest", "agent",
                "job_id", "title", "finding", "evidence", "topics")})
        return result

    def import_signal(self, peer_name: str, value: Any) -> tuple[dict[str, Any], bool]:
        """Store a remote finding as a local candidate; return (signal, was_imported)."""
        peer_name = _text(peer_name, "peer name", 48)
        remote = self.validate_remote_signal(value)
        with self._import_lock:
            for entry in self.ledger.read():
                raw = entry.get("raw") or {}
                if (entry.get("kind") == IMPORT_EVENT_KIND
                        and raw.get("origin_peer") == peer_name
                        and raw.get("source_signal_id") == remote["id"]):
                    review = self._latest_review(raw.get("signal_id"))
                    return self._present(entry, review), False
            local_id = hashlib.sha256(
                f"crow-knowledge-import\\0{peer_name}\\0{remote['id']}".encode()
            ).hexdigest()[:32]
            event = self.ledger.append("crow-os/knowledge-federation", IMPORT_EVENT_KIND, {
                "signal_id": local_id,
                "source_signal_id": remote["id"],
                "origin_peer": peer_name,
                "origin_created_at": remote["created_at"],
                "origin_ledger_seq": remote["ledger_seq"],
                "origin_ledger_digest": remote["ledger_digest"],
                "agent": remote["agent"], "job_id": remote["job_id"],
                "title": remote["title"], "finding": remote["finding"],
                "evidence": remote["evidence"], "topics": remote["topics"],
                "status": "candidate",
            })
            return self._present(event), True

    def _latest_review(self, signal_id: str | None = None) -> dict[str, Any] | None:
        original = None
        latest = None
        for entry in self.ledger.read():
            raw = entry.get("raw") or {}
            if entry.get("kind") in (EVENT_KIND, IMPORT_EVENT_KIND) and raw.get("signal_id") == signal_id:
                original = entry
            elif entry.get("kind") == REVIEW_EVENT_KIND and raw.get("signal_id") == signal_id:
                latest = entry
        if original is None or latest is None:
            return None
        raw = latest.get("raw") or {}
        if (raw.get("signal_ledger_seq") == original.get("seq")
                and raw.get("signal_ledger_digest") == original.get("digest")
                and raw.get("decision") in ("approved", "rejected")):
            return latest
        return None

    def review(self, signal_id: str, decision: str,
               notes: str | None = None) -> dict[str, Any]:
        """Append a local-operator review decision without rewriting a signal."""
        if not isinstance(signal_id, str) or not re.fullmatch(r"[0-9a-f]{32}", signal_id):
            raise KnowledgeError("signal_id must be a 32-character lowercase hexadecimal identifier")
        if decision not in ("approved", "rejected"):
            raise KnowledgeError("decision must be approved or rejected")
        if notes is None or (isinstance(notes, str) and not notes.strip()):
            clean_notes = ""
        else:
            clean_notes = _text(notes, "review notes", 500, multiline=True)

        published = None
        for entry in self.ledger.read():
            raw = entry.get("raw") or {}
            if entry.get("kind") in (EVENT_KIND, IMPORT_EVENT_KIND) and raw.get("signal_id") == signal_id:
                published = entry
                break
        if published is None:
            raise KnowledgeError("unknown research signal")

        event = self.ledger.append("crow-os/knowledge-review", REVIEW_EVENT_KIND, {
            "signal_id": signal_id,
            "signal_ledger_seq": published.get("seq"),
            "signal_ledger_digest": published.get("digest"),
            "decision": decision,
            "notes": clean_notes,
            # A role label only: this API does not authenticate a human identity.
            "reviewed_by": "local-operator",
        })
        return self._present(published, event)

    def list_signals(self, limit: int = 50, agent_id: str | None = None,
                     topic: str | None = None) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= self.MAX_SIGNALS:
            raise KnowledgeError(f"limit must be an integer from 1 to {self.MAX_SIGNALS}")
        if agent_id is not None:
            if not isinstance(agent_id, str) or not 1 <= len(agent_id) <= 48:
                raise KnowledgeError("agent filter is invalid")
        tag = None
        if topic is not None:
            tag = _topics([topic])[0]

        events = []
        published_by_id: dict[str, dict[str, Any]] = {}
        reviews_by_id: dict[str, dict[str, Any]] = {}
        for entry in self.ledger.read():
            raw = entry.get("raw")
            if not isinstance(raw, dict):
                continue
            if entry.get("kind") in (EVENT_KIND, IMPORT_EVENT_KIND):
                signal_id = raw.get("signal_id")
                if not isinstance(signal_id, str):
                    continue
                published_by_id[signal_id] = entry
                if agent_id is not None and raw.get("agent") != agent_id:
                    continue
                if tag is not None and tag not in (raw.get("topics") or []):
                    continue
                events.append(entry)
            elif entry.get("kind") == REVIEW_EVENT_KIND:
                signal_id = raw.get("signal_id")
                original = published_by_id.get(signal_id)
                if (original is None
                        or raw.get("signal_ledger_seq") != original.get("seq")
                        or raw.get("signal_ledger_digest") != original.get("digest")
                        or raw.get("decision") not in ("approved", "rejected")):
                    continue
                # Ledger order makes the latest valid review event authoritative.
                reviews_by_id[signal_id] = entry
        return [
            self._present(entry, reviews_by_id.get((entry.get("raw") or {}).get("signal_id")))
            for entry in reversed(events[-limit:])
        ]

    def search(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        """Return relevant candidate signals, most relevant then newest first."""
        query = _text(query, "query", 120)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5:
            raise KnowledgeError("search limit must be an integer from 1 to 5")
        tokens = list(dict.fromkeys(
            token for token in re.findall(r"[a-z0-9][a-z0-9._-]*", query.casefold())
            if len(token) >= 2
        ))
        signals = self.list_signals(limit=self.MAX_SIGNALS)
        ranked: list[tuple[int, int, dict[str, Any]]] = []
        for signal in signals:
            title = str(signal.get("title") or "").casefold()
            haystack = " ".join([
                title,
                str(signal.get("finding") or "").casefold(),
                " ".join(signal.get("topics") or []).casefold(),
                " ".join(signal.get("evidence") or []).casefold(),
            ])
            if tokens:
                score = sum(3 if token in title else 1 if token in haystack else 0
                            for token in tokens)
            else:
                score = 2 if query.casefold() in haystack else 0
            if query.casefold() in haystack:
                score += 2
            if score:
                ranked.append((score, int(signal.get("ledger_seq") or 0), signal))
        ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)
        return [row[2] for row in ranked[:limit]]

    @staticmethod
    def _present(entry: dict[str, Any],
                 review_entry: dict[str, Any] | None = None) -> dict[str, Any]:
        raw = entry.get("raw") or {}
        review_raw = (review_entry or {}).get("raw") or {}
        decision = review_raw.get("decision")
        status = decision if decision in ("approved", "rejected") else raw.get("status", "candidate")
        review = None
        if review_entry is not None and decision in ("approved", "rejected"):
            review = {
                "decision": decision,
                "notes": review_raw.get("notes", ""),
                "reviewed_by": review_raw.get("reviewed_by", "local-operator"),
                "created_at": review_entry.get("ts"),
                "ledger_seq": review_entry.get("seq"),
                "ledger_digest": review_entry.get("digest"),
            }
        return {
            "id": raw.get("signal_id"),
            "created_at": entry.get("ts"),
            "ledger_seq": entry.get("seq"),
            "ledger_digest": entry.get("digest"),
            "agent": raw.get("agent"),
            "job_id": raw.get("job_id"),
            "title": raw.get("title"),
            "finding": raw.get("finding"),
            "evidence": list(raw.get("evidence") or []),
            "topics": list(raw.get("topics") or []),
            "status": status,
            "review": review,
            "origin_peer": raw.get("origin_peer"),
            "source_signal_id": raw.get("source_signal_id"),
            "origin_created_at": raw.get("origin_created_at"),
            "origin_ledger_seq": raw.get("origin_ledger_seq"),
            "origin_ledger_digest": raw.get("origin_ledger_digest"),
        }
