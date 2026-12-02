"""Ollama client with local-host proxy bypass and fail-closed parsing."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit

DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = os.environ.get("CROW_OS_MODEL", "qwen2.5-coder:32b")
MODEL_FROM_ENV = "CROW_OS_MODEL" in os.environ


def _base_from_env(value: str | None) -> str:
    """Normalize Ollama's host, host:port, wildcard and URL forms."""
    raw = (value or "").strip().strip("\"'")
    if not raw:
        return DEFAULT_HOST
    if "://" not in raw:
        raw = "http://" + raw
    try:
        parts = urlsplit(raw)
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https") or not parts.hostname:
            return DEFAULT_HOST
        host = parts.hostname
        try:
            port = parts.port
        except ValueError:
            port = None
        if host in ("0.0.0.0", "::", "[::]"):
            host = "127.0.0.1"
        if port is None:
            port = 11434
        netloc = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        return urlunsplit((scheme, netloc, parts.path.rstrip("/"), "", ""))
    except (ValueError, TypeError):
        # Invalid host:port text falls back to the standard port rather than
        # being interpolated into a malformed URL.
        candidate = raw.removeprefix("http://").removeprefix("https://")
        host = candidate.split(":", 1)[0].strip("[]")
        if not host or any(ch.isspace() for ch in host):
            return DEFAULT_HOST
        if host in ("0.0.0.0", "::"):
            host = "127.0.0.1"
        return f"http://[{host}]:11434" if ":" in host else f"http://{host}:11434"


DEFAULT_BASE = _base_from_env(os.environ.get("OLLAMA_HOST"))


class LLMUnavailable(Exception):
    """Local model service is missing, malformed or unavailable."""


def is_loopback(base_url: str) -> bool:
    try:
        host = urlsplit(base_url).hostname
        if not host:
            return False
        if host.lower() == "localhost":
            return True
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except (ValueError, TypeError):
        return False


def same_model(left: str, right: str) -> bool:
    def normalized(name: str) -> str:
        return name.strip().lower().split("@", 1)[0]
    a, b = normalized(left), normalized(right)
    if a == b:
        return True
    return a.split(":", 1)[0] == b.split(":", 1)[0] and (
        a.endswith(":latest") or b.endswith(":latest")
    )


def pick_local_model(names: list[str], preferred: str | None = None) -> str | None:
    candidates = [
        name.strip() for name in names
        if isinstance(name, str) and name.strip()
        and not any(part in name.lower() for part in ("embed", "embedding"))
    ]
    if preferred:
        for name in candidates:
            if same_model(name, preferred):
                return name
    # Prefer the known coding family for a local agent OS, but do not require
    # that the large configured default be installed on the machine.
    for family in ("qwen2.5-coder", "qwen2.5", "qwen3-coder", "qwen3", "llama"):
        match = next((name for name in candidates if name.lower().split(":", 1)[0].startswith(family)), None)
        if match:
            return match
    return candidates[0] if candidates else None


def _opener(base_url: str):
    # Corporate HTTP(S)_PROXY variables commonly point at a proxy that cannot
    # reach a workstation's loopback Ollama. Local endpoints must be direct.
    return (urllib.request.build_opener(urllib.request.ProxyHandler({}))
            if is_loopback(base_url) else urllib.request.build_opener())


def _error_message(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read(16_384).decode("utf-8", "replace")
    except Exception:
        raw = str(exc)
    try:
        obj = json.loads(raw)
        message = obj.get("error") if isinstance(obj, dict) else None
        if isinstance(message, str) and message.strip():
            return message.strip()[:1000]
    except (ValueError, TypeError):
        pass
    return raw.strip()[:1000] or f"HTTP {exc.code}"


class OllamaClient:
    def __init__(self, base_url: str = DEFAULT_BASE, model: str = DEFAULT_MODEL,
                 timeout: float = 120.0):
        self.base_url = _base_from_env(base_url)
        self.model = model.strip() if isinstance(model, str) else DEFAULT_MODEL
        self.timeout = timeout
        self.calls = 0

    def _open(self, request: urllib.request.Request, timeout: float):
        return _opener(self.base_url).open(request, timeout=timeout)

    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        try:
            with self._open(req, self.timeout) as response:
                raw = response.read(1_048_577)
        except urllib.error.HTTPError as exc:
            raise LLMUnavailable(_error_message(exc)) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise LLMUnavailable(f"ollama unreachable at {self.base_url}: {exc}") from exc
        try:
            obj = json.loads(raw)
        except (ValueError, TypeError) as exc:
            raise LLMUnavailable("ollama returned malformed JSON") from exc
        if not isinstance(obj, dict):
            raise LLMUnavailable("ollama returned a non-object response")
        if isinstance(obj.get("error"), str) and obj["error"].strip():
            raise LLMUnavailable(obj["error"][:1000])
        return obj

    def health(self) -> dict:
        req = urllib.request.Request(self.base_url + "/api/tags")
        try:
            with self._open(req, 5.0) as response:
                raw = response.read(1_048_577)
        except urllib.error.HTTPError as exc:
            raise LLMUnavailable(_error_message(exc)) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise LLMUnavailable(f"ollama unreachable at {self.base_url}: {exc}") from exc
        try:
            tags = json.loads(raw)
        except (ValueError, TypeError) as exc:
            raise LLMUnavailable("ollama returned malformed model tags") from exc
        if not isinstance(tags, dict):
            raise LLMUnavailable("ollama returned malformed model tags")
        models = tags.get("models")
        if not isinstance(models, list):
            models = []
        names = []
        for item in models:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                name = item["name"].strip()
                if name and name not in names:
                    names.append(name)
        return {"ok": True, "model_present": any(same_model(n, self.model) for n in names),
                "models": names}

    def chat_stream(self, system: str, user: str, on_token=None) -> str:
        """Return the complete stream; malformed/error frames fail closed."""
        self.calls += 1
        req = urllib.request.Request(
            self.base_url + "/api/chat",
            data=json.dumps({
                "model": self.model, "stream": True,
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}],
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        parts: list[str] = []
        try:
            with self._open(req, self.timeout) as response:
                for line in response:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except (ValueError, TypeError) as exc:
                        raise LLMUnavailable("ollama returned malformed stream data") from exc
                    if not isinstance(obj, dict):
                        raise LLMUnavailable("ollama returned a non-object stream frame")
                    if isinstance(obj.get("error"), str) and obj["error"].strip():
                        raise LLMUnavailable(obj["error"][:1000])
                    message = obj.get("message") or {}
                    if not isinstance(message, dict):
                        raise LLMUnavailable("ollama returned a malformed message frame")
                    piece = message.get("content", "")
                    if piece is not None and not isinstance(piece, str):
                        raise LLMUnavailable("ollama returned a non-text token")
                    if piece:
                        parts.append(piece)
                        if on_token is not None:
                            on_token(piece)
                    if obj.get("done") is True:
                        break
        except urllib.error.HTTPError as exc:
            raise LLMUnavailable(_error_message(exc)) from None
        except LLMUnavailable:
            raise
        except (urllib.error.URLError, OSError, ValueError, AttributeError, TypeError) as exc:
            raise LLMUnavailable(f"ollama stream failed at {self.base_url}: {exc}") from exc
        content = "".join(parts)
        if not content.strip():
            raise LLMUnavailable("ollama returned an empty streamed response")
        return content

    def chat(self, system: str, user: str) -> str:
        self.calls += 1
        out = self._post("/api/chat", {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        })
        message = out.get("message") or {}
        if not isinstance(message, dict):
            raise LLMUnavailable("ollama returned a non-object message")
        content = message.get("content", "")
        if not isinstance(content, str) or not content.strip():
            raise LLMUnavailable(f"ollama returned a non-text response: {type(content).__name__}")
        return content


def resolve_model(explicit: str | None = None, base_url: str | None = None) -> str:
    """Choose an explicit/configured model, or discover an installed local model."""
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    if MODEL_FROM_ENV:
        return DEFAULT_MODEL
    client = OllamaClient(base_url=base_url or DEFAULT_BASE, model=DEFAULT_MODEL, timeout=5)
    try:
        info = client.health()
    except LLMUnavailable:
        return DEFAULT_MODEL
    return pick_local_model(info["models"], DEFAULT_MODEL) or DEFAULT_MODEL
