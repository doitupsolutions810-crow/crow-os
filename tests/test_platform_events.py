from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from crow_os.federation import Identity
from crow_os.platform_events import (
    PlatformEventError,
    capabilities_are_attenuated,
    create_platform_event,
    replay_key,
    _canonical,
    verify_platform_event,
)


def _nested_list(depth):
    value = 0
    for _ in range(depth):
        value = [value]
    return value


class PlatformEventTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "sender").mkdir(parents=True, exist_ok=True)
        (self.root / "receiver").mkdir(parents=True, exist_ok=True)
        self.identity = Identity(self.root / "sender", "runtime-a")
        self.receiver = Identity(self.root / "receiver", "runtime-b")

    def make_event(self, **kwargs):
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
        return create_platform_event(self.identity, **options)

    def verify(self, event, **kwargs):
        options = {
            "public_key_hex": self.identity.pubkey_hex,
            "expected_audience": "avrone-daemon",
            "expected_issuer": "runtime-a",
            "expected_key_id": self.identity.fingerprint,
            "now": 1_800_000_030,
        }
        options.update(kwargs)
        return verify_platform_event(event, **options)


    def test_published_schema_matches_runtime_contract(self):
        schema_path = Path(__file__).resolve().parents[1] / "schemas" / "platform-event.v1.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(
            set(schema["required"]),
            {
                "schema_version", "event_id", "trace_id", "parent_event_id",
                "idempotency_key", "issuer", "actor", "audience", "issued_at",
                "expires_at", "action", "resource", "capabilities", "decision",
                "payload", "payload_sha256", "source_commits", "evidence",
                "signature_algorithm", "key_id", "signature",
            },
        )
        self.assertEqual(schema["properties"]["signature_algorithm"]["const"], "Ed25519")
        self.assertEqual(schema["x-runtime-constraints"]["max_ttl_seconds"], 300)
        self.assertTrue(schema["x-runtime-constraints"]["signature_verification_requires_expected_issuer_and_key_id"])

    def test_round_trip_is_signed_and_bound_to_audience(self):
        event = self.make_event()
        verified = self.verify(
            event, expected_issuer="runtime-a",
            expected_key_id=self.identity.fingerprint,
        )
        self.assertEqual(verified["event_id"], event["event_id"])
        self.assertEqual(verified["payload"]["path"], "README.md")

    def test_rejects_tampering_and_wrong_context(self):
        cases = [
            ("schema_version", 1.0, "schema_version"),
            ("audience", "grok-bot", "audience"),
            ("issuer", "unknown-runtime", "issuer"),
            ("decision", "MAYBE", "decision"),
            ("issued_at", True, "issued_at"),
            ("expires_at", 1_800_000_000, "expired|lifetime"),
            ("payload_sha256", "0" * 64, "digest"),
            ("signature_algorithm", "HS256", "algorithm"),
        ]
        event = self.make_event()
        for field, value, expected in cases:
            with self.subTest(field=field):
                forged = copy.deepcopy(event)
                forged[field] = value
                with self.assertRaisesRegex(PlatformEventError, expected):
                    self.verify(forged)


    def test_verifier_requires_trusted_issuer_and_key_id(self):
        event = self.make_event()
        with self.assertRaises(TypeError):
            verify_platform_event(
                event, public_key_hex=self.identity.pubkey_hex,
                expected_audience="avrone-daemon",
            )
        with self.assertRaisesRegex(PlatformEventError, "untrusted signing key"):
            self.verify(event, expected_key_id="untrusted-key")
        with self.assertRaisesRegex(PlatformEventError, "wrong event issuer"):
            self.verify(event, expected_issuer="untrusted-issuer")

    def test_rejects_payload_mutation_before_signature_check(self):
        event = self.make_event()
        event["payload"]["path"] = "../etc/shadow"
        with self.assertRaisesRegex(PlatformEventError, "digest"):
            self.verify(event)

    def test_rejects_non_string_keys_and_python_only_payload_values(self):
        too_deep = 0
        for _ in range(34):
            too_deep = [too_deep]
        payloads = [
            {1: "numeric key"},
            {"nested": {False: "boolean key"}},
            {"tuple": (1, 2)},
            {"huge_integer": 2**60},
            {"not_finite": float("inf")},
            {"decimal": 0.25},
            {"unicode_key": {"café": "not canonical"}},
            {"too_deep": too_deep},
        ]
        for payload in payloads:
            with self.subTest(payload=repr(payload)[:80]):
                with self.assertRaises(PlatformEventError):
                    self.make_event(payload=payload)

    def test_rejects_invalid_unicode_in_text_fields_and_payload(self):
        with self.assertRaisesRegex(PlatformEventError, "invalid actor"):
            self.make_event(actor="agent-\ud800")
        with self.assertRaisesRegex(PlatformEventError, "valid UTF-8"):
            self.make_event(payload={"invalid": "\ud800"})


    def test_canonical_json_matches_federation_and_cross_language_contract(self):
        self.assertEqual(
            _canonical({"z": "Café 🚀", "a": 2}),
            '{"a":2,"z":"Caf\\u00e9 \\ud83d\\ude80"}',
        )
        event = self.make_event(payload={"message": "Café 🚀", "count": 4})
        verified = self.verify(event)
        self.assertEqual(verified["payload"]["message"], "Café 🚀")

    def test_rejects_signature_mutation(self):
        event = self.make_event()
        event["signature"] = "00" * 64
        with self.assertRaisesRegex(PlatformEventError, "signature"):
            self.verify(event)

    def test_rejects_expired_future_and_overlong_lifetimes(self):
        event = self.make_event()
        for now in (1_800_000_121, 1_799_999_000):
            with self.subTest(now=now):
                with self.assertRaises(PlatformEventError):
                    verify_platform_event(
                        event, public_key_hex=self.identity.pubkey_hex,
                        expected_audience="avrone-daemon",
                        expected_issuer="runtime-a",
                        expected_key_id=self.identity.fingerprint, now=now,
                    )
        with self.assertRaisesRegex(PlatformEventError, "ttl_seconds"):
            create_platform_event(
                self.identity, actor="agent", audience="x", action="a",
                resource="r", idempotency_key="k", capabilities=[],
                decision="HOLD", payload={}, ttl_seconds=301,
                now=1_800_000_000,
            )

    def test_capability_attenuation_is_subset_not_superset(self):
        self.assertTrue(capabilities_are_attenuated(
            ["fs.read"], ["fs.read", "repo.inspect"]))
        self.assertTrue(capabilities_are_attenuated([], ["fs.read"]))
        self.assertFalse(capabilities_are_attenuated(["fs.write"], ["fs.read"]))
        self.assertFalse(capabilities_are_attenuated(
            ["fs.read"], ["fs.read", "fs.read"]))

    def test_replay_key_is_stable_and_issuer_scoped(self):
        event = self.make_event()
        self.assertEqual(replay_key(event), replay_key(dict(event)))
        other = dict(event, issuer="runtime-c")
        self.assertNotEqual(replay_key(event), replay_key(other))


if __name__ == "__main__":
    unittest.main()
