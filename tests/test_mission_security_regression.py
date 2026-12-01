"""Regression tests for legacy probe failures discovered during mission integration."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from crow_os.agents import AgentError
from crow_os.capabilities import Broker, CapabilityError
from crow_os.runtime import Kernel
from crow_os.tools import ToolError, _GuardedRedirectHandler


class MissionSecurityRegressions(unittest.TestCase):
    def test_foreign_broker_refuses_cap_without_creating_empty_state(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            rights = [{"method": "GET", "resource": "/test"}]
            issuer = Broker(b"test-only-key-material-0123456789", state_path=home / "issuer.json")
            token = issuer.issue("issuer", rights, rate_limit=1)
            issuer.authorize(token, "GET", "/test")
            foreign = Broker(b"test-only-key-material-0123456789", state_path=home / "foreign.json")
            with self.assertRaises(CapabilityError):
                foreign.authorize(token, "GET", "/test")
            self.assertFalse((home / "foreign.json").exists())
            own = foreign.issue("foreign", rights)
            foreign.authorize(own, "GET", "/test")

    def test_shared_brokers_preserve_revocations_and_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            a = Broker(b"test-only-key-material-0123456789", state_path=path)
            b = Broker(b"test-only-key-material-0123456789", state_path=path)
            rights = [{"method": "GET", "resource": "/test"}]
            token = a.issue("issuer", rights, rate_limit=1)
            b.authorize(token, "GET", "/test")
            with self.assertRaises(CapabilityError):
                a.authorize(token, "GET", "/test")
            second = a.issue("issuer", rights, rate_limit=3)
            b.revoke(second["id"])
            a.issue("issuer", rights)
            with self.assertRaises(CapabilityError):
                a.authorize(second, "GET", "/test")

    def test_private_redirect_refused_with_default_pins(self):
        handler = _GuardedRedirectHandler(allow_private=False)
        with self.assertRaises(ToolError):
            handler.redirect_request(object(), None, 302, "Found", {},
                                     "http://127.0.0.1:9/private")

    def test_connector_grant_requires_trusted_and_explicit_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            kernel = Kernel(Path(directory))
            kernel.agents.set_extra_tools_provider(lambda: ["connector.example.read"])
            with self.assertRaises(AgentError):
                kernel.agents.create("Implicit", "Read", tools=["connector.example.read"])
            with self.assertRaises(AgentError):
                kernel.agents.create("Untrusted", "Read", tools=["connector.example.write"],
                                     extra_tools=["connector.example.write"])
            agent = kernel.agents.create("Explicit", "Read", tools=["connector.example.read"],
                                         extra_tools=["connector.example.read"])
            self.assertEqual(kernel.agents.get(agent["id"])["tools"],
                             ["connector.example.read"])


if __name__ == "__main__":
    unittest.main()
