"""Mission registry, capability attenuation and observation regressions."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from crow_os.runtime import Kernel
from crow_os.missions import MissionError
from crow_os.ledger import LedgerError


class MissionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.k = Kernel(Path(self.tmp.name))
        self.a = self.k.agents.create("Scout", "Research", tools=["agent.spawn"])
        self.b = self.k.agents.create("Builder", "Build", tools=["agent.spawn", "fs.read"])
        self.ids = [self.a["id"], self.b["id"]]

    def test_save_and_reopen(self):
        s = self.k.missions.create("FORGE", self.ids)
        self.assertEqual(Kernel(Path(self.tmp.name)).missions.list(), [s])

    def test_bad_members_have_no_side_effect(self):
        before = self.k.ledger.read()
        for ids in ([], self.ids * 5, [self.ids[0]] * 2, ["../scout"], [None], ["missing"]):
            with self.subTest(ids=ids), self.assertRaises(MissionError):
                self.k.missions.create("Invalid", ids)
        self.assertEqual(self.k.ledger.read(), before)

    def test_recreated_member_is_not_silently_substituted(self):
        s = self.k.missions.create("FORGE", self.ids)
        self.k.agents.delete(self.ids[0])
        self.k.agents.create("Scout", "new instructions")
        before = self.k.ledger.read()
        with self.assertRaises(MissionError):
            self.k.missions.prepare(s["id"], "run")
        self.assertEqual(self.k.ledger.read(), before)

    def test_mission_timeline_excludes_unrelated_jobs_and_tool_payloads(self):
        s = self.k.missions.create("FORGE", self.ids)
        parent, captured = self.k.missions.prepare(s["id"], "mission")
        child = self.k.workflow.create_job("private prompt", chain=[self.ids[0], "governance"])
        unrelated = self.k.workflow.create_job("other mission")
        self.k.ledger.append("crow-os/kernel", "fleet.member", {
            "parent_job_id": parent, "child_job_id": child, "agent": self.ids[0]})
        grandchild = self.k.workflow.create_job("private child prompt", chain=[self.ids[1], "governance"])
        self.k.ledger.append("crow-os/kernel", "agent.spawned", {
            "parent_job_id": child, "child_job_id": grandchild, "agent": self.ids[1]})
        self.k.ledger.append("crow-os/tools", "tool.invoked", {
            "job_id": child, "tool": "fs.read", "result": "private output"})
        self.k.workflow.report(child, self.ids[0], False, "private error")
        view = self.k.missions.observe(parent)
        self.assertEqual({n["id"] for n in view["nodes"]}, {parent, child, grandchild})
        self.assertEqual(len(view["edges"]), 2)
        self.assertNotIn(unrelated, json.dumps(view))
        for secret in ("private prompt", "private output", "private error"):
            self.assertNotIn(secret, json.dumps(view))
        self.assertEqual(next(n["status"] for n in view["nodes"] if n["id"] == child), "failed")
        self.assertTrue(view["ledger_verified"])

    def test_ledger_tamper_refuses_observatory(self):
        s = self.k.missions.create("FORGE", self.ids)
        self.k.ledger.path.write_text(self.k.ledger.path.read_text().replace("FORGE", "FAKE"))
        with self.assertRaises(LedgerError):
            self.k.missions.list()

    def test_captured_fleet_and_no_tools(self):
        s = self.k.missions.create("FORGE", self.ids)
        parent, captured = self.k.missions.prepare(s["id"], "mission", False)
        self.k.agents.delete(self.ids[0])
        def run(objective, aid, **kw):
            self.assertFalse(kw["tools_enabled"])
            self.assertEqual(kw["agent"], captured[aid])
            j = kw["job_id"]
            self.k.workflow.report(j, aid, True)
            return self.k.workflow.report(j, "governance", True)
        with mock.patch.object(self.k, "run_agent", side_effect=run):
            result = self.k.fleet_run("mission", self.ids, job_id=parent,
                                      captured_agents=captured, tools_enabled=False)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.k.missions.observe(parent)["status"], "completed")

    def test_delegated_agent_cannot_gain_parent_ungranted_tools(self):
        parent = self.k.workflow.create_job("parent", chain=[self.ids[0], "governance"])
        with mock.patch.object(self.k, "run_agent", return_value={"status": "completed"}) as run:
            self.k.spawn_subagent(parent, self.ids[1], "child",
                                  delegated_tools=frozenset(self.a["tools"]))
            self.assertEqual(run.call_args.kwargs["agent"]["tools"], ["agent.spawn"])
        self.assertEqual(self.k.agents.get(self.ids[1])["tools"], ["agent.spawn", "fs.read"])
        e = self.k.ledger.read()[-1]
        self.assertEqual(e["raw"]["granted_tools"], ["agent.spawn"])

    def test_actual_agent_delegation_cannot_read_child_only_file_grant(self):
        # The objective parser delegates a nested file directive. With the
        # old spawner the child would execute its own broader fs.read grant.
        task = f"delegate to {self.ids[1]}: fs read: /system/VERSION"
        with mock.patch("crow_os.llm.OllamaClient.chat_stream", return_value="result"), \
                mock.patch("crow_os.tools.FileTools.read") as read:
            result = self.k.run_agent(task, self.ids[0])
        self.assertEqual(result["status"], "completed")
        read.assert_not_called()
        spawns = [e for e in self.k.ledger.read() if e["kind"] == "agent.spawned"]
        self.assertEqual(len(spawns), 1)
        self.assertEqual(spawns[0]["raw"]["granted_tools"], ["agent.spawn"])

    def test_local_http_create_dispatch_and_observe(self):
        import threading
        import urllib.request
        import urllib.error
        from http.server import ThreadingHTTPServer
        from crow_os.server import HomeServer, make_handler
        home = HomeServer(self.k)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(home))
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def call(path, payload=None):
            req = urllib.request.Request(base + path,
                data=None if payload is None else json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"})
            with opener.open(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        code, saved = call("/api/swarms", {"name": "ORACLE", "agents": self.ids})
        self.assertEqual(code, 201)
        sid = saved["swarm"]["id"]
        with self.assertRaises(urllib.error.HTTPError) as refused:
            call(f"/api/swarms/{sid}/dispatch", {"objective": ""})
        self.assertEqual(refused.exception.code, 400)
        def member(obj, aid, **kw):
            j = kw["job_id"]
            self.k.workflow.report(j, aid, True)
            return self.k.workflow.report(j, "governance", True)
        with mock.patch.object(self.k, "run_agent", side_effect=member):
            code, dispatched = call(f"/api/swarms/{sid}/dispatch", {"objective": "mission"})
            self.assertEqual(code, 202)
            for thread in home._threads:
                thread.join(5)
                self.assertFalse(thread.is_alive())
        _, view = call("/api/missions/" + dispatched["job_id"])
        self.assertEqual(view["status"], "completed")
        self.assertEqual(len(view["nodes"]), 3)


if __name__ == "__main__":
    unittest.main()
