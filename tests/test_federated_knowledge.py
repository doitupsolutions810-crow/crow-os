from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from crow_os.federation import (
    FederationError, Identity, KNOWLEDGE_SYNC_TYPE, signed_knowledge_sync,
    verify_knowledge_sync,
)
from crow_os.runtime import Kernel
from crow_os.server import HomeServer, make_handler


class FederatedKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.sender = Kernel(root / "sender")
        self.receiver = Kernel(root / "receiver")
        self.sender._identity = Identity(self.sender.home, "home-a")
        self.receiver._identity = Identity(self.receiver.home, "home-b")
        receiver_home = HomeServer(self.receiver)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(receiver_home))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.client = build_opener(ProxyHandler({}))
        self.sender.peers.register("home-b", self.base, self.receiver.identity.pubkey_hex)
        self.receiver.peers.register("home-a", "https://home-a.example.test",
                                      self.sender.identity.pubkey_hex)
        agent = self.sender.agents.create("Sender research agent",
                                          "Study local research findings.")
        self.source = self.sender.knowledge.publish(
            agent["id"], "Lattice boundary result",
            "The finite boundary test is stable under the stated conditions.",
            evidence=["experiment:finite-42"], topics=["lattice", "stability"])
        self.sender.knowledge.review(self.source["id"], "approved",
                                     notes="Local-only review; not exported.")

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()
        self.temp.cleanup()

    def test_signed_sync_imports_candidate_with_provenance_only(self):
        result = self.sender.federation_sync_knowledge("home-b", limit=10)
        self.assertEqual(result["received"], 1)
        self.assertEqual(result["imported"], 1)
        self.assertEqual(result["duplicates"], 0)
        imported = self.receiver.knowledge.list_signals()
        self.assertEqual(len(imported), 1)
        signal = imported[0]
        self.assertEqual(signal["title"], "Lattice boundary result")
        self.assertEqual(signal["origin_peer"], "home-a")
        self.assertEqual(signal["source_signal_id"], self.source["id"])
        self.assertEqual(signal["origin_ledger_digest"], self.source["ledger_digest"])
        self.assertEqual(signal["status"], "candidate")
        self.assertIsNone(signal["review"])
        self.assertEqual(self.receiver.knowledge.export_signals(), [])
        local_agent = self.receiver.agents.create("Unrelated local agent",
                                                  "No inherited memory.")
        self.assertEqual(self.receiver.agent_memory_read(local_agent["id"]), "")

        class CapturingClient:
            def __init__(self):
                self.prompt = ""
                self.system = ""

            def chat_stream(self, system, prompt, on_token=None):
                self.prompt, self.system = prompt, system
                if on_token:
                    on_token("reviewed")
                return "reviewed federated evidence"

        reader = self.receiver.agents.create(
            "Federated signal reader", "Evaluate imported findings.",
            tools=["knowledge.read"])
        client = CapturingClient()
        with patch("crow_os.runtime.OllamaClient", return_value=client):
            job = self.receiver.run_agent("knowledge search: lattice", reader["id"])
        self.assertEqual(job["status"], "completed")
        self.assertIn("UNTRUSTED", client.prompt)
        self.assertIn("federated from home-a", client.prompt)
        self.assertIn(self.source["ledger_digest"][:16], client.prompt)
        self.assertTrue(self.receiver.ledger.verify()["ok"])

        again = self.sender.federation_sync_knowledge("home-b", limit=10)
        self.assertEqual(again["received"], 1)
        self.assertEqual(again["imported"], 0)
        self.assertEqual(again["duplicates"], 1)
        self.assertEqual(len(self.receiver.knowledge.list_signals()), 1)

    def test_signature_recipient_timestamp_and_replay_validation(self):
        body = {
            "from": "home-a", "to": "home-b", "type": KNOWLEDGE_SYNC_TYPE,
            "ts": int(time.time()), "batch_id": "a" * 32, "signals": [],
        }
        payload = {**body, "sig": self.sender.identity.sign(body)}
        peer = verify_knowledge_sync(self.receiver.peers, payload, "home-b")
        self.assertEqual(peer["name"], "home-a")
        self.receiver.peers.check_replay(payload)
        with self.assertRaisesRegex(FederationError, "replayed"):
            self.receiver.peers.check_replay(payload)
        tampered = {**payload, "signals": [{"x": 1}]}
        with self.assertRaisesRegex(FederationError, "signature"):
            verify_knowledge_sync(self.receiver.peers, tampered, "home-b")
        wrong_body = {**body, "to": "some-other-home"}
        wrong = {**wrong_body, "sig": self.sender.identity.sign(wrong_body)}
        with self.assertRaisesRegex(FederationError, "recipient"):
            verify_knowledge_sync(self.receiver.peers, wrong, "home-b")
        stale_body = {**body, "ts": 1}
        stale = {**stale_body, "sig": self.sender.identity.sign(stale_body)}
        with self.assertRaisesRegex(FederationError, "stale"):
            verify_knowledge_sync(self.receiver.peers, stale, "home-b")

    def test_sender_rejects_signed_acknowledgements_with_negative_counts(self):
        class Response:
            def __init__(self, body):
                self.body = body
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self, _limit=-1):
                return self.body

        def fake_urlopen(request, timeout):
            request_body = json.loads(request.data)
            ack = {
                "from": "home-b", "to": "home-a",
                "type": KNOWLEDGE_SYNC_TYPE,
                "batch_id": request_body["batch_id"], "ts": int(time.time()),
                "received": 0, "imported": -1, "duplicates": 1,
            }
            return Response(json.dumps({
                "ack": ack, "sig": self.receiver.identity.sign(ack),
            }).encode())

        peer = self.sender.peers.get("home-b")
        with patch("crow_os.federation.urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaisesRegex(FederationError, "acknowledgement"):
                signed_knowledge_sync(self.sender.identity, peer, [])

    def test_bad_batch_is_rejected_before_replay_storage_or_import(self):
        body = {
            "from": "home-a", "to": "home-b", "type": KNOWLEDGE_SYNC_TYPE,
            "ts": int(time.time()), "batch_id": "b" * 32,
            "signals": [{"id": "not-a-valid-id"}],
        }
        payload = {**body, "sig": self.sender.identity.sign(body)}
        request = Request(
            self.base + "/api/federation/knowledge/sync",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(HTTPError) as caught:
            self.client.open(request, timeout=5)
        self.assertEqual(caught.exception.code, 400)
        self.assertEqual(self.receiver.knowledge.list_signals(), [])
        self.assertFalse(any(entry.get("kind") == "federation.knowledge.received"
                             for entry in self.receiver.ledger.read()))


if __name__ == "__main__":
    unittest.main()
