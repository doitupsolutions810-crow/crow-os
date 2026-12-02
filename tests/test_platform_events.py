from __future__ import annotations

import copy
import pytest

from crow_os.federation import Identity
from crow_os.platform_events import (
    PlatformEventError,
    capabilities_are_attenuated,
    create_platform_event,
    replay_key,
    verify_platform_event,
)


def _identities(tmp_path):
    (tmp_path / "sender").mkdir(parents=True, exist_ok=True)
    (tmp_path / "receiver").mkdir(parents=True, exist_ok=True)
    sender = Identity(tmp_path / "sender", "runtime-a")
    Identity(tmp_path / "receiver", "runtime-b")
    return sender


def _event(tmp_path, **kwargs):
    identity = _identities(tmp_path)
    options = {
        "actor": "agent-7",
        "audience": "avrone-daemon",
        "action": "tool.invoke",
        "resource": "workspace:project-a",
        "idempotency_key": "mission-42:step-3",
        "capabilities": ["fs.read", "repo.inspect"],
        "decision": "ALLOW",
        "payload": {"path": "README.md", "limit": 4096},
        "source_commits": {"crow-os": "0123456789abcdef"},
        "evidence": ["sha256:" + "a" * 64],
        "trace_id": "trace-42",
        "now": 1_800_000_000,
    }
    options.update(kwargs)
    return identity, create_platform_event(identity, **options)


def test_platform_event_round_trip_is_signed_and_bound_to_audience(tmp_path):
    identity, event = _event(tmp_path)
    verified = verify_platform_event(
        event, public_key_hex=identity.pubkey_hex,
        expected_audience="avrone-daemon",
        expected_issuer="runtime-a", expected_key_id=identity.fingerprint,
        now=1_800_000_030,
    )
    assert verified["event_id"] == event["event_id"]
    assert verified["payload"]["path"] == "README.md"


@pytest.mark.parametrize("field,value,match", [
    ("audience", "grok-bot", "audience"),
    ("issuer", "unknown-runtime", "issuer"),
    ("decision", "MAYBE", "decision"),
    ("issued_at", True, "issued_at"),
    ("expires_at", 1_800_000_000, "expired|lifetime"),
    ("payload_sha256", "0" * 64, "digest"),
    ("signature_algorithm", "HS256", "algorithm"),
])
def test_platform_event_rejects_tampering_and_wrong_context(tmp_path, field, value, match):
    identity, event = _event(tmp_path)
    forged = copy.deepcopy(event)
    forged[field] = value
    with pytest.raises(PlatformEventError, match=match):
        verify_platform_event(
            forged, public_key_hex=identity.pubkey_hex,
            expected_audience="avrone-daemon",
            expected_issuer="runtime-a", now=1_800_000_030,
        )


def test_platform_event_rejects_signature_mutation(tmp_path):
    identity, event = _event(tmp_path)
    event["payload"]["path"] = "../etc/shadow"
    with pytest.raises(PlatformEventError, match="digest"):
        verify_platform_event(event, public_key_hex=identity.pubkey_hex,
                              expected_audience="avrone-daemon", now=1_800_000_030)


def test_platform_event_rejects_expired_future_and_overlong_lifetimes(tmp_path):
    identity, event = _event(tmp_path)
    for now in (1_800_000_121, 1_799_999_000):
        with pytest.raises(PlatformEventError):
            verify_platform_event(event, public_key_hex=identity.pubkey_hex,
                                  expected_audience="avrone-daemon", now=now)
    with pytest.raises(PlatformEventError, match="ttl_seconds"):
        create_platform_event(identity, actor="agent", audience="x", action="a",
                              resource="r", idempotency_key="k", capabilities=[],
                              decision="HOLD", payload={}, ttl_seconds=301,
                              now=1_800_000_000)


def test_capability_attenuation_is_subset_not_superset():
    assert capabilities_are_attenuated(["fs.read"], ["fs.read", "repo.inspect"])
    assert capabilities_are_attenuated([], ["fs.read"])
    assert not capabilities_are_attenuated(["fs.write"], ["fs.read"])
    assert not capabilities_are_attenuated(["fs.read"], ["fs.read"] + ["fs.read"])


def test_replay_key_is_stable_and_issuer_scoped(tmp_path):
    identity, event = _event(tmp_path)
    assert replay_key(event) == replay_key(dict(event))
    other = dict(event, issuer="runtime-c")
    assert replay_key(event) != replay_key(other)
