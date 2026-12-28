"""Custom agents (v0.8) — users create agents, name them, and write
their instructions.

An agent definition is a small JSON document in the OS file system
(/system/agents/<id>.json), so agents persist across restarts and are
browsable in the Files tab like everything else:

    {"id": "edge-runner", "name": "Edge Runner",
     "instructions": "You hunt edge cases...", "model": null,
     "tools": ["net.fetch"], "created": 1794...}

Rules that keep this safe inside the OS's discipline:
- Names are required (<= 60 chars); instructions are required
  (<= 4000 chars) — they become the agent's system prompt verbatim.
- Tool grants are a subset of the OS tool catalog; an agent only
  ever receives capabilities for the tools it was granted.
- Custom instructions are data for the model, never authority: an
  agent still runs behind the capability gate, and its chain still
  ends with the deterministic governance step (see workflow.py).
- Reserved ids (the built-in squad roles) cannot be taken.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
import unicodedata
from typing import Any, Callable, Iterable

from .fs import CrowFS, FSError
from .tools import TOOLS

AGENTS_DIR = "/system/agents"
MAX_NAME = 60
MAX_INSTRUCTIONS = 4000
RESERVED = {"debugger", "coder", "tester", "governance", "kernel", "squad"}

# Original Crow glyph vocabulary. Older profile values are accepted as aliases
# and resolved at read time; no saved agent manifest is rewritten by this adapter.
AVATAR_SHAPES = [
    "orbit", "lattice", "prism", "vector", "pulse", "beacon", "compass",
    "helix", "quartz", "circuit", "crest", "ripple", "nucleus",
]
AVATAR_COLORS = {
    "frost": "#d9e8f2", "copper": "#c47b56", "ember": "#e65c4b",
    "amber": "#dca43b", "solar": "#f2cf57", "jade": "#40967f",
    "aqua": "#39aebb", "cobalt": "#4d78c4", "violet": "#8a6bc0",
    "rose": "#cf7397", "graphite": "#66717f",
}
LEGACY_AVATAR_SHAPES = {
    "blob": "nucleus", "round": "orbit", "square": "lattice",
    "tall": "beacon", "wide": "ripple", "drop": "prism",
    "diamond": "quartz", "ring": "compass", "pill": "vector",
    "star": "crest", "hex": "circuit", "wave": "helix", "egg": "pulse",
}
LEGACY_AVATAR_COLORS = {
    "white": "frost", "brown": "copper", "red": "ember",
    "orange": "amber", "yellow": "solar", "green": "jade",
    "teal": "aqua", "blue": "cobalt", "purple": "violet",
    "pink": "rose", "gray": "graphite",
}
DEFAULT_AVATAR = {"shape": "orbit", "color": "cobalt"}


def _normalize_avatar_value(value: object, aliases: dict[str, str], allowed: list[str], default: str) -> str:
    if not isinstance(value, str):
        return default
    value = aliases.get(value, value)
    return value if value in allowed else default


class AgentError(Exception):
    pass


def _has_control_chars(value: str, *, allow_line_breaks: bool = False) -> bool:
    return any(
        unicodedata.category(ch) in {"Cc", "Cf", "Cs"}
        and not (allow_line_breaks and ch in "\n\r\t")
        for ch in value
    )


def _valid_agent_id(agent_id: object) -> bool:
    return (
        isinstance(agent_id, str)
        and len(agent_id) <= 80
        and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", agent_id) is not None
    )


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "agent"


class AgentRegistry:
    def __init__(self, fs: CrowFS):
        self.fs = fs
        # Round 28: the federation handler must hold this lock across
        # agents.get -> check_replay -> federation_receive, and delete()
        # must take it too — otherwise a delete landing between the
        # handler's existence check and the receive's re-check burns
        # the dispatch's body in the seen-store (or, landing between
        # the attestation and run_agent's re-fetch, leaves a receipt
        # for a job that never ran). An RLock: the handler re-enters
        # through federation_receive's own agents.get.
        self.lock = threading.RLock()
        self._extra_tools_provider: Callable[[], Iterable[str]] = lambda: ()
        self.fs.mkdir(AGENTS_DIR)

    def set_extra_tools_provider(self, provider: Callable[[], Iterable[str]]) -> None:
        """Attach the current trusted connector catalog supplied by the kernel."""
        if not callable(provider):
            raise TypeError("extra tool provider must be callable")
        self._extra_tools_provider = provider

    def _tool_catalog(self) -> set[str]:
        catalog = set(TOOLS)
        try:
            provided = self._extra_tools_provider()
        except Exception:
            # A connector registry error must not widen permissions.
            provided = ()
        if isinstance(provided, (list, tuple, set)):
            catalog.update(item for item in provided
                           if isinstance(item, str) and item and not _has_control_chars(item))
        return catalog

    def create(self, name: str, instructions: str,
               model: str | None = None,
               tools: list[str] | None = None,
               avatar: dict[str, str] | None = None,
               extra_tools: list[str] | None = None) -> dict[str, Any]:
        if not isinstance(name, str) or not name.strip():
            raise AgentError("agent name is required")
        name = name.strip()
        if _has_control_chars(name):
            raise AgentError("agent name contains control characters")
        if len(name) > MAX_NAME:
            raise AgentError(f"name too long (max {MAX_NAME} chars)")
        if not isinstance(instructions, str) or not instructions.strip():
            raise AgentError("custom instructions are required")
        instructions = instructions.strip()
        # Newlines and tabs are formatting in a system prompt, not hostile
        # control data. Other control/format/surrogate code points remain refused.
        if _has_control_chars(instructions, allow_line_breaks=True):
            raise AgentError("custom instructions contain control characters")
        if len(instructions) > MAX_INSTRUCTIONS:
            raise AgentError(f"instructions too long (max {MAX_INSTRUCTIONS} chars)")

        if model is not None:
            if not isinstance(model, str):
                raise AgentError("model must be a model name string")
            model = model.strip()
            if model and (
                len(model) > 128
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", model) is None
            ):
                raise AgentError("model must be a valid model name")
            model = model or None

        if tools is not None and not isinstance(tools, list):
            raise AgentError("tools must be a list of tool names")
        if extra_tools is not None:
            if not isinstance(extra_tools, list) or any(not isinstance(item, str) for item in extra_tools):
                raise AgentError("extra_tools must be a list of tool names")
        catalog = self._tool_catalog()
        # The kernel owns the connector catalog. A caller-supplied list may
        # describe that catalog but can never expand it.
        if extra_tools is not None and any(item not in catalog for item in extra_tools):
            raise AgentError("extra_tools contains a tool outside the trusted catalog")
        grants: list[str] = []
        for tool in tools or []:
            if not isinstance(tool, str) or not tool or _has_control_chars(tool):
                raise AgentError("tool names must be non-empty strings")
            if tool not in catalog:
                raise AgentError(f"unknown tool: {tool}")
            if tool not in grants:
                grants.append(tool)

        if avatar is not None and not isinstance(avatar, dict):
            raise AgentError("avatar must be an object")
        avatar = avatar or {}
        look = dict(DEFAULT_AVATAR)
        shape = avatar.get("shape")
        color = avatar.get("color")
        if shape is not None:
            if not isinstance(shape, str):
                raise AgentError(f"unknown avatar shape {shape!r}")
            shape = LEGACY_AVATAR_SHAPES.get(shape, shape)
            if shape not in AVATAR_SHAPES:
                raise AgentError(f"unknown avatar shape {shape!r}")
            look["shape"] = shape
        if color is not None:
            if not isinstance(color, str):
                raise AgentError(f"unknown avatar color {color!r}")
            color = LEGACY_AVATAR_COLORS.get(color, color)
            if color not in AVATAR_COLORS:
                raise AgentError(f"unknown avatar color {color!r}")
            look["color"] = color

        base = _slugify(name)
        if base in RESERVED:
            raise AgentError(f"'{name}' collides with a built-in role")

        # The name check and file write form one critical section. Without it,
        # parallel same-name requests can choose the same suffix and overwrite
        # one another even though CrowFS writes use unique temporary files.
        with self.lock:
            agent_id, n = base, 2
            while self.fs.exists(f"{AGENTS_DIR}/{agent_id}.json"):
                agent_id = f"{base}-{n}"
                n += 1
            created = time.time()
            agent = {
                "manifest_version": 1,
                "id": agent_id,
                "name": name,
                "instructions": instructions,
                "model": model,
                "tools": grants,
                "avatar": look,
                "state": "active",
                "version": 1,
                "created": created,
                "updated": created,
            }
            self.fs.write_file(
                f"{AGENTS_DIR}/{agent_id}.json",
                json.dumps(agent, indent=2),
            )
            return agent

    def _read_definition(self, agent_id: str) -> dict[str, Any]:
        try:
            raw = json.loads(self.fs.read_file(f"{AGENTS_DIR}/{agent_id}.json"))
        except FSError:
            raise AgentError(f"unknown agent: {agent_id}") from None
        except OSError:
            raise AgentError(f"unknown agent: {agent_id}") from None
        except json.JSONDecodeError:
            raise AgentError(f"corrupt agent definition: {agent_id}") from None

        if not isinstance(raw, dict):
            raise AgentError(f"corrupt agent definition: {agent_id}")
        # Hand-edited definitions may predate optional display fields. Retain
        # readable, least-privileged definitions; never infer additional grants.
        if not isinstance(raw.get("name"), str) or not raw["name"].strip():
            raise AgentError(f"corrupt agent definition: {agent_id}")
        if not isinstance(raw.get("instructions"), str):
            raise AgentError(f"corrupt agent definition: {agent_id}")
        stored_id = raw.get("id", agent_id)
        if stored_id != agent_id:
            raise AgentError(f"corrupt agent definition: {agent_id}")
        model = raw.get("model")
        if model is not None and not isinstance(model, str):
            raise AgentError(f"corrupt agent definition: {agent_id}")
        grants = raw.get("tools", [])
        if not isinstance(grants, list) or any(not isinstance(item, str) for item in grants):
            raise AgentError(f"corrupt agent definition: {agent_id}")
        catalog = self._tool_catalog()
        if any(item not in catalog for item in grants):
            raise AgentError(f"agent definition contains an unregistered tool: {agent_id}")
        created = raw.get("created", 0)
        if not isinstance(created, (int, float)) or isinstance(created, bool):
            created = 0
        avatar = raw.get("avatar")
        if not isinstance(avatar, dict):
            avatar = dict(DEFAULT_AVATAR)
        else:
            # Resolve legacy values in memory only. Existing profile JSON is untouched.
            avatar = {
                "shape": _normalize_avatar_value(avatar.get("shape"), LEGACY_AVATAR_SHAPES,
                                                 AVATAR_SHAPES, DEFAULT_AVATAR["shape"]),
                "color": _normalize_avatar_value(avatar.get("color"), LEGACY_AVATAR_COLORS,
                                                 list(AVATAR_COLORS), DEFAULT_AVATAR["color"]),
            }
        manifest_version = raw.get("manifest_version", 1)
        if not isinstance(manifest_version, int) or isinstance(manifest_version, bool) or manifest_version != 1:
            raise AgentError(f"unsupported agent manifest version: {agent_id}")
        state = raw.get("state", "active")  # legacy definitions migrate lazily as active
        if state not in ("active", "paused"):
            raise AgentError(f"corrupt agent lifecycle state: {agent_id}")
        version = raw.get("version", 1)
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise AgentError(f"corrupt agent version: {agent_id}")
        updated = raw.get("updated", created)
        try:
            updated_ok = (isinstance(updated, (int, float))
                          and not isinstance(updated, bool)
                          and math.isfinite(float(updated)))
        except (OverflowError, TypeError, ValueError):
            updated_ok = False
        if not updated_ok:
            updated = created
        return {
            "manifest_version": 1,
            "id": agent_id,
            "name": raw["name"].strip(),
            "instructions": raw["instructions"],
            "model": model,
            "tools": list(dict.fromkeys(grants)),
            "avatar": avatar,
            "state": state,
            "version": version,
            "created": created,
            "updated": updated,
        }

    def get(self, agent_id: str) -> dict[str, Any]:
        if not _valid_agent_id(agent_id):
            raise AgentError(f"unknown agent: {agent_id}")
        with self.lock:
            return self._read_definition(agent_id)

    def get_for_execution(self, agent_id: str) -> dict[str, Any]:
        """Return an agent only when its durable lifecycle state permits new work."""
        agent = self.get(agent_id)
        if agent["state"] != "active":
            raise AgentError(f"agent is {agent['state']} and cannot accept new work: {agent_id}")
        return agent

    def set_state(self, agent_id: str, state: str) -> dict[str, Any]:
        """Pause or resume an agent without deleting its identity, memory or history."""
        if state not in ("active", "paused"):
            raise AgentError("agent state must be active or paused")
        if not _valid_agent_id(agent_id):
            raise AgentError(f"unknown agent: {agent_id}")
        with self.lock:
            agent = self._read_definition(agent_id)
            if agent["state"] == state:
                return agent
            agent["state"] = state
            agent["version"] += 1
            agent["updated"] = time.time()
            self.fs.write_file(
                f"{AGENTS_DIR}/{agent_id}.json",
                json.dumps(agent, indent=2),
            )
            return agent

    def list(self) -> list[dict[str, Any]]:
        with self.lock:
            out = []
            for entry in self.fs.list_dir(AGENTS_DIR):
                if entry["type"] == "file" and entry["name"].endswith(".json"):
                    agent_id = entry["name"][:-5]
                    if not _valid_agent_id(agent_id):
                        continue
                    try:
                        out.append(self._read_definition(agent_id))
                    except AgentError:
                        continue
            return sorted(out, key=lambda agent: (agent["created"], agent["id"]))

    def delete(self, agent_id: str) -> None:
        # Keep delete ordered with dispatch validation and creation.
        if not _valid_agent_id(agent_id):
            raise AgentError(f"unknown agent: {agent_id}")
        if agent_id in RESERVED:
            raise AgentError(f"cannot delete reserved agent: {agent_id}")
        with self.lock:
            try:
                real = self.fs.resolve(f"{AGENTS_DIR}/{agent_id}.json")
                if not real.is_file():
                    raise AgentError(f"unknown agent: {agent_id}")
                real.unlink()
            except FSError:
                raise AgentError(f"unknown agent: {agent_id}") from None
            except OSError:
                raise AgentError(f"unknown agent: {agent_id}") from None
