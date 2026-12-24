"""Crow-governed adapter for the external AVRONE runtime.

The endpoint and credential are operator configuration, never model input.
Redirects are refused so the admin token cannot be forwarded to another host.
"""
from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit


MAX_RESPONSE_BYTES = 2 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 900
MAX_TIMEOUT_SECONDS = 1800


class AvroneRuntimeError(RuntimeError):
    """A configured AVRONE runtime could not safely complete a request."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# Import only the standard-library parser here; DNS names such as
# host.docker.internal require an explicit private-network opt-in.
import ipaddress


class AvroneClient:
    def __init__(self, base_url: str | None = None,
                 admin_token: str | None = None,
                 timeout: int | None = None,
                 opener=None,
                 allow_insecure_http: bool | None = None):
        base_url = (base_url if base_url is not None else
                    os.environ.get("CROW_OS_AVRONE_URL", "")).strip()
        admin_token = (admin_token if admin_token is not None else
                       os.environ.get("CROW_OS_AVRONE_ADMIN_TOKEN", "")).strip()
        if not base_url:
            raise AvroneRuntimeError("CROW_OS_AVRONE_URL is not configured")
        if len(admin_token) < 16:
            raise AvroneRuntimeError(
                "CROW_OS_AVRONE_ADMIN_TOKEN must contain at least 16 characters")
        try:
            parts = urlsplit(base_url)
            host = parts.hostname
            _ = parts.port  # validates malformed/out-of-range ports
        except ValueError:
            raise AvroneRuntimeError("CROW_OS_AVRONE_URL is invalid") from None
        if (parts.scheme not in ("http", "https") or not host
                or parts.username is not None or parts.password is not None
                or parts.query or parts.fragment):
            raise AvroneRuntimeError(
                "CROW_OS_AVRONE_URL must be an http(s) base URL without credentials, query or fragment")
        if allow_insecure_http is None:
            allow_insecure_http = (
                os.environ.get("CROW_OS_AVRONE_ALLOW_INSECURE_HTTP", "").lower()
                in ("1", "true", "yes", "on"))
        if parts.scheme == "http" and not _loopback_host(host) and not allow_insecure_http:
            raise AvroneRuntimeError(
                "non-loopback HTTP requires CROW_OS_AVRONE_ALLOW_INSECURE_HTTP=true")
        if timeout is None:
            raw_timeout = os.environ.get(
                "CROW_OS_AVRONE_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS))
            try:
                timeout = int(raw_timeout)
            except (TypeError, ValueError):
                raise AvroneRuntimeError(
                    "CROW_OS_AVRONE_TIMEOUT_SECONDS must be an integer") from None
        if not 1 <= timeout <= MAX_TIMEOUT_SECONDS:
            raise AvroneRuntimeError(
                f"AVRONE timeout must be between 1 and {MAX_TIMEOUT_SECONDS} seconds")
        self.url = urlunsplit((
            parts.scheme, parts.netloc, parts.path.rstrip("/") + "/api/chat", "", ""))
        self._token = admin_token
        self.timeout = timeout
        self._opener = opener or urllib.request.build_opener(_NoRedirect())

    def chat(self, objective: str, mode: str = "squad") -> dict[str, str]:
        if not isinstance(objective, str) or not objective.strip():
            raise AvroneRuntimeError("objective must be a non-empty string")
        if len(objective) > 10_000:
            raise AvroneRuntimeError("objective exceeds Crow OS limit of 10000 characters")
        if mode not in ("squad", "deep"):
            raise AvroneRuntimeError("AVRONE mode must be squad or deep")
        payload = json.dumps(
            {"message": objective, "mode": mode},
            separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(
            self.url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-Admin-Token": self._token,
            },
            method="POST")
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                status = getattr(response, "status", 200)
                if status < 200 or status >= 300:
                    raise AvroneRuntimeError(f"AVRONE returned HTTP {status}")
                content_length = response.headers.get("Content-Length")
                if content_length:
                    try:
                        if int(content_length) > MAX_RESPONSE_BYTES:
                            raise AvroneRuntimeError("AVRONE response exceeds 2 MiB limit")
                    except ValueError:
                        raise AvroneRuntimeError("AVRONE returned invalid Content-Length") from None
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            # Redirects are intentionally not followed; never forward the
            # admin credential to a URL supplied by the remote server.
            raise AvroneRuntimeError(f"AVRONE returned HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", None)
            category = type(reason).__name__ if reason is not None else type(exc).__name__
            raise AvroneRuntimeError(f"AVRONE connection failed ({category})") from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise AvroneRuntimeError("AVRONE response exceeds 2 MiB limit")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise AvroneRuntimeError("AVRONE returned invalid JSON") from None
        if not isinstance(data, dict):
            raise AvroneRuntimeError("AVRONE response must be a JSON object")
        run_id, answer = data.get("run_id"), data.get("answer")
        if not isinstance(run_id, str) or not run_id.strip():
            raise AvroneRuntimeError("AVRONE response is missing run_id")
        if not isinstance(answer, str) or not answer.strip():
            raise AvroneRuntimeError("AVRONE response is missing a non-empty answer")
        return {"run_id": run_id.strip(), "answer": answer}
