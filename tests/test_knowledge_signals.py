from __future__ import annotations

import json
import threading
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

import pytest

from crow_os.agents import AgentError
from crow_os.knowledge import KnowledgeError
from crow_os.runtime import Kernel
from crow_os.server import HomeServer, make_handler


def _kernel(tmp_path):
    kernel = Kernel(tmp_path)
    first = kernel.agents.create("Research Alpha", "Investigate assigned questions.")
    second = kernel.agents.create("Research Beta", "Check evidence independently.")
    return kernel, first, second


def test_publish_is_signed_provenance_preserving_and_does_not_mutate_private_memory(tmp_path):
    kernel, first, _ = _kernel(tmp_path)

    signal = kernel.knowledge.publish(
        first["id"],
        "A measurable lattice invariant",
        "The observed invariant is stable across the tested transformations.\\n"
        "The claim remains a candidate pending independent reproduction.",
        evidence=["lab-note:round-4", "dataset:sample-17"],
        topics=["Lattice", "geometry"],
    )

    assert signal["agent"] == first["id"]
    assert signal["title"] == "A measurable lattice invariant"
    assert signal["status"] == "candidate"
    assert signal["topics"] == ["lattice", "geometry"]
    assert signal["evidence"] == ["lab-note:round-4", "dataset:sample-17"]
    assert signal["ledger_seq"] == 0
    assert signal["ledger_digest"]
    assert kernel.ledger.verify()["ok"]
    assert kernel.agent_memory_read(first["id"]) == ""


def test_signals_are_shared_and_filterable_without_changing_attribution(tmp_path):
    kernel, first, second = _kernel(tmp_path)
    a = kernel.knowledge.publish(first["id"], "First result", "A candidate result.", topics=["quantum"])
    b = kernel.knowledge.publish(second["id"], "Second result", "An independent candidate.", topics=["optics"])
    c = kernel.knowledge.publish(first["id"], "Third result", "A related follow-up.", topics=["quantum", "geometry"])

    all_signals = kernel.knowledge.list_signals()
    assert [item["id"] for item in all_signals] == [c["id"], b["id"], a["id"]]
    assert [item["id"] for item in kernel.knowledge.list_signals(agent_id=first["id"])] == [c["id"], a["id"]]
    assert [item["id"] for item in kernel.knowledge.list_signals(topic="quantum")] == [c["id"], a["id"]]
    assert [item["id"] for item in kernel.knowledge.list_signals(limit=1)] == [c["id"]]


def test_paused_agent_cannot_publish(tmp_path):
    kernel, first, _ = _kernel(tmp_path)
    kernel.agents.set_state(first["id"], "paused")
    with pytest.raises(AgentError):
        kernel.knowledge.publish(first["id"], "Should not publish", "No event should be written.")
    assert kernel.knowledge.list_signals() == []


@pytest.mark.parametrize("title", [None, "", "x" * 161, "bad\\x00title"])
def test_invalid_titles_are_rejected(tmp_path, title):
    kernel, first, _ = _kernel(tmp_path)
    with pytest.raises(KnowledgeError):
        kernel.knowledge.publish(first["id"], title, "A valid finding.")


@pytest.mark.parametrize("finding", [None, "", "x" * 5001, "bad\\x00finding"])
def test_invalid_findings_are_rejected(tmp_path, finding):
    kernel, first, _ = _kernel(tmp_path)
    with pytest.raises(KnowledgeError):
        kernel.knowledge.publish(first["id"], "A valid title", finding)


def test_evidence_topics_and_query_bounds_are_validated(tmp_path):
    kernel, first, _ = _kernel(tmp_path)
    with pytest.raises(KnowledgeError):
        kernel.knowledge.publish(first["id"], "Title", "Finding", evidence="not-a-list")
    with pytest.raises(KnowledgeError):
        kernel.knowledge.publish(first["id"], "Title", "Finding", evidence=["x" * 513])
    with pytest.raises(KnowledgeError):
        kernel.knowledge.publish(first["id"], "Title", "Finding", topics=["Bad Tag"])
    with pytest.raises(KnowledgeError):
        kernel.knowledge.publish(first["id"], "Title", "Finding", topics=["tag"] * 9)
    with pytest.raises(KnowledgeError):
        kernel.knowledge.list_signals(limit=0)
    with pytest.raises(KnowledgeError):
        kernel.knowledge.list_signals(limit=True)


def test_local_api_can_publish_and_retrieve_signals(tmp_path):
    kernel, first, _ = _kernel(tmp_path)
    home = HomeServer(kernel)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(home))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        payload = {
            "agent": first["id"],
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
            assert response.status == 201
            created = json.loads(response.read())["signal"]
        with urlopen(base + "/api/knowledge/signals?topic=research", timeout=5) as response:
            listed = json.loads(response.read())["signals"]
        assert listed[0]["id"] == created["id"]
        assert listed[0]["agent"] == first["id"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
