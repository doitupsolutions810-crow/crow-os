"""Shared, provenance-preserving research signals for Crow OS.

Signals are discoverable across agents but are not silently copied into
any agent's private memory. The signed ledger remains the source of truth.
"""
from __future__ import annotations

import re
import uuid
from typing import Any

from .agents import AgentRegistry
from .ledger import Ledger


_TOPIC_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}\Z")
EVENT_KIND = "knowledge.signal.published"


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
        for entry in self.ledger.read():
            if entry.get("kind") != EVENT_KIND:
                continue
            raw = entry.get("raw")
            if not isinstance(raw, dict):
                continue
            if agent_id is not None and raw.get("agent") != agent_id:
                continue
            if tag is not None and tag not in (raw.get("topics") or []):
                continue
            events.append(entry)
        return [self._present(entry) for entry in reversed(events[-limit:])]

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
    def _present(entry: dict[str, Any]) -> dict[str, Any]:
        raw = entry.get("raw") or {}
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
            "status": raw.get("status", "candidate"),
        }
