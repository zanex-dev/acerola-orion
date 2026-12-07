"""Orion Pulse v1: allowlisted statistics, no content and no persistence.

Ledger counts describe the checkpointed database (immutable read-only SQLite;
uncheckpointed WAL changes are deliberately not read). No kernel hooks run here.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import ClassVar


@dataclass(frozen=True)
class OrionPulseV1:
    schema: ClassVar[str] = "orion.pulse.v1"
    captured_at: float
    cache: dict
    context: dict
    eoq: dict
    guard: dict
    ledger: dict

    def to_dict(self) -> dict:
        return {"schema": self.schema, **asdict(self)}


def _home(home=None) -> Path:
    raw = home if home is not None else os.environ.get("ACEROLA_ORION_HOME")
    return Path(raw).expanduser() if raw else Path.home() / ".gemini" / "acerola_orion"


def _read_object(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def _number(value, default=0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return float(value) if math.isfinite(value) else default


def collect_eoq_status(home=None) -> dict:
    isolated = home is not None or bool(os.environ.get("ACEROLA_ORION_HOME"))
    base = _home(home)
    config_dir = Path(os.environ.get("ORION_GEMINI_CONFIG_DIR") or Path.home() / ".gemini/config").expanduser()
    config_path = base / "eoq_guard_config.json" if isolated else Path(os.environ.get("EOQ_GUARD_CONFIG") or config_dir / "eoq_guard_config.json")
    state_path = base / ".eoq_guard_state.json" if isolated else Path(os.environ.get("EOQ_GUARD_STATE") or config_dir / ".eoq_guard_state.json")
    try:
        cfg = _read_object(config_path)
        state = _read_object(state_path)
        unattended_path = config_path.parent / ".eoq_unattended_mode.json"
        if not isolated and os.environ.get("EOQ_UNATTENDED_PATH"):
            unattended_path = Path(os.environ["EOQ_UNATTENDED_PATH"]).expanduser()
        if "unattended_mode" in cfg or "unattended_until_epoch" in cfg:
            expiry = 0.0 if cfg.get("unattended_mode") is True else _number(cfg.get("unattended_until_epoch"))
            enabled = cfg.get("unattended_mode") is True or expiry > 0
        else:
            unattended = _read_object(unattended_path)
            expiry = _number(unattended.get("expires_at"))
            enabled = unattended.get("enabled") is True
        expired = expiry > 0 and time.time() >= expiry
        workspace = base if isolated else Path(os.environ.get("ORION_EOQ_WORKSPACE") or cfg.get("eoq_workspace") or Path.cwd()).expanduser()
        manifest = _read_object(workspace / ".agents/plugins/eoq-task-relay/plugin.json")
        override = _read_object(config_path.parent / "config.json").get("plugins", {})
        override = override.get("eoq-task-relay", {}) if isinstance(override, dict) else {}
        active = bool(manifest) and manifest.get("disabled") is not True
        if isinstance(override, dict) and isinstance(override.get("enabled"), bool):
            active = override["enabled"]
        conversations = state.get("conversations", {})
        unlocked = sum(isinstance(v, dict) and v.get("unrestricted") is True
                       for v in conversations.values()) if isinstance(conversations, dict) else 0
        guard_enabled = cfg.get("enabled", True) is True
        return {"status": "ok", "mode": "on" if active and guard_enabled else "skills-only" if active else "off",
                "guard_enabled": guard_enabled, "plugin_enabled": active, "unlocked_windows": unlocked,
                "unattended": {"enabled": enabled and not expired, "expired": expired, "expires_at": expiry}}
    except (OSError, ValueError):
        return {"status": "unavailable", "mode": "unknown", "unattended": {"enabled": None}}


def collect_pulse(home=None, *, radar_state=None) -> OrionPulseV1:
    from .cache_radar import CacheRadarSampler, evaluate_cache_radar_state
    from .constants import GUILLOTINE_MUTEX_NAME
    from .rpc import find_antigravity_process_tree, is_mutex_held, snapshot_processes_fast

    now = time.time()
    base = _home(home)
    if radar_state is None:
        isolated = home is not None or bool(os.environ.get("ACEROLA_ORION_HOME"))
        sampler = CacheRadarSampler(brain_dir=base / "brain" if isolated else None)
        # Reuse target selection and pure evaluation without sample()'s plugin hooks.
        with sampler._lock:
            snap, _, guarded = sampler._select_target_snap_locked(now)
        radar_state = evaluate_cache_radar_state(snap, now_epoch=now, smart_guarded=guarded)
    phase = radar_state.phase if radar_state.phase in {"empty", "active", "hot", "warning", "cold"} else "unknown"
    context_tokens = max(0, int(_number(radar_state.context_tokens)))
    cache = {"phase": phase, "remaining_sec": max(0.0, _number(radar_state.remaining_sec)),
             "hit_rate": max(0.0, min(1.0, _number(radar_state.cache_hit_rate)))}
    context = {"tokens": context_tokens, "limit": 200_000,
               "near_limit": context_tokens >= 180_000, "over_limit": context_tokens >= 200_000}
    guard = {"status": "unsupported", "running": None, "language_servers": None, "orphans": None}
    if sys.platform == "win32":
        tree = find_antigravity_process_tree(snapshot_processes_fast())
        guard = {"status": "ok", "running": is_mutex_held(GUILLOTINE_MUTEX_NAME),
                 "language_servers": len(tree["ls_pids"]), "orphans": len(tree["orphan_ls_pids"])}
    ledger = {"status": "missing", "sessions": 0, "steps": 0, "quota_snapshots": 0}
    db_path = base / "ledger.db"
    if db_path.is_file():
        try:
            conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True, timeout=0.05)
            try:
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                for key, table in (("sessions", "session_index"), ("steps", "step_ledger"), ("quota_snapshots", "quota_snapshots")):
                    ledger[key] = conn.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] if table in tables else 0
                ledger["status"] = "checkpointed"
            finally:
                conn.close()
        except sqlite3.Error:
            ledger = {"status": "unavailable", "sessions": None, "steps": None, "quota_snapshots": None}
    return OrionPulseV1(now, cache, context, collect_eoq_status(home), guard, ledger)


READ_ONLY_TOOLS = (
    {"name": "orion_pulse", "description": "Read Orion statistics without content or persistence.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "orion_eoq_status", "description": "Read EOQ and unattended mode statistics.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
)


def serve_mcp(home=None, *, stdin=None, stdout=None) -> int:
    """Minimal JSON-RPC 2.0 NDJSON transport, exclusively read-only."""
    stdin = sys.stdin if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    for line in stdin:
        request = None
        request_id = None
        try:
            try:
                request = json.loads(line)
            except ValueError:
                raise ValueError(-32700, "Parse error") from None
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
                raise ValueError(-32600, "Invalid request")
            request_id = request.get("id")
            if isinstance(request_id, (dict, list, bool)):
                request_id = None
                raise ValueError(-32600, "Invalid request id")
            method = request["method"]
            params = request.get("params", {})
            if not isinstance(params, dict):
                raise ValueError(-32602, "Invalid params")
            if method == "initialize":
                result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                          "serverInfo": {"name": "orion-read-only", "version": "1.0"}}
            elif method in {"notifications/initialized", "ping"}:
                result = {}
            elif method == "tools/list":
                result = {"tools": list(READ_ONLY_TOOLS)}
            elif method == "tools/call":
                if not isinstance(params.get("name"), str) or params["name"] not in {t["name"] for t in READ_ONLY_TOOLS}:
                    raise ValueError(-32602, "Unknown read-only tool")
                if params.get("arguments", {}) != {}:
                    raise ValueError(-32602, "This tool accepts no arguments")
                data = collect_pulse(home).to_dict() if params["name"] == "orion_pulse" else collect_eoq_status(home)
                result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, allow_nan=False)}]}
            else:
                raise ValueError(-32601, "Method not found")
            response = {"jsonrpc": "2.0", "id": request_id, "result": result}
        except ValueError as exc:
            code, message = exc.args if len(exc.args) == 2 and isinstance(exc.args[0], int) else (-32603, "Read-only snapshot unavailable")
            response = {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}
        if isinstance(request, dict) and "id" not in request and "method" in request:
            continue
        stdout.write(json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n")
        stdout.flush()
    return 0
