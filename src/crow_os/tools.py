"""Capability-gated tools with DNS-pinned outbound connections."""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from .capabilities import Broker

MAX_BYTES = 65_536
EXCERPT_CHARS = 4_000
TIMEOUT = 10.0

TOOLS = ["net.fetch", "net.resolve", "fs.list", "fs.read", "fs.write",
         "agent.spawn"]


class ToolError(Exception):
    """A tool was denied or its bounded operation failed."""


def _ip_blocked(ip_text: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_text.split("%", 1)[0])
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address):
        # Transition mechanisms can carry an otherwise forbidden IPv4
        # destination inside a globally-looking IPv6 address.
        embedded = ip.ipv4_mapped or ip.sixtofour
        if embedded is not None and not embedded.is_global:
            return True
        if ip.teredo is not None:
            client_ip, server_ip = ip.teredo
            if not client_ip.is_global or not server_ip.is_global:
                return True
        if ip in ipaddress.ip_network("64:ff9b::/96"):
            embedded_v4 = ipaddress.IPv4Address(int(ip) & 0xffffffff)
            if not embedded_v4.is_global:
                return True
        if ip in ipaddress.ip_network("64:ff9b:1::/48"):
            return True
    # is_global also rejects CGNAT (100.64/10), benchmarking, documentation,
    # private, loopback, link-local, multicast and reserved destinations.
    return not ip.is_global


def _resolve_checked(host: str, allow_private: bool) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ToolError(f"cannot resolve {host}: {exc}") from exc
    ips = sorted({info[4][0] for info in infos})
    if not ips:
        raise ToolError(f"cannot resolve {host}: no addresses")
    if not allow_private:
        blocked = [ip for ip in ips if _ip_blocked(ip)]
        if blocked:
            raise ToolError(
                f"{host} resolves to a non-public address ({blocked[0]}); refused")
    return ips


def _pinned_create_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT,
                              source_address=None, *, pinned_ips=None):
    """Connect to previously checked numeric IPs without resolving the host again."""
    host, port = address
    ips = list(pinned_ips or [])
    if not ips:
        raise ToolError("no pinned destination addresses")
    last_error = None
    for ip_text in ips:
        try:
            ip = ipaddress.ip_address(ip_text.split("%", 1)[0])
            family = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
            sock = socket.socket(family, socket.SOCK_STREAM)
            try:
                if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                    sock.settimeout(timeout)
                if source_address:
                    sock.bind(source_address)
                sockaddr = ((str(ip), port, 0, 0) if family == socket.AF_INET6
                            else (str(ip), port))
                sock.connect(sockaddr)
                return sock
            except Exception:
                sock.close()
                raise
        except OSError as exc:
            last_error = exc
    if last_error:
        raise last_error
    raise ToolError("no usable pinned destination address")


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, *args, pinned_ips, **kwargs):
        self._pinned_ips = tuple(pinned_ips)
        super().__init__(host, *args, **kwargs)

    def connect(self):
        self.sock = _pinned_create_connection(
            (self.host, self.port), self.timeout, self.source_address,
            pinned_ips=self._pinned_ips)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, *args, pinned_ips, **kwargs):
        self._pinned_ips = tuple(pinned_ips)
        super().__init__(host, *args, **kwargs)

    def connect(self):
        sock = _pinned_create_connection(
            (self.host, self.port), self.timeout, self.source_address,
            pinned_ips=self._pinned_ips)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except Exception:
            sock.close()
            raise


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, allow_private: bool):
        super().__init__()
        self.allow_private = allow_private

    def http_open(self, req):
        host = urlsplit(req.full_url).hostname
        if not host:
            raise ToolError("URL has no host")
        pinned = _resolve_checked(host, self.allow_private)
        return self.do_open(
            lambda h, **kw: _PinnedHTTPConnection(
                h, pinned_ips=pinned, **kw), req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, allow_private: bool):
        super().__init__()
        self.allow_private = allow_private

    def https_open(self, req):
        host = urlsplit(req.full_url).hostname
        if not host:
            raise ToolError("URL has no host")
        pinned = _resolve_checked(host, self.allow_private)
        return self.do_open(
            lambda h, **kw: _PinnedHTTPSConnection(
                h, pinned_ips=pinned, context=self._context, check_hostname=self._check_hostname,
                **kw), req)


class _GuardedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allow_private: bool):
        super().__init__()
        self._allow_private = allow_private

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ToolError("redirect target scheme or host is not allowed")
        _resolve_checked(parsed.hostname, self._allow_private)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class ToolRunner:
    """Executes network tools under a capability. One runner per run."""

    def __init__(self, broker: Broker, cap: dict[str, Any], *,
                 allow_private: bool = False, timeout: float = TIMEOUT):
        self.broker = broker
        self.cap = cap
        self.allow_private = allow_private
        self.timeout = timeout
        self.calls: list[dict[str, Any]] = []

    def resolve(self, host: str) -> dict[str, Any]:
        self.broker.authorize(self.cap, "TOOL", "net.resolve")
        ips = _resolve_checked(host, self.allow_private)
        result = {"tool": "net.resolve", "host": host, "ips": ips}
        self.calls.append(result)
        return result

    def fetch(self, url: str) -> dict[str, Any]:
        # Capability validation must happen before parsing or network activity.
        self.broker.authorize(self.cap, "TOOL", "net.fetch")
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https"):
            raise ToolError(f"scheme not allowed: {parsed.scheme or '(none)'}")
        if not parsed.hostname:
            raise ToolError("URL has no host")
        if parsed.username is not None or parsed.password is not None:
            raise ToolError("URL credentials are not allowed")

        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),  # a proxy must not bypass the pinned peer
            _GuardedRedirectHandler(self.allow_private),
            _PinnedHTTPHandler(self.allow_private),
            _PinnedHTTPSHandler(self.allow_private),
        )
        req = urllib.request.Request(
            url, headers={"User-Agent": "CrowOS/0.7 net.fetch"})
        try:
            with opener.open(req, timeout=self.timeout) as response:
                status = response.status
                chunks, total = [], 0
                while total <= MAX_BYTES:
                    chunk = response.read(min(8192, MAX_BYTES + 1 - total))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                final_url = response.geturl()
        except ToolError:
            raise
        except (urllib.error.URLError, OSError, ValueError, ssl.SSLError) as exc:
            raise ToolError(f"fetch failed for {parsed.hostname}: {exc}") from exc
        body = b"".join(chunks)[:MAX_BYTES]
        result = {
            "tool": "net.fetch", "host": parsed.hostname, "url": url,
            "final_url": final_url, "status": status,
            "bytes": total, "truncated": total > MAX_BYTES,
            "excerpt": body.decode("utf-8", "replace")[:EXCERPT_CHARS],
        }
        self.calls.append(result)
        return result


class FileTools:
    """Capability-gated access to the OS file system (CrowFS)."""

    def __init__(self, broker: Broker, cap: dict[str, Any], fs):
        self.broker = broker
        self.cap = cap
        self.fs = fs
        self.calls: list[dict[str, Any]] = []

    def list(self, vpath: str = "/") -> dict[str, Any]:
        self.broker.authorize(self.cap, "TOOL", "fs.list")
        result = {"tool": "fs.list", "path": vpath,
                  "entries": self.fs.list_dir(vpath)}
        self.calls.append({"tool": "fs.list", "path": vpath})
        return result

    def read(self, vpath: str) -> dict[str, Any]:
        self.broker.authorize(self.cap, "TOOL", "fs.read")
        content = self.fs.read_file(vpath)
        self.calls.append({"tool": "fs.read", "path": vpath,
                           "bytes": len(content.encode("utf-8"))})
        return {"tool": "fs.read", "path": vpath, "content": content}

    def write(self, vpath: str, content: str) -> dict:
        self.broker.authorize(self.cap, "TOOL", "fs.write")
        result = self.fs.write_file(vpath, content)
        record = {"tool": "fs.write", "path": result["path"],
                  "bytes": result["bytes"]}
        self.calls.append(record)
        return record
