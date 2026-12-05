"""AVRONE-I2 event envelope adapter for the Crow OS attested ledger.

The adapter is additive: it does not weaken or replace Ledger.verify(),
the capability broker, or the existing workflow kernel.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

EVENT_SCHEMA = "avrone-i2.event/v1"
MAX_PAYLOAD_BYTES = 256 * 1024
EVENT_TYPES = {
    "research.task.created",
    "research.source.captured",
    "research.claim.proposed",
    "research.claim.verified",
    "research.claim.adjudicated",
    "research.report.published",
    "sandbox.run.started",
    "sandbox.run.completed",
    "sandbox.run.failed",
    "policy.decision",
    "market.price.observed",
}
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class IntelligenceEventError(ValueError):
    """Raised when an AVRONE-I2 event violates the v1 contract."""


def _identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise IntelligenceEventError(f"{field} must be a 1-128 character identifier")
    return value


def _timestamp(value: Any) -> str:
    if not isinstance(value, str):
        raise IntelligenceEventError("occurred_at must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise IntelligenceEventError("occurred_at must be an ISO-8601 string") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise IntelligenceEventError("occurred_at must include a timezone")
    return value


def validate_event(event: Any) -> dict[str, Any]:
    """Return a safe normalized copy, or fail before any ledger append."""
    if not isinstance(event, dict):
        raise IntelligenceEventError("event must be an object")
    required = {
        "schema", "event_id", "occurred_at", "task_id", "producer",
        "correlation_id", "event_type", "data_classification", "payload",
    }
    if set(event) != required:
        missing = sorted(required - set(event))
        extra = sorted(set(event) - required)
        raise IntelligenceEventError(
            f"event fields mismatch; missing={missing}, extra={extra}")
    if event["schema"] != EVENT_SCHEMA:
        raise IntelligenceEventError("unsupported event schema")
    _identifier(event["event_id"], "event_id")
    _identifier(event["task_id"], "task_id")
    _identifier(event["producer"], "producer")
    _identifier(event["correlation_id"], "correlation_id")
    _timestamp(event["occurred_at"])
    if not isinstance(event["event_type"], str) or event["event_type"] not in EVENT_TYPES:
        raise IntelligenceEventError("unsupported event_type")
    if not isinstance(event["data_classification"], str) or event["data_classification"] not in {"public", "internal"}:
        raise IntelligenceEventError("v1 event classification must be public or internal")
    if not isinstance(event["payload"], dict):
        raise IntelligenceEventError("payload must be an object")
    try:
        encoded = json.dumps(event["payload"], sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError):
        raise IntelligenceEventError("payload must be finite, JSON-serializable UTF-8") from None
    if len(encoded) > MAX_PAYLOAD_BYTES:
        raise IntelligenceEventError("payload exceeds 256 KiB")
    return dict(event)


def append_intelligence_event(ledger, event: Any) -> dict[str, Any]:
    """Validate then append an AVRONE-I2 event to the existing ledger."""
    normalized = validate_event(event)
    return ledger.append(
        source=normalized["producer"],
        kind=normalized["event_type"],
        raw=normalized,
    )
