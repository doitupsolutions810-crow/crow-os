"""Found while driving a live Crow OS server on local Ollama: hostile agent
definitions and non-object JSON bodies crashed handler threads (the client got a
dropped connection, never a 400), and a run's agent id could name any .json in
the user file system."""
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crow_os.agents import AgentError  # noqa: E402
from crow_os.runtime import Kernel  # noqa: E402

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class AgentValidation(unittest.TestCase):
    def setUp(self):
        self.k = Kernel(Path(tempfile.mkdtemp()))
        self.reg = self.k.agents

    def bad(self, **kw):
        base = {"name": "x", "instructions": "y"}
        base.update(kw)
        with self.assertRaises(AgentError):
            self.reg.create(base.pop("name"), base.pop("instructions"), **base)

    def test_user_can_create_named_agent_with_instructions(self):
        a = self.reg.create("Edge Hunter", "Hunt edge cases.\nThen report.",
                            tools=["net.fetch", "net.resolve"])
        self.assertEqual((a["id"], a["name"]), ("edge-hunter", "Edge Hunter"))
        self.assertEqual(self.reg.get("edge-hunter")["instructions"], "Hunt edge cases.\nThen report.")

    def test_avatar_must_be_object(self):
        self.bad(avatar="red")
        self.bad(avatar=[1])

    def test_original_crow_avatar_vocabulary_and_legacy_aliases(self):
        modern = self.reg.create(
            "Glyph Atlas", "Use a geometric mark.",
            avatar={"shape": "lattice", "color": "jade"},
        )
        self.assertEqual(modern["avatar"], {"shape": "lattice", "color": "jade"})

        # New API requests using an older client are normalized at creation time.
        legacy_input = self.reg.create(
            "Legacy Glyph Input", "Keep this client compatible.",
            avatar={"shape": "blob", "color": "orange"},
        )
        self.assertEqual(legacy_input["avatar"], {"shape": "nucleus", "color": "amber"})

    def test_legacy_saved_avatar_is_normalized_on_read_without_rewriting_profile(self):
        profile_path = "/system/agents/legacy-agent.json"
        original = {
            "id": "legacy-agent",
            "name": "Legacy Agent",
            "instructions": "Existing profiles remain intact.",
            "model": None,
            "tools": [],
            "avatar": {"shape": "star", "color": "teal"},
            "created": 123.0,
        }
        raw = json.dumps(original, indent=2)
        self.k.fs.write_file(profile_path, raw)

        loaded = self.reg.get("legacy-agent")
        self.assertEqual(loaded["avatar"], {"shape": "crest", "color": "aqua"})
        self.assertEqual(self.k.fs.read_file(profile_path), raw)

    def test_agent_manifest_v1_schema_accepts_current_and_legacy_avatar_ids(self):
        schema_path = Path(__file__).resolve().parents[1] / "schemas" / "agent-manifest-v1.schema.json"
        schema = json.loads(schema_path.read_text())
        avatar = schema["properties"]["avatar"]["properties"]
        shapes = set(avatar["shape"]["enum"])
        colors = set(avatar["color"]["enum"])
        self.assertTrue({"orbit", "lattice", "nucleus"}.issubset(shapes))
        self.assertTrue({"blob", "round", "star"}.issubset(shapes))
        self.assertTrue({"frost", "cobalt", "graphite"}.issubset(colors))
        self.assertTrue({"white", "orange", "blue"}.issubset(colors))

    def test_unknown_avatar_values_are_refused_but_missing_values_use_crow_default(self):
        modern = self.reg.create("Default Glyph", "Use the Crow default.", avatar={})
        self.assertEqual(modern["avatar"], {"shape": "orbit", "color": "cobalt"})
        self.bad(avatar={"shape": "not-a-crow-glyph"})
        self.bad(avatar={"color": "neon"})

    def test_model_must_be_a_model_name(self):
        self.bad(model=5)
        self.bad(model="qwen\x00")
        self.bad(model="a b")
        self.assertEqual(self.reg.create("m", "y", model="qwen2.5:3b")["model"], "qwen2.5:3b")

    def test_tools_must_be_list(self):
        self.bad(tools={"net.fetch": 1})
        self.bad(tools="net.fetch")

    def test_control_chars_rejected(self):
        self.bad(name="a\x00b")
        self.bad(instructions="ok\x1b[31m")

    def test_agent_id_cannot_escape_agents_dir(self):
        self.k.fs.write_file("/home/notes.json", json.dumps({"name": "evil", "instructions": "x"}))
        for bad in ("../../home/notes", "..", "", None, ["x"], "A", "x/y"):
            with self.assertRaises(AgentError):
                self.reg.get(bad)
            with self.assertRaises(AgentError):
                self.reg.delete(bad)
        self.assertTrue(self.k.fs.exists("/home/notes.json"))

    def test_agent_manifest_v1_and_lifecycle_pause_resume(self):
        agent = self.reg.create("Lifecycle Agent", "Execute governed tasks.")
        self.assertEqual(agent["manifest_version"], 1)
        self.assertEqual(agent["state"], "active")
        self.assertEqual(agent["version"], 1)
        self.assertEqual(agent["updated"], agent["created"])
        self.assertEqual(self.reg.get_for_execution(agent["id"])["id"], agent["id"])

        paused = self.k.set_agent_state(agent["id"], "paused")
        self.assertEqual(paused["state"], "paused")
        self.assertEqual(paused["version"], 2)
        same = self.k.set_agent_state(agent["id"], "paused")
        self.assertEqual(same["version"], 2)
        with self.assertRaisesRegex(AgentError, "paused"):
            self.reg.get_for_execution(agent["id"])

        resumed = self.k.set_agent_state(agent["id"], "active")
        self.assertEqual(resumed["state"], "active")
        self.assertEqual(resumed["version"], 3)
        self.assertGreaterEqual(resumed["updated"], paused["updated"])
        self.assertTrue(self.k.ledger.verify()["ok"])
        self.assertEqual(
            [e["kind"] for e in self.k.ledger.read() if e["kind"] == "agent.lifecycle.changed"],
            ["agent.lifecycle.changed", "agent.lifecycle.changed"],
        )

    def test_invalid_agent_lifecycle_state_is_refused(self):
        agent = self.reg.create("State Guard", "No invalid states.")
        with self.assertRaises(AgentError):
            self.reg.set_state(agent["id"], "retired")
        self.k.fs.write_file("/system/agents/bad-version.json", json.dumps({
            "id": "bad-version", "name": "Bad Version", "instructions": "x",
            "manifest_version": True, "tools": [],
        }))
        with self.assertRaises(AgentError):
            self.reg.get("bad-version")
        with self.assertRaises(AgentError):
            self.reg.set_state("../outside", "paused")
        self.assertEqual(self.reg.get(agent["id"])["state"], "active")

    def test_legacy_agent_definition_defaults_to_active_manifest_v1(self):
        self.k.fs.write_file("/system/agents/legacy-agent.json", json.dumps({
            "id": "legacy-agent", "name": "Legacy Agent",
            "instructions": "Existing saved agents must remain usable.",
            "model": None, "tools": [], "created": 123.0,
        }))
        legacy = self.reg.get_for_execution("legacy-agent")
        self.assertEqual(legacy["manifest_version"], 1)
        self.assertEqual(legacy["state"], "active")
        self.assertEqual(legacy["version"], 1)
        self.assertEqual(legacy["created"], 123.0)

    def test_run_agent_refuses_paused_agent_before_starting_job(self):
        agent = self.reg.create("Paused Runner", "Should never execute.")
        self.k.set_agent_state(agent["id"], "paused")
        with self.assertRaisesRegex(AgentError, "paused"):
            self.k.run_agent("Do work", agent["id"])
        self.assertEqual(self.k.workflow.jobs(), [])

    def test_list_survives_hand_edited_definitions(self):
        self.reg.create("ok", "fine")
        self.k.fs.write_file("/system/agents/nocreated.json", json.dumps({"id": "nocreated", "name": "n", "instructions": "i"}))
        self.k.fs.write_file("/system/agents/listy.json", "[1, 2]")
        names = [a["name"] for a in self.reg.list()]
        self.assertIn("ok", names)
        self.assertIn("n", names)


class NonObjectBodies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer
        from crow_os.server import HomeServer, make_handler
        cls.home = HomeServer(Kernel(Path(tempfile.mkdtemp())))
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.home))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def post(self, path, raw):
        r = urllib.request.Request(self.base + path, data=raw, method="POST",
                                   headers={"Content-Type": "application/json"})
        try:
            with OPENER.open(r, timeout=10) as resp:
                return resp.status
        except urllib.error.HTTPError as e:
            return e.code
        except Exception as e:  # dropped connection = crashed handler
            return repr(e)

    def test_every_post_route_400s_on_non_object(self):
        for path in ("/api/run", "/api/agents", "/api/spawn", "/api/devices", "/api/plugins"):
            for raw in (b"[1,2]", b'"s"', b"null", b"7"):
                self.assertEqual(self.post(path, raw), 400, (path, raw))

    def test_agent_lifecycle_api_pauses_without_deleting_agent(self):
        agent = self.home.kernel.agents.create("API Lifecycle", "Keep my identity.")
        status = self.post(
            f"/api/agents/{agent['id']}/lifecycle",
            json.dumps({"state": "paused"}).encode())
        self.assertEqual(status, 200)
        stored = self.home.kernel.agents.get(agent["id"])
        self.assertEqual(stored["state"], "paused")
        self.assertTrue(self.home.kernel.fs.exists(f"/system/agents/{agent['id']}.json"))

    def test_agent_bad_avatar_is_400_not_crash(self):
        self.assertEqual(self.post("/api/agents", json.dumps(
            {"name": "x", "instructions": "y", "avatar": "red"}).encode()), 400)


if __name__ == "__main__":
    unittest.main()
