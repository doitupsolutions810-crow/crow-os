from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crow_os.agents import AgentError
from crow_os.knowledge import KnowledgeError
from crow_os.runtime import Kernel
from crow_os.server import HomeServer, make_handler


class KnowledgeSignalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.kernel = Kernel(Path(self.temp.name))
        self.first = self.kernel.agents.create(
            "Research Alpha", "Investigate assigned questions.")
        self.second = self.kernel.agents.create(
            "Research Beta", "Check evidence independently.")

    def test_publish_is_signed_and_does_not_mutate_private_memory(self):
        signal = self.kernel.knowledge.publish(
            self.first["id"],
            "A measurable lattice invariant",
            "The observed invariant is stable across the tested transformations.\n"
            "The claim remains a candidate pending independent reproduction.",
            evidence=["lab-note:round-4", "dataset:sample-17"],
            topics=["Lattice", "geometry"],
        )
        self.assertEqual(signal["agent"], self.first["id"])
        self.assertEqual(signal["title"], "A measurable lattice invariant")
        self.assertEqual(signal["status"], "candidate")
        self.assertEqual(signal["topics"], ["lattice", "geometry"])
        self.assertEqual(signal["evidence"], ["lab-note:round-4", "dataset:sample-17"])
        self.assertEqual(signal["ledger_seq"], 0)
        self.assertTrue(signal["ledger_digest"])
        self.assertTrue(self.kernel.ledger.verify()["ok"])
        self.assertEqual(self.kernel.agent_memory_read(self.first["id"]), "")

    def test_signals_are_shared_and_filterable_with_attribution(self):
        a = self.kernel.knowledge.publish(
            self.first["id"], "First result", "A candidate result.",
            topics=["quantum"])
        b = self.kernel.knowledge.publish(
            self.second["id"], "Second result", "An independent candidate.",
            topics=["optics"])
        c = self.kernel.knowledge.publish(
            self.first["id"], "Third result", "A related follow-up.",
            topics=["quantum", "geometry"])

        all_signals = self.kernel.knowledge.list_signals()
        self.assertEqual([item["id"] for item in all_signals],
                         [c["id"], b["id"], a["id"]])
        self.assertEqual(
            [item["id"] for item in self.kernel.knowledge.list_signals(
                agent_id=self.first["id"])],
            [c["id"], a["id"]],
        )
        self.assertEqual(
            [item["id"] for item in self.kernel.knowledge.list_signals(
                topic="quantum")],
            [c["id"], a["id"]],
        )
        self.assertEqual(
            [item["id"] for item in self.kernel.knowledge.list_signals(limit=1)],
            [c["id"]],
        )

    def test_paused_agent_cannot_publish(self):
        self.kernel.agents.set_state(self.first["id"], "paused")
        with self.assertRaises(AgentError):
            self.kernel.knowledge.publish(
                self.first["id"], "Should not publish",
                "No event should be written.")
        self.assertEqual(self.kernel.knowledge.list_signals(), [])

    def test_invalid_titles_and_findings_are_rejected(self):
        for title in (None, "", "x" * 161, "bad\x00title"):
            with self.subTest(title=repr(title)):
                with self.assertRaises(KnowledgeError):
                    self.kernel.knowledge.publish(
                        self.first["id"], title, "A valid finding.")
        for finding in (None, "", "x" * 5001, "bad\x00finding"):
            with self.subTest(finding=repr(finding)):
                with self.assertRaises(KnowledgeError):
                    self.kernel.knowledge.publish(
                        self.first["id"], "A valid title", finding)

    def test_evidence_topics_and_query_bounds_are_validated(self):
        with self.assertRaises(KnowledgeError):
            self.kernel.knowledge.publish(
                self.first["id"], "Title", "Finding", evidence="not-a-list")
        with self.assertRaises(KnowledgeError):
            self.kernel.knowledge.publish(
                self.first["id"], "Title", "Finding", evidence=["x" * 513])
        with self.assertRaises(KnowledgeError):
            self.kernel.knowledge.publish(
                self.first["id"], "Title", "Finding", topics=["Bad Tag"])
        with self.assertRaises(KnowledgeError):
            self.kernel.knowledge.publish(
                self.first["id"], "Title", "Finding", topics=["tag"] * 9)
        with self.assertRaises(KnowledgeError):
            self.kernel.knowledge.list_signals(limit=0)
        with self.assertRaises(KnowledgeError):
            self.kernel.knowledge.list_signals(limit=True)

    def test_local_api_can_publish_and_retrieve_signals(self):
        home = HomeServer(self.kernel)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(home))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"

        payload = {
            "agent": self.first["id"],
            "title": "API research signal",
            "finding": "A result published through the local API.",
            "topics": ["api", "research"],
            "evidence": ["experiment:12"],
        }
        request = Request(
            base + "/api/knowledge/signals",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=5) as response:
            self.assertEqual(response.status, 201)
            created = json.loads(response.read())["signal"]
        with urlopen(
            base + "/api/knowledge/signals?topic=research", timeout=5
        ) as response:
            listed = json.loads(response.read())["signals"]
        self.assertEqual(listed[0]["id"], created["id"])
        self.assertEqual(listed[0]["agent"], self.first["id"])


if __name__ == "__main__":
    unittest.main()
