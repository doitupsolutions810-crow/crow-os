"""Versioned wire contracts shared by Crow OS, AVRONE and Grok Bot.

The schemas in /schemas are the language-neutral source of truth. This module
implements the execution-envelope subset with stdlib-only validation so the
kernel does not acquire a runtime JSON-Schema dependency.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any

EXECUTION_CONTRACT = "execution-envelope/1"
ASSET_REFERENCE_VERSION = "asset-reference/1"
ASSET_SENSITIVITY = {"public", "internal", "private", "restricted"}
MAX_ASSET_REFERENCE_BYTES = 1_099_511_627_776
_ASSET_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_ASSET_RFC3339 = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt]"
    r"(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    r"(?:\\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])$"
)
RUNTIMES = {"crow-os", "avrone", "grok-bot", "external"}
RESOURCE_LIMITS = {
    "cpu_limit": (float, 0, 256),
    "memory_mb": (int, 64, 1_048_576),
    "gpu_count": (int, 0, 64),
    "timeout_seconds": (int, 1, 604_800),
}
_SECRET_KEY = re.compile(r"(password|secret|token|credential|api[_-]?key|private[_-]?key)", re.I)


class ContractError(ValueError):
    """A value does not satisfy a published platform contract."""


def validate_asset_reference(value: Any) -> dict[str, Any]:
    """Validate asset-reference/1 metadata without dereferencing storage_uri.

    This is a wire-contract validator, not a storage or authorization check.
    Leap-second timestamps are rejected; ordinary RFC 3339 timestamps with
    seconds, optional fractional seconds and an explicit timezone are accepted.
    """
    if not isinstance(value, dict):
        raise ContractError("asset reference must be an object")
    required = {
        "asset_version", "asset_id", "sha256", "media_type", "size_bytes",
        "storage_uri", "created_at", "owner", "sensitivity",
    }
    missing = sorted(required - set(value))
    if missing:
        raise ContractError("missing required asset-reference fields: " + ", ".join(missing))
    allowed = required | {"job_id", "agent_id", "provenance"}
    if set(value) - allowed:
        raise ContractError("unknown asset-reference fields")
    if value["asset_version"] != ASSET_REFERENCE_VERSION:
        raise ContractError("unsupported asset_version")

    asset_id = value["asset_id"]
    try:
        if not isinstance(asset_id, str) or str(uuid.UUID(asset_id)) != asset_id.lower():
            raise ValueError
    except (ValueError, AttributeError):
        raise ContractError("asset_id must be a canonical UUID") from None

    digest = value["sha256"]
    if not isinstance(digest, str) or _ASSET_SHA256.fullmatch(digest) is None:
        raise ContractError("sha256 must be 64 lowercase hexadecimal characters")
    media_type = value["media_type"]
    if not isinstance(media_type, str) or not 1 <= len(media_type) <= 128:
        raise ContractError("media_type must be a non-empty string of at most 128 characters")
    size = value["size_bytes"]
    if isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= MAX_ASSET_REFERENCE_BYTES:
        raise ContractError("size_bytes must be an integer within the asset-reference/1 limit")
    storage_uri = value["storage_uri"]
    if not isinstance(storage_uri, str) or not 1 <= len(storage_uri) <= 2048:
        raise ContractError("storage_uri must be a non-empty string of at most 2048 characters")

    created_at = value["created_at"]
    if not isinstance(created_at, str) or not _ASSET_RFC3339.fullmatch(created_at):
        raise ContractError("created_at must be an RFC 3339 date-time with timezone")
    normalized = created_at[:-1] + "+00:00" if created_at[-1:] in {"Z", "z"} else created_at
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        raise ContractError("created_at must be an RFC 3339 date-time with timezone") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ContractError("created_at must be an RFC 3339 date-time with timezone")

    owner = value["owner"]
    if not isinstance(owner, str) or not 1 <= len(owner) <= 128:
        raise ContractError("owner must be a non-empty string of at most 128 characters")
    for field, limit in (("job_id", 128), ("agent_id", 80)):
        if field in value:
            item = value[field]
            if item is not None and (not isinstance(item, str) or len(item) > limit):
                raise ContractError(f"{field} must be text or null and at most {limit} characters")
    sensitivity = value["sensitivity"]
    if not isinstance(sensitivity, str) or sensitivity not in ASSET_SENSITIVITY:
        raise ContractError("sensitivity is unsupported")

    if "provenance" in value:
        provenance = value["provenance"]
        if not isinstance(provenance, dict) or len(provenance) > 32:
            raise ContractError("provenance must be an object with at most 32 fields")
        for key, item in provenance.items():
            if not isinstance(key, str):
                raise ContractError("provenance keys must be strings")
            if item is not None and not isinstance(item, (str, int, float, bool)):
                raise ContractError(f"provenance.{key} must be a JSON scalar")
            if isinstance(item, float) and (item != item or item in (float("inf"), float("-inf"))):
                raise ContractError(f"provenance.{key} must be finite")

    result = dict(value)
    if "provenance" in result:
        result["provenance"] = dict(result["provenance"])
    return result


def _date(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value or len(value) > 64:
        raise ContractError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ContractError(f"{field} must be an ISO-8601 timestamp") from None
    if parsed.tzinfo is None:
        raise ContractError(f"{field} must include a timezone")
    return parsed


def validate_execution_envelope(envelope: Any) -> dict[str, Any]:
    """Validate and return a shallow copy of an execution-envelope/1 object."""
    if not isinstance(envelope, dict):
        raise ContractError("execution envelope must be an object")
    allowed = {
        "contract_version", "job_id", "trace_id", "parent_job_id", "agent_id",
        "runtime", "mode", "objective", "requested_model", "resources",
        "deadline_at", "idempotency_key", "created_at", "metadata",
    }
    extra = set(envelope) - allowed
    if extra:
        raise ContractError("unknown execution-envelope fields: " + ", ".join(sorted(extra)))
    if envelope.get("contract_version") != EXECUTION_CONTRACT:
        raise ContractError("unsupported execution-envelope contract_version")
    for key, limit in (("job_id", 128), ("objective", 10_000)):
        value = envelope.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ContractError(f"{key} must be a non-empty string of at most {limit} characters")
    trace_id = envelope.get("trace_id")
    if not isinstance(trace_id, str):
        raise ContractError("trace_id must be a UUID")
    try:
        if str(uuid.UUID(trace_id)) != trace_id.lower():
            raise ValueError
    except (ValueError, AttributeError):
        raise ContractError("trace_id must be a canonical UUID") from None
    if envelope.get("runtime") not in RUNTIMES:
        raise ContractError("runtime is not a supported execution runtime")
    for key, limit in (("parent_job_id", 128), ("agent_id", 80), ("mode", 64),
                       ("requested_model", 128), ("idempotency_key", 200)):
        value = envelope.get(key)
        if value is not None and (not isinstance(value, str) or not value.strip() or len(value) > limit):
            raise ContractError(f"{key} must be null or a non-empty string of at most {limit} characters")
    created = _date(envelope.get("created_at"), "created_at")
    deadline = envelope.get("deadline_at")
    if deadline is not None and _date(deadline, "deadline_at") < created:
        raise ContractError("deadline_at cannot precede created_at")
    resources = envelope.get("resources", {})
    if not isinstance(resources, dict):
        raise ContractError("resources must be an object")
    for key, value in resources.items():
        spec = RESOURCE_LIMITS.get(key)
        if spec is None:
            raise ContractError(f"unknown resource limit: {key}")
        kind, lo, hi = spec
        if key == "cpu_limit":
            valid_type = isinstance(value, (int, float)) and not isinstance(value, bool)
            in_range = lo < value <= hi  # CPU must be positive.
        else:
            valid_type = isinstance(value, int) and not isinstance(value, bool)
            in_range = lo <= value <= hi  # zero GPUs is valid for CPU-only workers.
        if not valid_type or not in_range:
            raise ContractError(f"invalid resources.{key}")
    metadata = envelope.get("metadata", {})
    if not isinstance(metadata, dict) or len(metadata) > 32:
        raise ContractError("metadata must be an object with at most 32 fields")
    for key, value in metadata.items():
        if (not isinstance(key, str) or not key or len(key) > 64
                or _SECRET_KEY.search(key)):
            raise ContractError("metadata contains an invalid or secret-like field name")
        if value is not None and not isinstance(value, (str, int, float, bool)):
            raise ContractError(f"metadata.{key} must be a JSON scalar")
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            raise ContractError(f"metadata.{key} must be finite")
    out = dict(envelope)
    out["resources"] = dict(resources)
    out["metadata"] = dict(metadata)
    return out


def build_execution_envelope(
    job_id: str,
    objective: str,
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
    created_at: str | None = None,
) -> dict[str, Any]:
    """Build a validated execution envelope without adding credentials or hidden state."""
    envelope: dict[str, Any] = {
        "contract_version": EXECUTION_CONTRACT,
        "job_id": job_id,
        "trace_id": trace_id or str(uuid.uuid4()),
        "runtime": runtime,
        "objective": objective,
        "created_at": created_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    optional = {
        "parent_job_id": parent_job_id, "agent_id": agent_id, "mode": mode,
        "requested_model": requested_model, "deadline_at": deadline_at,
        "idempotency_key": idempotency_key,
    }
    envelope.update({key: value for key, value in optional.items() if value is not None})
    if resources is not None:
        envelope["resources"] = resources
    if metadata is not None:
        envelope["metadata"] = metadata
    return validate_execution_envelope(envelope)
