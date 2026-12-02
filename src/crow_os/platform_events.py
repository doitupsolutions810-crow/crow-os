"""Versioned signed event envelopes for cross-repository platform traffic.

This is an additive protocol alongside the legacy /api/federation/run request.
It supplies a common trust envelope; transports and durable inboxes remain
owned by the receiving service.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
import uuid
from typing import Any, Mapping, Sequence

SCHEMA_VERSION = 1
SIGNATURE_ALGORITHM = "Ed25519"
MAX_TTL_SECONDS = 300
MAX_CLOCK_SKEW_SECONDS = 30
MAX_PAYLOAD_BYTES = 256 * 1024
MAX_ITEMS = 128
MAX_TEXT = 512
DECISIONS = frozenset({"ALLOW", "DENY", "HOLD"})
COMMIT_RE = re.compile(r"^[0-9a-f]{7,64}$")
TEXT_RE = re.compile(r"^[^\x00-\x1f\x7f]+$")

BODY_FIELDS = frozenset({
    "schema_version", "event_id", "trace_id", "parent_event_id",
    "idempotency_key", "issuer", "actor", "audience", "issued_at",
    "expires_at", "action", "resource", "capabilities", "decision",
    "payload", "payload_sha256", "source_commits", "evidence",
    "signature_algorithm", "key_id",
})
ENVELOPE_FIELDS = BODY_FIELDS | {"signature"}


class PlatformEventError(ValueError):
    """A signed platform event is malformed, expired, misrouted or untrusted."""


def _validate_json_value(value: Any, *, depth: int = 0) -> None:
    """Reject Python-only values and ambiguous object keys before JSON signing.

    Python's encoder otherwise accepts tuples and non-string dict keys, and
    coerces integer keys to strings. A receiver in another language can parse
    those bytes differently. Keep the envelope payload inside strict JSON.
    """
    if depth > 32:
        raise PlatformEventError("JSON nesting exceeds the depth limit")
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise PlatformEventError("JSON string is not valid UTF-8") from None
        return
    if isinstance(value, int):
        if abs(value) > (2**53 - 1):
            raise PlatformEventError("JSON integer exceeds the interoperable safe range")
        return
    if isinstance(value, float):
        raise PlatformEventError(
            "platform event numbers must be safe integers; encode decimal measurements as strings"
        )
    if isinstance(value, list):
        for item in value:
            _validate_json_value(item, depth=depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise PlatformEventError("JSON object keys must be strings")
            if (not key or len(key) > 128
                    or any(ord(ch) < 0x20 or ord(ch) > 0x7e for ch in key)):
                raise PlatformEventError("JSON object keys must be printable ASCII")
            _validate_json_value(item, depth=depth + 1)
        return
    raise PlatformEventError("value is not a JSON type")


def _canonical(value: Any) -> str:
    _validate_json_value(value)
    try:
        encoded = json.dumps(
            value, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
        # This exact representation matches the existing federation signer:
        # sorted ASCII keys, compact JSON, and lowercase \uXXXX escaping.
        encoded.encode("ascii")
        return encoded
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError):
        raise PlatformEventError("value is not canonical JSON") from None


def _text(value: Any, field: str, *, limit: int = MAX_TEXT) -> str:
    if (not isinstance(value, str) or not value.strip()
            or len(value) > limit or not TEXT_RE.match(value)):
        raise PlatformEventError(f"invalid {field}")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise PlatformEventError(f"invalid {field}") from None
    return value


def _string_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise PlatformEventError(f"invalid {field}")
    out: list[str] = []
    for item in value:
        item = _text(item, field)
        if item in out:
            raise PlatformEventError(f"duplicate {field} entry")
        out.append(item)
    return sorted(out)


def _source_commits(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or len(value) > MAX_ITEMS:
        raise PlatformEventError("invalid source_commits")
    out: dict[str, str] = {}
    for name, sha in value.items():
        name = _text(name, "source repository", limit=128)
        if not isinstance(sha, str) or not COMMIT_RE.fullmatch(sha):
            raise PlatformEventError("source commit must be a hexadecimal git SHA")
        out[name] = sha
    return dict(sorted(out.items()))


def _validate_body(
    body: Mapping[str, Any],
    *,
    now: int,
    expected_audience: str | None = None,
    expected_issuer: str | None = None,
    expected_key_id: str | None = None,
) -> None:
    if set(body) != BODY_FIELDS:
        raise PlatformEventError("event fields do not match schema version 1")
    if type(body["schema_version"]) is not int or body["schema_version"] != SCHEMA_VERSION:
        raise PlatformEventError("unsupported schema_version")
    for field in ("event_id", "trace_id", "idempotency_key", "issuer",
                  "actor", "audience", "action", "resource", "key_id"):
        _text(body[field], field, limit=128 if field in {"event_id", "trace_id", "idempotency_key"} else MAX_TEXT)
    if body["parent_event_id"] is not None:
        _text(body["parent_event_id"], "parent_event_id", limit=128)
    for field in ("issued_at", "expires_at"):
        if isinstance(body[field], bool) or not isinstance(body[field], int):
            raise PlatformEventError(f"invalid {field}")
    issued_at, expires_at = body["issued_at"], body["expires_at"]
    if issued_at > now + MAX_CLOCK_SKEW_SECONDS:
        raise PlatformEventError("event issued in the future")
    if expires_at < now:
        raise PlatformEventError("event expired")
    if expires_at <= issued_at or expires_at - issued_at > MAX_TTL_SECONDS:
        raise PlatformEventError("invalid event lifetime")
    if expected_audience is not None and body["audience"] != expected_audience:
        raise PlatformEventError("wrong event audience")
    if expected_issuer is not None and body["issuer"] != expected_issuer:
        raise PlatformEventError("wrong event issuer")
    if expected_key_id is not None and body["key_id"] != expected_key_id:
        raise PlatformEventError("untrusted signing key")
    if not isinstance(body["decision"], str) or body["decision"] not in DECISIONS:
        raise PlatformEventError("invalid policy decision")
    _string_list(body["capabilities"], "capability")
    _source_commits(body["source_commits"])
    _string_list(body["evidence"], "evidence")
    if not isinstance(body["payload"], dict):
        raise PlatformEventError("payload must be an object")
    payload_bytes = _canonical(body["payload"]).encode("utf-8")
    if len(payload_bytes) > MAX_PAYLOAD_BYTES:
        raise PlatformEventError("payload exceeds size limit")
    expected_digest = hashlib.sha256(payload_bytes).hexdigest()
    if not isinstance(body["payload_sha256"], str) or not hmac.compare_digest(
        body["payload_sha256"], expected_digest
    ):
        raise PlatformEventError("payload digest mismatch")
    if not isinstance(body["signature_algorithm"], str) or body["signature_algorithm"] != SIGNATURE_ALGORITHM:
        raise PlatformEventError("unsupported signature algorithm")


def create_platform_event(
    identity: Any,
    *,
    actor: str,
    audience: str,
    action: str,
    resource: str,
    idempotency_key: str,
    capabilities: Sequence[str],
    decision: str,
    payload: Mapping[str, Any],
    source_commits: Mapping[str, str] | None = None,
    evidence: Sequence[str] = (),
    trace_id: str | None = None,
    parent_event_id: str | None = None,
    ttl_seconds: int = 120,
    now: int | None = None,
) -> dict[str, Any]:
    """Create and Ed25519-sign an event using Crow OS's federation Identity."""
    clock = int(time.time()) if now is None else now
    if isinstance(clock, bool) or not isinstance(clock, int):
        raise PlatformEventError("now must be an integer epoch timestamp")
    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not 1 <= ttl_seconds <= MAX_TTL_SECONDS:
        raise PlatformEventError("ttl_seconds must be between 1 and 300")
    if not isinstance(payload, Mapping):
        raise PlatformEventError("payload must be an object")
    if not isinstance(capabilities, (list, tuple)) or not isinstance(evidence, (list, tuple)):
        raise PlatformEventError("capabilities and evidence must be lists")
    if source_commits is not None and not isinstance(source_commits, Mapping):
        raise PlatformEventError("source_commits must be an object")
    payload_dict = dict(payload)
    try:
        payload_bytes = _canonical(payload_dict).encode("utf-8")
    except UnicodeEncodeError:
        raise PlatformEventError("payload is not valid UTF-8") from None
    if len(payload_bytes) > MAX_PAYLOAD_BYTES:
        raise PlatformEventError("payload exceeds size limit")
    digest = hashlib.sha256(payload_bytes).hexdigest()
    body = {
        "schema_version": SCHEMA_VERSION,
        "event_id": str(uuid.uuid4()),
        "trace_id": trace_id or str(uuid.uuid4()),
        "parent_event_id": parent_event_id,
        "idempotency_key": idempotency_key,
        "issuer": _text(getattr(identity, "name", None), "identity name"),
        "actor": actor,
        "audience": audience,
        "issued_at": clock,
        "expires_at": clock + ttl_seconds,
        "action": action,
        "resource": resource,
        "capabilities": _string_list(list(capabilities), "capability"),
        "decision": decision,
        "payload": payload_dict,
        "payload_sha256": digest,
        "source_commits": _source_commits(dict(source_commits or {})),
        "evidence": _string_list(list(evidence), "evidence"),
        "signature_algorithm": SIGNATURE_ALGORITHM,
        "key_id": _text(getattr(identity, "fingerprint", None), "key_id"),
    }
    _validate_body(body, now=clock)
    signature = identity.sign(body)
    if not isinstance(signature, str) or not signature:
        raise PlatformEventError("identity did not return a signature")
    return {**body, "signature": signature}


def verify_platform_event(
    envelope: Mapping[str, Any],
    *,
    public_key_hex: str,
    expected_audience: str,
    expected_issuer: str,
    expected_key_id: str,
    now: int | None = None,
) -> dict[str, Any]:
    """Verify shape, expiry, destination, digest and Ed25519 signature.

    The caller must resolve the public key from a trusted registry and supply
    its expected issuer and key ID. Omitting either binding is not permitted:
    a valid signature from an unknown self-signed key is not authorization.
    """
    if not isinstance(envelope, Mapping) or set(envelope) != ENVELOPE_FIELDS:
        raise PlatformEventError("event envelope fields do not match schema")
    signature = envelope.get("signature")
    if not isinstance(signature, str) or not signature:
        raise PlatformEventError("event signature missing")
    body = {key: envelope[key] for key in BODY_FIELDS}
    clock = int(time.time()) if now is None else now
    if isinstance(clock, bool) or not isinstance(clock, int):
        raise PlatformEventError("now must be an integer epoch timestamp")
    _validate_body(
        body, now=clock, expected_audience=expected_audience,
        expected_issuer=expected_issuer, expected_key_id=expected_key_id,
    )
    from .federation import Identity
    if not Identity.verify(public_key_hex, body, signature):
        raise PlatformEventError("event signature does not verify")
    return {**body, "signature": signature}


def capabilities_are_attenuated(
    child_capabilities: Sequence[str],
    parent_capabilities: Sequence[str],
) -> bool:
    """True only when valid, unique child grants are a subset of parent grants."""
    if not isinstance(child_capabilities, (list, tuple)) or not isinstance(parent_capabilities, (list, tuple)):
        return False
    all_values = (*child_capabilities, *parent_capabilities)
    if any(not isinstance(x, str) or not x.strip() for x in all_values):
        return False
    if len(set(child_capabilities)) != len(child_capabilities):
        return False
    if len(set(parent_capabilities)) != len(parent_capabilities):
        return False
    return set(child_capabilities).issubset(set(parent_capabilities))


def replay_key(envelope: Mapping[str, Any]) -> str:
    """Stable issuer-scoped idempotency key for a durable receiver inbox."""
    if not isinstance(envelope, Mapping):
        raise PlatformEventError("event envelope must be an object")
    issuer = _text(envelope.get("issuer"), "issuer")
    key = _text(envelope.get("idempotency_key"), "idempotency_key", limit=128)
    return hashlib.sha256((issuer + "\\0" + key).encode("utf-8")).hexdigest()
