"""Security and end-to-end tests for the Crow-governed AVRONE adapter."""
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crow_os.avrone_runtime import AvroneClient, AvroneRuntimeError, MAX_RESPONSE_BYTES
from crow_os.capabilities import CapabilityError
from crow_os.runtime import Kernel
from crow_os.server import HomeServer, make_handler


TOKEN = "crow-test-admin-token-not-real"


class FakeResponse:
    def __init__(self, body, status=200, headers=None):
        self.body = body
        self.status = status
        self.headers = Message()
        for key, value in (headers or {}).items():
            self.headers[key] = str(value)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit=-1):
        return self.body[:limit] if limit >= 0 else self.body


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.request = None
        self.timeout = None
        self.calls = 0

    def open(self, request, timeout):
        self.calls += 1
        self.request = request
        self.timeout = timeout
        if self.error:
            raise self.error
        return self.response


class AvroneAdapterTests(TestCase):
    def client(self, opener, **kwargs):
        return AvroneClient(
            "https://avrone.example.test/prefix/",
            TOKEN,
            timeout=17,
            opener=opener,
            **kwargs,
        )

    def test_request_uses_fixed_endpoint_and_admin_header(self):
        body = json.dumps({"run_id": "avr-123", "answer": "completed"}).encode()
        opener = FakeOpener(FakeResponse(body))
        client = self.client(opener)
        result = client.chat("Do the task", "deep")
        self.assertEqual(result, {"run_id": "avr-123", "answer": "completed"})
        self.assertEqual(opener.request.full_url, "https://avrone.example.test/prefix/api/chat")
        self.assertEqual(opener.request.get_header("X-admin-token"), TOKEN)
        self.assertEqual(opener.request.get_header("Content-type"), "application/json")
        self.assertEqual(
            json.loads(opener.request.data),
            {"message": "Do the task", "mode": "deep"},
        )
        self.assertEqual(opener.timeout, 17)

    def test_missing_endpoint_or_short_token_fails_closed(self):
        with self.assertRaisesRegex(AvroneRuntimeError, "URL is not configured"):
            AvroneClient("", TOKEN)
        with self.assertRaisesRegex(AvroneRuntimeError, "at least 16"):
            AvroneClient("https://avrone.example.test", "short-token")

    def test_non_loopback_http_requires_explicit_private_network_opt_in(self):
        with self.assertRaisesRegex(AvroneRuntimeError, "requires CROW_OS_AVRONE_ALLOW_INSECURE_HTTP"):
            AvroneClient("http://avrone.internal:8710", TOKEN, allow_insecure_http=False)
        client = AvroneClient(
            "http://avrone.internal:8710",
            TOKEN,
            opener=FakeOpener(FakeResponse(b'{"run_id":"x","answer":"ok"}')),
            allow_insecure_http=True,
        )
        self.assertTrue(client.url.startswith("http://avrone.internal:8710/"))

    def test_loopback_http_is_allowed_without_global_insecure_opt_in(self):
        client = AvroneClient(
            "http://127.0.0.1:8710",
            TOKEN,
            opener=FakeOpener(FakeResponse(b'{"run_id":"x","answer":"ok"}')),
            allow_insecure_http=False,
        )
        self.assertEqual(client.chat("hello")["run_id"], "x")

    def test_endpoint_rejects_credentials_query_fragment_and_bad_scheme(self):
        for url in (
            "ftp://avrone.example.test",
            "https://user:pass@avrone.example.test",
            "https://avrone.example.test?secret=1",
            "https://avrone.example.test#fragment",
        ):
            with self.subTest(url=url):
                with self.assertRaises(AvroneRuntimeError):
                    AvroneClient(url, TOKEN)

    def test_timeout_must_be_a_bounded_integer(self):
        with self.assertRaisesRegex(AvroneRuntimeError, "between 1 and"):
            AvroneClient("https://avrone.example.test", TOKEN, timeout=0)
        with self.assertRaisesRegex(AvroneRuntimeError, "between 1 and"):
            AvroneClient("https://avrone.example.test", TOKEN, timeout=1801)

    def test_redirect_is_not_followed(self):
        headers = Message()
        err = urllib.error.HTTPError(
            "https://avrone.example.test/api/chat", 302, "Found",
            headers, None)
        opener = FakeOpener(error=err)
        client = self.client(opener)
        with self.assertRaisesRegex(AvroneRuntimeError, "HTTP 302"):
            client.chat("do not redirect")
        self.assertEqual(opener.calls, 1)

    def test_oversized_response_is_rejected_before_read(self):
        opener = FakeOpener(FakeResponse(
            b"{}", headers={"Content-Length": MAX_RESPONSE_BYTES + 1}))
        with self.assertRaisesRegex(AvroneRuntimeError, "exceeds 2 MiB"):
            self.client(opener).chat("bounded")

    def test_invalid_json_and_invalid_contract_are_rejected(self):
        for body in (b"not-json", b"[]", b'{"run_id":"missing-answer"}',
                     b'{"run_id":"","answer":"empty id"}',
                     b'{"run_id":"x","answer":""}'):
            with self.subTest(body=body):
                opener = FakeOpener(FakeResponse(body))
                with self.assertRaises(AvroneRuntimeError):
                    self.client(opener).chat("check result")

    def test_client_bounds_objective_and_mode(self):
        client = self.client(FakeOpener(FakeResponse(b'{"run_id":"x","answer":"ok"}')))
        with self.assertRaisesRegex(AvroneRuntimeError, "non-empty"):
            client.chat("  ")
        with self.assertRaisesRegex(AvroneRuntimeError, "10000"):
            client.chat("x" * 10_001)
        with self.assertRaisesRegex(AvroneRuntimeError, "squad or deep"):
            client.chat("objective", "unbounded")


class FakeRuntime:
    def __init__(self, result=None, error=None, before_call=None):
        self.result = result or {"run_id": "remote-1", "answer": "AVRONE result"}
        self.error = error
        self.before_call = before_call
        self.calls = []

    def chat(self, objective, mode):
        self.calls.append((objective, mode))
        if self.before_call:
            self.before_call()
        if self.error:
            raise self.error
        return self.result


class KernelBridgeTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kernel = Kernel(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_kernel_authorizes_before_remote_call_and_seals_signed_receipt(self):
        def assert_authorized_first():
            kinds = [e["kind"] for e in self.kernel.ledger.read()]
            self.assertIn("runtime.dispatch.authorized", kinds)

        remote = FakeRuntime(before_call=assert_authorized_first)
        job = self.kernel.run_avrone(
            "Review the release", "deep", client=remote)
        self.assertEqual(remote.calls, [("Review the release", "deep")])
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["chain"], ["avrone", "governance"])
        self.assertEqual(
            self.kernel.outputs[job["job_id"]]["remote_run_id"], "remote-1")
        self.assertEqual(
            self.kernel.outputs[job["job_id"]]["artifact"], "AVRONE result")
        kinds = [e["kind"] for e in self.kernel.ledger.read()]
        self.assertIn("runtime.dispatch.authorized", kinds)
        self.assertIn("runtime.dispatch.completed", kinds)
        self.assertEqual(kinds.count("job.step"), 2)
        receipt = next(e for e in self.kernel.ledger.read()
                       if e["kind"] == "runtime.dispatch.completed")
        self.assertEqual(
            receipt["raw"]["answer_sha256"],
            hashlib.sha256(b"AVRONE result").hexdigest())
        self.assertNotIn("token", json.dumps(receipt).lower())
        self.assertTrue(self.kernel.ledger.verify()["ok"])

    def test_broker_denial_never_calls_external_runtime(self):
        remote = FakeRuntime()
        def deny(*_args, **_kwargs):
            raise CapabilityError("deliberate test denial")
        self.kernel.broker.authorize = deny
        job = self.kernel.run_avrone("Do not dispatch", client=remote)
        self.assertEqual(remote.calls, [])
        self.assertEqual(job["status"], "failed")
        kinds = [e["kind"] for e in self.kernel.ledger.read()]
        self.assertIn("runtime.dispatch.denied", kinds)
        self.assertNotIn("runtime.dispatch.authorized", kinds)
        self.assertTrue(self.kernel.ledger.verify()["ok"])

    def test_remote_failure_fails_workflow_and_is_attested(self):
        remote = FakeRuntime(error=AvroneRuntimeError("remote unavailable"))
        job = self.kernel.run_avrone("Run task", client=remote)
        self.assertEqual(job["status"], "failed")
        kinds = [e["kind"] for e in self.kernel.ledger.read()]
        self.assertIn("runtime.dispatch.authorized", kinds)
        self.assertIn("runtime.dispatch.failed", kinds)
        self.assertTrue(self.kernel.ledger.verify()["ok"])

    def test_malformed_remote_result_is_not_accepted(self):
        remote = FakeRuntime(result={"run_id": "remote-2", "answer": ""})
        job = self.kernel.run_avrone("Run task", client=remote)
        self.assertEqual(job["status"], "failed")
        self.assertNotIn("artifact", self.kernel.outputs.get(job["job_id"], {}))

    def test_rejects_bad_mode_and_wrong_workflow_chain_before_remote_call(self):
        remote = FakeRuntime()
        with self.assertRaises(ValueError):
            self.kernel.run_avrone("Run", "admin", client=remote)
        job_id = self.kernel.workflow.create_job(
            "Wrong chain", chain=["debugger", "governance"])
        with self.assertRaisesRegex(Exception, "fresh"):
            self.kernel.run_avrone("Wrong chain", job_id=job_id, client=remote)
        self.assertEqual(remote.calls, [])


class CrowServerBridgeTests(TestCase):
    def test_http_run_routes_through_capability_gate_and_signed_ledger(self):
        observed = {"token": None, "payload": None}

        class AVRONEHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                observed["token"] = self.headers.get("X-Admin-Token")
                observed["payload"] = json.loads(self.rfile.read(length))
                body = json.dumps({
                    "run_id": "remote-http-42",
                    "answer": "Remote answer from the AVRONE fixture",
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        remote_server = ThreadingHTTPServer(("127.0.0.1", 0), AVRONEHandler)
        remote_thread = threading.Thread(
            target=remote_server.serve_forever, daemon=True)
        remote_thread.start()
        old_env = {
            key: os.environ.get(key)
            for key in (
                "CROW_OS_AVRONE_URL",
                "CROW_OS_AVRONE_ADMIN_TOKEN",
                "CROW_OS_AVRONE_TIMEOUT_SECONDS",
            )
        }
        crow_httpd = None
        crow_thread = None
        try:
            os.environ["CROW_OS_AVRONE_URL"] = (
                f"http://127.0.0.1:{remote_server.server_address[1]}")
            os.environ["CROW_OS_AVRONE_ADMIN_TOKEN"] = TOKEN
            os.environ["CROW_OS_AVRONE_TIMEOUT_SECONDS"] = "5"

            kernel = Kernel(Path(tempfile.mkdtemp()))
            home = HomeServer(kernel)
            crow_httpd = ThreadingHTTPServer(
                ("127.0.0.1", 0), make_handler(home))
            crow_thread = threading.Thread(
                target=crow_httpd.serve_forever, daemon=True)
            crow_thread.start()
            url = f"http://127.0.0.1:{crow_httpd.server_address[1]}/api/run"
            request = urllib.request.Request(
                url,
                data=json.dumps({
                    "objective": "Inspect deployment",
                    "mode": "avrone",
                    "avrone_mode": "deep",
                }).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                accepted = json.loads(response.read())
            self.assertEqual(response.status, 202)
            job_id = accepted["job"]["job_id"]
            for thread in home._threads:
                thread.join(timeout=8)
            detail = home.job_detail(job_id)
            self.assertEqual(detail["job"]["status"], "completed")
            self.assertEqual(detail["job"]["chain"], ["avrone", "governance"])
            self.assertEqual(observed["token"], TOKEN)
            self.assertEqual(
                observed["payload"],
                {"message": "Inspect deployment", "mode": "deep"})
            self.assertEqual(
                detail["outputs"]["artifact"],
                "Remote answer from the AVRONE fixture")
            self.assertTrue(kernel.ledger.verify()["ok"])
            kinds = [e["kind"] for e in kernel.ledger.read()]
            self.assertIn("runtime.dispatch.authorized", kinds)
            self.assertIn("runtime.dispatch.completed", kinds)
        finally:
            if crow_httpd:
                crow_httpd.shutdown()
                if crow_thread is not None:
                    crow_thread.join(timeout=5)
                crow_httpd.server_close()
            remote_server.shutdown()
            remote_thread.join(timeout=5)
            remote_server.server_close()
            for key, value in old_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


if __name__ == "__main__":
    main()
