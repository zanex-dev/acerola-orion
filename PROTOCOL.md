# Acerola-Orion Protocol & Integration Contract

<p align="center">
  <strong>English</strong> · <a href="PROTOCOL_ZH.md">简体中文</a> · <a href="README.md">README</a> · <a href="AGENTS.md">Architecture &amp; Agent Map</a> · <a href="CHANGELOG.md">Changelog</a> · <a href="LICENSE">License</a>
</p>

> **Contract Baseline**: `acerola-orion` **`v2.5.0`** · **Author**: [`zanex-dev`](https://github.com/zanex-dev) · **Repo**: [`zanex-dev/acerola-orion`](https://github.com/zanex-dev/acerola-orion) · **Runtime**: Python `>=3.15` (`dependencies = []`, Win32 `ctypes`) · **CLI**: `acerola-orion` / `orion`
> **License Boundary**: Public protocol specifications (`*PROTOCOL*.md`) are licensed under [MIT](https://spdx.org/licenses/MIT.html); retain the copyright and permission notice when copying or redistributing this specification, its templates, or substantial portions thereof. Except for this whitelist and third-party materials with their own notices, all other files remain under the **`PolyForm-Noncommercial-1.0.0`** Noncommercial Source-Available license ([`LICENSE`](LICENSE)); uses outside its Permitted Purpose require prior written authorization from zanex-dev.
> **MIT Notice**: Copyright (c) 2026 zanex-dev. Retain the copyright and permission notice when redistributing.

This contract describes the implemented local statistics protocol, read-only MCP surface, and optional Shinobu integrations. Source anchors are `acerola_orion/protocol.py`, `acerola_orion/bridges/shinobu.py`, `acerola_orion/plugins/shinobu_bridge.py`, and `acerola_orion/__main__.py`.

---

## 1. Responsibilities, Boundaries & Unidirectional Dependency Direction

### 1.1 Ownership & Data Boundary

The five core subsystems remain separate: telemetry collects local observations, cache radar evaluates cache/context state, ledger stores structured statistics, vault backs up text/SVG while skipping binary media, and guard manages Windows process lifecycles. The protocol exports allowlisted statistics without taking over those responsibilities.

`collect_pulse(home=None, *, radar_state=None)` returns a frozen `OrionPulseV1` dataclass; `to_dict()` adds `schema="orion.pulse.v1"`. `collect_eoq_status(home=None)` returns a plain EOQ status dictionary. Neither function creates the data directory or persists a snapshot. Pulse reuses radar target selection and pure evaluation without running sampling plugin hooks.

Outputs contain no conversation text, titles, identifiers, local paths, or credentials. Ledger access uses table counts only. The separate UI bridge reads the published Shinobu endpoint authorization for loopback requests; that authorization is never included in pulse, tool results, event summaries, or bubble text.

### 1.2 Dependency Direction & Optional Hosts

```text
CLI pulse / stdio MCP --> protocol collectors --> local statistics sources
Shinobu kernel --> OrionPlugin --> protocol collectors
Orion UI host --> ShinobuBridgePlugin --> published Shinobu loopback API
```

The core requires no Shinobu installation. `OrionPlugin` imports the host's `ToolSpec` only inside `register_tools()`. The UI bridge uses the existing UI slots and background observation; it does not modify Shinobu configuration, conversation history, or the frozen L0 prefix. Sensor events and tool results use the host's existing runtime channels.

`ACEROLA_ORION_DISABLE_PLUGINS=1|true|yes|on` skips Orion plugin discovery. `ACEROLA_ORION_DISABLED_PLUGINS` accepts comma-separated, case-insensitive entry-point/plugin/class names, including `shinobu_bridge` and `ShinobuBridgePlugin`. The bridge also checks these switches before UI registration and network actions. Direct `pulse` and `mcp` commands bypass plugin discovery regardless of these switches.

## 2. Non-Goals, Known Long-Tail Issues & V2 Extension Slots

### 2.1 Applicability Boundaries

V1 is a local observation and explicit-control surface. It supplies no remote hosting, model routing, automatic approval, automatic cancellation, or credential export. Read-only MCP has no write tools. The optional UI bridge permits only the actions listed in section 3.4, including the narrow automatic radar bubble exception.

### 2.2 Known Limitations

| Limitation | Current behavior |
|---|---|
| Ledger freshness | SQLite URI `mode=ro&immutable=1` reads only the checkpointed database. Uncheckpointed WAL increments are deliberately excluded; no checkpoint or sidecar write is requested. |
| Heartbeat freshness | `OrionPlugin.sensor()` returns an in-memory snapshot. Registration and `orion_pulse_status` refresh it; heartbeat ticks do not. Check `captured_at`. |
| Guard portability | Process and mutex observations are available on Windows; other platforms report `unsupported` with null values. |
| Minimal MCP transport | One JSON object per line over stdio, no batch transport, HTTP endpoint, resources, or prompts. Initialization reports a fixed protocol version; it does not negotiate versions or enforce handshake ordering. |
| Bubble delivery | Muted/cooldown transitions are recorded and dropped, not queued for replay. Failed sends do not consume the successful-send cooldown. No durable retry queue exists. |
| Observer recovery | Ordinary observation errors retry in the background; authorization errors stop that observer. Restore valid endpoint access and recreate the bridge/host to restart it. |

### 2.3 V2 `Filter / Denoiser` Extension Boundary

No V2 filter/denoiser interface or negotiation is implemented here. Downstream consumers may interpret the existing statistics outside the core, but future processing must preserve content exclusion, read-only collection, loopback confinement, and L0 immutability. The five-chapter format does not imply additional runtime hooks or a delivery promise.

## 3. Core Data, Events, State Machine & L0 / Version Contracts

### 3.1 `orion.pulse.v1` Field Contract

| Field | Implemented values / meaning |
|---|---|
| `schema` | Literal `orion.pulse.v1`; distinct from the package and MCP protocol versions. |
| `captured_at` | Unix epoch seconds sampled at collection start. |
| `cache` | `phase`: `empty`, `active`, `hot`, `warning`, `cold`, or `unknown`; nonnegative `remaining_sec`; `hit_rate` clamped to `[0, 1]`. |
| `context` | Nonnegative integer `tokens`; `limit=200000`; `near_limit` at `>=180000`; `over_limit` at `>=200000`. |
| `eoq` | The `collect_eoq_status()` object described below. |
| `guard` | `status=ok` with boolean `running` and integer `language_servers` / `orphans` on Windows; otherwise `status=unsupported` and all three values null. |
| `ledger` | `status=checkpointed` plus `sessions`, `steps`, `quota_snapshots` table counts. Missing tables count as zero. Missing database: `status=missing`, all counts zero. SQLite error: `status=unavailable`, all counts null. |

Successful EOQ collection returns `status=ok`, `mode=on|skills-only|off`, `guard_enabled`, `plugin_enabled`, `unlocked_windows`, and `unattended={enabled, expired, expires_at}`. Mode is `on` when the relay plugin and guard are enabled, `skills-only` when only the relay is enabled, otherwise `off`. Unlocked windows count state entries with `unrestricted=true`; conversation keys never leave the collector. An expired unattended setting reports `enabled=false` without changing its file. Read/parse failures return only `status=unavailable`, `mode=unknown`, and `unattended={enabled: null}`.

Home resolution is explicit `home` / CLI `--home`, then `ACEROLA_ORION_HOME`, then `~/.gemini/acerola_orion`. Explicit/environment home isolates radar input under `<home>/brain` and EOQ files under that home; without isolation, the existing radar and EOQ path resolvers apply. Isolated EOQ reads `eoq_guard_config.json`, `.eoq_guard_state.json`, `.eoq_unattended_mode.json`, `.agents/plugins/eoq-task-relay/plugin.json`, and plugin overrides in `config.json`. Embedded unattended settings take precedence over the separate unattended file. Missing JSON files are treated as empty objects.

### 3.2 CLI & Read-Only MCP

| Entry | Contract |
|---|---|
| `acerola-orion pulse [--json] [--home DIR]` | Prints pulse JSON; `--json` selects compact output, otherwise output is indented. Returns `0` on success. |
| `acerola-orion mcp --read-only [--home DIR]` | Runs `serve_mcp()` on stdin/stdout until EOF; the flag is required. Each reply is flushed as one NDJSON line. |
| `python -B -m acerola_orion ...` / `orion ...` | Equivalent command routes; `-B` suppresses Python bytecode writes. |

MCP uses JSON-RPC `2.0`. `initialize` returns `protocolVersion="2024-11-05"`, `capabilities={"tools": {}}`, and `serverInfo={"name": "orion-read-only", "version": "1.0"}`. `notifications/initialized` and `ping` are accepted; notifications without `id` receive no reply. `tools/list` exposes exactly:

| Tool | Result |
|---|---|
| `orion_pulse` | Fresh `collect_pulse(home).to_dict()`. |
| `orion_eoq_status` | Fresh `collect_eoq_status(home)`. |

Both schemas are empty objects with `additionalProperties=false`. `tools/call` accepts omitted `arguments` or `{}`; nonempty arguments are rejected. Results are JSON serialized inside `result.content[0]={"type": "text", "text": "..."}`. JSON output disallows nonfinite numbers.

Error codes are `-32700` for malformed JSON, `-32600` for invalid requests, `-32602` for invalid parameters/unknown tools, `-32601` for unknown methods, and `-32603` for collection `ValueError`. Filesystem errors outside collector-specific handling can still propagate; the server does not convert every exception into a successful empty snapshot.

### 3.3 Shinobu-Side `OrionPlugin`

The `shinobu.plugins` entry point `orion` targets `acerola_orion.bridges.shinobu:OrionPlugin` (`name="orion"`). `register_sensors(kernel)` collects once and registers `orion_pulse`. Each heartbeat returns `[{"kind": "orion_pulse", "payload": snapshot}]` (or `[]` before registration), with no filesystem work, process enumeration, or networking in the sensor callback.

`register_tools(kernel)` registers host `ToolSpec` objects for `orion_pulse_status` and `orion_eoq_status`, both with empty object parameters. The pulse tool refreshes the sensor snapshot; the EOQ tool reads EOQ only. Handlers return JSON strings. The MCP pulse tool name is `orion_pulse`, while the Shinobu tool name is `orion_pulse_status`. Neither registration nor invocation edits L0; tools are attached through the host registry, not inserted into the frozen prefix.

### 3.4 Orion-Side `ShinobuBridgePlugin`

The `acerola_orion.plugins` entry point `shinobu_bridge` targets `acerola_orion.plugins.shinobu_bridge:ShinobuBridgePlugin`. Endpoint precedence is explicit `endpoint_path`, otherwise `<base>/runtime/endpoint.json` with base resolved from explicit `home`, `SHINOBU_HOME`, `SHINOBU_SUITE_HOME/shinobu`, then `~/.shinobu`.

Endpoint JSON requires `host`, integer `port` in `1..65535`, and a nonempty `token` without line breaks. Accepted hosts are `127.0.0.1`, case-insensitive `localhost`, and `::1`; `localhost` connects numerically to `127.0.0.1` without DNS. An optional `url` must agree with host/port, use `http`, and contain no user information, query, fragment, or non-root path. Authorization uses a Bearer header only on that loopback connection.

| Request | Trigger / retained data |
|---|---|
| `GET /state` | Background polling retains `idle`, `donut`, `sleepy`, `thinking`, `speaking`, or `unknown`. |
| `GET /api/approvals` | Background polling retains pending string IDs for explicit selection. |
| `GET /events` | Bounded SSE observation of `bubble`, `state_changed`, `cancelled`, `done`, `error`. |
| `POST /api/bubble` | Automatic radar transition notification only, subject to connection, mute, cooldown, and in-flight checks. |
| `POST /api/approvals/{id}/decide` | Explicit approve/reject operation with `{"approved": bool, "actor": "acerola_orion"}`; ID must be pending, nonempty, and contain no `/`. |
| `POST /api/chat/cancel` | Explicit cancel operation with `{}`. Polling, sensor ticks, and radar changes never trigger it. |

SSE accepts finite numeric epoch seconds or ISO-8601 `ts` strings; naive datetimes are interpreted as UTC. Invalid timestamps, unknown event kinds, non-object payloads, and events with `payload.label="acerola_orion"` **or** `payload.source="acerola_orion"` are ignored. Only `{kind, ts}` is retained as `last_event`; recognized state changes update the state. An incoming bubble may show the fixed local toast `Shinobu: bubble`, never its body.

Radar transitions are keyed by `(phase, pricing_tier)`. Outbound text is exactly `Orion radar: {allowlisted phase}; context {nonnegative token count}` with `source="external"`, `label="acerola_orion"`, `respect_quiet=true`. No titles or detail text are forwarded. With a UI host, sending runs in a daemon worker without a foreground action dialog; direct calls without a host send synchronously. Only one UI bubble send may be in flight. A successful send starts a **60-second monotonic cooldown**. Mute suppresses outgoing bubbles and incoming bubble toasts locally, without modifying Shinobu settings; observation and explicit controls remain available.

## 4. Integration Mount Points & Fault-Degradation Matrix

The UI bridge registers a header badge, lazy Shinobu tab, tray mute toggle, radar event-age marker, and radar-state listener through `ui/plugin_host.py`. Registration starts observation without building tab controls; controls are built on first selection. Window destruction calls `close()`, which signals stop and joins observer/bubble threads with bounded waits.

| Failure / condition | Implemented degradation |
|---|---|
| Missing home / ledger | No data directory creation; missing ledger counts are zero. |
| Malformed EOQ / unreadable EOQ files | EOQ reports `unavailable`; no repair or configuration write. |
| Invalid SQLite data | Ledger reports `unavailable`; existing database and WAL remain untouched. |
| Missing/offline/invalid endpoint | Observer marks disconnected, logs the exception class when it changes, and retries after a one-second wait. Badge reports `offline`; event-age markers disappear. |
| HTTP `401` / `403` | Observer records `PermissionError` and stops. No authorization bypass or endpoint substitution. |
| Quiet SSE | A `0.25s` connection timeout and `0.5s` read budget bound observation; a quiet timeout simply ends that read. JSON replies are capped at 1 MiB, and SSE frames are capped at 64 KiB. |
| Failed radar bubble | Marks disconnected, logs at debug level, releases in-flight state, and preserves the last successful-send cooldown. |
| Plugin disabled | UI slots and bridge network actions are suppressed; standalone pulse/MCP remain available. |

Observation/control failures are distinct from collection status. An offline badge is the connectivity authority; previously retained state or pending IDs are not proof that Shinobu is currently reachable. Manual UI operations use the host's explicit action path, not the observer's automatic retry path.

## 5. Minimal Runnable Integration Examples & Troubleshooting

### 5.1 CLI & NDJSON

Run from the repository root (or use the installed `acerola-orion` command). The MCP example supplies EOF after the requests, so it exits without waiting for interactive input:

```powershell
python -B -m acerola_orion pulse --json --home .orion-read-only
@'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05"}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"orion_pulse","arguments":{}}}
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"orion_eoq_status","arguments":{}}}
'@ | python -B -m acerola_orion mcp --read-only --home .orion-read-only
```

These commands do not create `.orion-read-only`. Missing inputs yield empty/default observations rather than fabricated live activity. Neither command starts the UI bridge.

### 5.2 Python Collection Without a Host

```python
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from acerola_orion.protocol import collect_eoq_status, collect_pulse

with TemporaryDirectory() as temporary:
    home = Path(temporary) / "absent"
    pulse = collect_pulse(home).to_dict()
    assert pulse["schema"] == "orion.pulse.v1"
    assert pulse["ledger"]["status"] == "missing"
    assert collect_eoq_status(home)["mode"] == "off"
    assert not home.exists()
    print(json.dumps(pulse, ensure_ascii=False, allow_nan=False))
```

### 5.3 Troubleshooting & Verification Anchors

1. **MCP exits during argument parsing**: include `--read-only`; parse `content[].text` as JSON to read tool data, rather than expecting fields directly on `result`.
2. **Sensor timestamp or ledger count appears old**: invoke `orion_pulse_status` to refresh the sensor; ledger counts still describe the checkpointed database. The collector never forces a checkpoint.
3. **Shinobu badge stays offline**: check the endpoint precedence, loopback fields, and published authorization locally. For authorization failures, restore access and recreate the bridge. Do not copy endpoint authorization into logs or reports.
4. **No bubble after unmuting**: transitions consumed while muted/in cooldown are not replayed; wait for a new transition outside the cooldown. Check plugin disable switches and connection state.
5. **Contract checks**: `tests/test_shinobu_bridge.py` covers no-write collection, MCP, loopback validation, SSE timestamps/echo filtering, mute/cooldown, explicit actions, and unchanged L0. `tests/test_public_suite.py` includes both protocol documents in the clean-room audit.
