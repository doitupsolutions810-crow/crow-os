"""Custom, capability-limited agents stored inside CrowFS."""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from .fs import CrowFS, FSError
from .tools import TOOLS

AGENTS_DIR = "/system/agents"
MAX_NAME = 60
MAX_INSTRUCTIONS = 4000
MAX_MODEL = 128
RESERVED = {"debugger", "coder", "tester", "governance", "kernel", "squad"}
AGENT_ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$\Z")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/+-]{0,127}$\Z")

AVATAR_SHAPES = ["blob", "round", "square", "tall", "wide", "drop",
                 "diamond", "ring", "pill", "star", "hex", "wave", "egg"]
AVATAR_COLORS = {"white": "#f5f5f5", "brown": "#8d6e63", "red": "#ef5350",
                 "orange": "#ff7a1a", "yellow": "#ffd54f", "green": "#66bb6a",
                 "teal": "#26a69a", "blue": "#42a5f5", "purple": "#ab47bc",
                 "pink": "#ec4079", "gray": "#9e9e9e"}
DEFAULT_AVATAR = {"shape": "blob", "color": "orange"}


class AgentError(Exception):
    """Agent definition is invalid or cannot be accessed safely."""


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "agent"


def _control_char(value: str, *, allow_newline: bool = False) -> bool:
    allowed = {"\n", "\t"} if allow_newline else set()
    return any((ord(ch) < 32 or 127 <= ord(ch) <= 159) and ch not in allowed
               for ch in value)


class AgentRegistry:
    def __init__(self, fs: CrowFS):
        self.fs = fs
        # Keep get/create/delete atomic with federation and sub-agent validation.
        self.lock = threading.RLock()
        self.fs.mkdir(AGENTS_DIR)

    def create(self, name: str, instructions: str,
               model: str | None = None,
               tools: list[str] | None = None,
               avatar: dict[str, str] | None = None,
               extra_tools: list[str] | None = None) -> dict[str, Any]:
        if not isinstance(name, str) or not name.strip():
            raise AgentError("agent name is required")
        name = name.strip()
        if len(name) > MAX_NAME:
            raise AgentError(f"name too long (max {MAX_NAME} chars)")
        if _control_char(name):
            raise AgentError("agent name contains control characters")
        if not isinstance(instructions, str) or not instructions.strip():
            raise AgentError("custom instructions are required")
        instructions = instructions.strip()
        if len(instructions) > MAX_INSTRUCTIONS:
            raise AgentError(f"instructions too long (max {MAX_INSTRUCTIONS} chars)")
        if _control_char(instructions, allow_newline=True):
            raise AgentError("instructions contain control characters")

        if model is not None:
            if not isinstance(model, str):
                raise AgentError("model must be a model name")
            model = model.strip()
            if not model or not MODEL_RE.fullmatch(model):
                raise AgentError("model must be a valid model name")
        if tools is not None and not isinstance(tools, list):
            raise AgentError("tools must be a list")
        if extra_tools is not None and (
            not isinstance(extra_tools, list)
            or any(not isinstance(item, str) or not item for item in extra_tools)
        ):
            raise AgentError("extra_tools must be a list of tool names")
        if any(not isinstance(item, str) or not item for item in (tools or [])):
            raise AgentError("tools must contain non-empty tool names")
        if avatar is not None and not isinstance(avatar, dict):
            raise AgentError("avatar must be an object")

        catalog = set(TOOLS) | set(extra_tools or [])
        grants: list[str] = []
        for tool in tools or []:
            if tool not in catalog:
                raise AgentError(f"unknown tool: {tool}")
            if tool not in grants:
                grants.append(tool)

        look = dict(DEFAULT_AVATAR)
        if avatar is not None:
            for key in ("shape", "color"):
                value = avatar.get(key)
                if value is None:
                    continue
                if not isinstance(value, str):
                    raise AgentError(f"avatar {key} must be text")
                allowed = AVATAR_SHAPES if key == "shape" else AVATAR_COLORS
                if value not in allowed:
                    raise AgentError(f"unknown avatar {key} {value!r}")
                look[key] = value

        base = _slugify(name)
        if base in RESERVED:
            raise AgentError(f"'{name}' collides with a built-in role")

        with self.lock:
            agent_id, number = base, 2
            while self.fs.exists(f"{AGENTS_DIR}/{agent_id}.json"):
                agent_id = f"{base}-{number}"
                number += 1
            agent = {
                "id": agent_id, "name": name, "instructions": instructions,
                "model": model or None, "tools": grants, "avatar": look,
                "created": time.time(),
            }
            self.fs.write_file(
                f"{AGENTS_DIR}/{agent_id}.json", json.dumps(agent, indent=2))
            return agent

    @staticmethod
    def _validate_id(agent_id: Any) -> str:
        if not isinstance(agent_id, str) or not AGENT_ID_RE.fullmatch(agent_id):
            raise AgentError("invalid agent id")
        return agent_id

    def get(self, agent_id: str) -> dict[str, Any]:
        agent_id = self._validate_id(agent_id)
        with self.lock:
            try:
                raw = self.fs.read_file(f"{AGENTS_DIR}/{agent_id}.json")
            except (FSError, OSError):
                raise AgentError(f"unknown agent: {agent_id}") from None
            try:
                value = json.loads(raw)
            except json.JSONDecodeError:
                raise AgentError(f"corrupt agent definition: {agent_id}") from None
            if not isinstance(value, dict):
                raise AgentError(f"corrupt agent definition: {agent_id}")
            return value

    def list(self) -> list[dict[str, Any]]:
        out = []
        with self.lock:
            for entry in self.fs.list_dir(AGENTS_DIR):
                if entry["type"] == "file" and entry["name"].endswith(".json"):
                    agent_id = entry["name"][:-5]
                    try:
                        out.append(self.get(agent_id))
                    except AgentError:
                        continue
        return sorted(out, key=lambda item: item.get("created", 0))

    def delete(self, agent_id: str) -> None:
        agent_id = self._validate_id(agent_id)
        with self.lock:
            real = self.fs.resolve(f"{AGENTS_DIR}/{agent_id}.json")
            if not real.exists() or not real.is_file():
                raise AgentError(f"unknown agent: {agent_id}")
            real.unlink()
