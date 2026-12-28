from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener, urlopen

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crow_os.runtime import Kernel
from crow_os.server import HomeServer, make_handler
from http.server import ThreadingHTTPServer


class InlineScriptParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.scripts = []
        self.inside = False
        self.external = False
        self.current = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "script":
            self.inside = True
            self.external = any(name.lower() == "src" for name, _ in attrs)
            self.current = []

    def handle_data(self, data):
        if self.inside and not self.external:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self.inside:
            if not self.external:
                self.scripts.append("".join(self.current))
            self.inside = False
            self.external = False
            self.current = []


class AgentProfileApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.kernel = Kernel(Path(cls.temp.name))
        cls.home = HomeServer(cls.kernel)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.home))
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.client = build_opener(ProxyHandler({}))

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.thread.join(timeout=5)
        cls.httpd.server_close()
        cls.temp.cleanup()

    def setUp(self):
        self.agent = self.kernel.agents.create(
            "Profile Test Agent", "Read information for its profile.")
        self.kernel.agent_memory_append(
            self.agent["id"], "- A durable profile memory note.\\n")
        self.job_id = self.kernel.workflow.create_job(
            "Review the profile memory and produce a summary.",
            chain=[self.agent["id"], "governance"],
        )
        self.kernel.workflow.report(self.job_id, self.agent["id"], True,
                                    "agent output recorded")
        self.kernel.workflow.report(self.job_id, "governance", True,
                                    "ledger ok=True")

    def get(self, path):
        with self.client.open(self.base + path, timeout=5) as response:
            return response.status, response.headers.get("Content-Type", ""), response.read()

    def test_agent_memory_endpoint_returns_saved_read_only_content(self):
        status, content_type, body = self.get(
            f"/api/agents/{self.agent['id']}/memory")
        payload = json.loads(body)
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        self.assertEqual(payload["agent"], self.agent["id"])
        self.assertIn("A durable profile memory note.", payload["memory"])

    def test_jobs_and_transcript_endpoints_return_only_the_requested_run(self):
        status, _, body = self.get("/api/jobs")
        jobs = json.loads(body)["jobs"]
        self.assertEqual(status, 200)
        self.assertTrue(any(job["job_id"] == self.job_id for job in jobs))

        status, content_type, transcript = self.get(
            f"/api/jobs/{self.job_id}/transcript")
        rendered = transcript.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("text/markdown", content_type)
        self.assertIn("Review the profile memory", rendered)
        self.assertIn(self.agent["id"], rendered)
        self.assertIn("completed", rendered)

    def test_unknown_agent_memory_and_transcript_are_not_found(self):
        for path in (
            "/api/agents/does-not-exist/memory",
            "/api/jobs/does-not-exist/transcript",
        ):
            with self.subTest(path=path):
                with self.assertRaises(HTTPError) as caught:
                    self.get(path)
                self.assertEqual(caught.exception.code, 404)

    def test_profile_html_uses_explicit_overview_memory_and_activity_tabs(self):
        home = Path(__file__).resolve().parents[1] / "src" / "crow_os" / "home.html"
        html = home.read_text(encoding="utf-8")
        self.assertIn('id="pf-tab-overview"', html)
        self.assertIn('id="pf-tab-memory"', html)
        self.assertIn('id="pf-tab-activity"', html)
        self.assertIn('/memory', html)
        self.assertIn('/transcript', html)
        self.assertIn('id="pf-transcript-text"', html)

    def test_inline_home_scripts_pass_node_syntax_check(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is unavailable; inline script check is optional locally")
        home = Path(__file__).resolve().parents[1] / "src" / "crow_os" / "home.html"
        parser = InlineScriptParser()
        parser.feed(home.read_text(encoding="utf-8"))
        scripts = [script for script in parser.scripts if script.strip()]
        self.assertTrue(scripts, "home.html should contain an inline application script")
        for index, script in enumerate(scripts, start=1):
            with self.subTest(script=index):
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".js", encoding="utf-8", delete=False
                ) as temp:
                    temp.write(script)
                    path = Path(temp.name)
                try:
                    result = subprocess.run(
                        [node, "--check", str(path)], capture_output=True,
                        text=True, timeout=15, check=False)
                    self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
                finally:
                    path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
