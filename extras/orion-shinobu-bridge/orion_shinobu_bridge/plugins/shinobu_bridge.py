"""Optional loopback Shinobu observer; writes require explicit UI actions,
except rate-limited radar bubbles. Mute is local and never changes Shinobu config.
"""
from __future__ import annotations

from datetime import UTC, datetime
import http.client
import json
import logging
import math
import os
from pathlib import Path
import threading
import time
from urllib.parse import quote, urlsplit

from acerola_orion.core.kernel import is_plugin_disabled

logger = logging.getLogger(__name__)


class ShinobuBridgePlugin:
    name = "shinobu_bridge"

    def __init__(self, home=None, *, endpoint_path=None):
        if endpoint_path is not None:
            self.endpoint_path = Path(endpoint_path)
        else:
            raw = home or os.environ.get("SHINOBU_HOME")
            suite = os.environ.get("SHINOBU_SUITE_HOME")
            base = Path(raw).expanduser() if raw else Path(suite).expanduser() / "shinobu" if suite else Path.home() / ".shinobu"
            self.endpoint_path = base / "runtime/endpoint.json"
        self.connected = False
        self.state = "offline"
        self.pending = []
        self.last_event = None
        self.error = ""
        self.muted = False
        self._radar_key = None
        self._last_bubble = float("-inf")
        self._bubble_lock = threading.Lock()
        self._bubble_inflight = False
        self._bubble_thread = None
        self._host = None
        self._frame = None
        self._status_label = None
        self._pending_box = None
        self._mute_button = None
        self._stop = threading.Event()
        self._thread = None

    def _enabled(self):
        return not (is_plugin_disabled(self.name) or is_plugin_disabled(type(self).__name__))

    def _connection(self):
        data = json.loads(self.endpoint_path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("Invalid Shinobu endpoint")
        host, port = data.get("host"), data.get("port")
        if not isinstance(host, str) or host.lower() not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Shinobu endpoint must be loopback")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Invalid Shinobu port")
        if "url" in data:
            if not isinstance(data["url"], str):
                raise ValueError("Invalid Shinobu endpoint URL")
            url = urlsplit(data["url"])
            if (url.scheme != "http" or url.hostname != host.lower() or url.port != port
                    or url.username is not None or url.password is not None
                    or url.path not in {"", "/"} or url.query or url.fragment):
                raise ValueError("Conflicting Shinobu endpoint URL")
        token = data.get("token")
        if not isinstance(token, str) or not token or any(c in token for c in "\r\n"):
            raise PermissionError("Missing or invalid Shinobu endpoint authorization")
        # Avoid DNS resolution even for the allowlisted localhost spelling.
        conn = http.client.HTTPConnection("::1" if host == "::1" else "127.0.0.1", port, timeout=0.25)
        return conn, {"Authorization": "Bearer " + token, "Content-Type": "application/json"}

    def _request(self, method, path, payload=None):
        if not self._enabled():
            return {}
        conn, headers = self._connection()
        try:
            body = json.dumps(payload).encode("utf-8") if payload is not None else None
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            if response.status in {401, 403}:
                raise PermissionError(f"Shinobu HTTP {response.status}")
            if response.status != 200:
                raise ConnectionError(f"Shinobu HTTP {response.status}")
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("Shinobu response exceeds limit")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Invalid Shinobu response")
            return data
        finally:
            conn.close()

    def poll_once(self):
        if not self._enabled():
            return
        state = self._request("GET", "/state").get("state", "unknown")
        approvals = self._request("GET", "/api/approvals").get("pending", [])
        self.state = state if state in {"idle", "donut", "sleepy", "thinking", "speaking"} else "unknown"
        self.pending = [p["id"] for p in approvals if isinstance(p, dict) and isinstance(p.get("id"), str)]
        self.connected = True
        self.error = ""

    def observe_event(self, event):
        if not self._enabled() or not isinstance(event, dict):
            return None
        payload = event.get("payload", {})
        if not isinstance(payload, dict) or payload.get("label") == "acerola_orion" or payload.get("source") == "acerola_orion":
            return None
        kind = event.get("kind")
        if kind not in {"bubble", "state_changed", "cancelled", "done", "error"}:
            return None
        stamp = event.get("ts")
        try:
            if isinstance(stamp, str):
                dt = datetime.fromisoformat(stamp)
                stamp = (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).timestamp()
            elif isinstance(stamp, bool) or not isinstance(stamp, (float, int)):
                return None
            if not math.isfinite(stamp):
                return None
        except (ValueError, OverflowError):
            return None
        if kind == "state_changed":
            state = payload.get("to", payload.get("state"))
            if state in {"idle", "donut", "sleepy", "thinking", "speaking"}:
                self.state = state
        self.last_event = {"kind": kind, "ts": float(stamp)}
        if kind == "bubble" and not self.muted and self._host is not None:
            self._host.ui_call(lambda: self._host.flash_hud_toast("Shinobu: bubble"))
        return dict(self.last_event)

    def read_events(self):
        if not self._enabled():
            return
        conn, headers = self._connection()
        try:
            conn.request("GET", "/events", headers=headers)
            response = conn.getresponse()
            if response.status in {401, 403}:
                raise PermissionError(f"Shinobu HTTP {response.status}")
            if response.status != 200:
                raise ConnectionError(f"Shinobu events HTTP {response.status}")
            deadline = time.monotonic() + 0.5
            data = []
            size = 0
            while not self._stop.is_set() and self._enabled() and time.monotonic() < deadline:
                line = response.readline(65537)
                if not line:
                    break
                size += len(line)
                if size > 65536:
                    raise ValueError("Shinobu SSE frame exceeds limit")
                line = line.decode("utf-8").rstrip("\r\n")
                if not line:
                    if data:
                        self.observe_event(json.loads("\n".join(data)))
                    data, size = [], 0
                elif line.startswith("data:"):
                    data.append(line[5:].lstrip(" "))
        except TimeoutError:
            # A quiet SSE connection routinely has no data within the UI budget.
            return
        finally:
            conn.close()

    def _observe(self):
        while not self._stop.is_set() and self._enabled():
            try:
                self.poll_once()
                self.read_events()
            except (OSError, ValueError, http.client.HTTPException) as exc:
                self.connected = False
                error = type(exc).__name__
                if self.error != error:
                    logger.warning("Shinobu observation unavailable: %s", error)
                self.error = error
                if isinstance(exc, PermissionError):
                    return
            if self._host is not None and not self._stop.is_set():
                self._host.ui_call(self._refresh_ui)
            self._stop.wait(1.0)

    def _start_observer(self):
        self._thread = threading.Thread(target=self._observe, name="orion-shinobu", daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        current = threading.current_thread()
        for attr in ("_thread", "_bubble_thread"):
            thread = getattr(self, attr, None)
            if thread is not None and thread is not current:
                thread.join(timeout=2)

    def toggle_mute(self):
        self.muted = not self.muted
        self._refresh_ui()

    def header_badge(self):
        return f"Shinobu: {self.state if self.connected else 'offline'} | pending {len(self.pending)}" + (" | muted" if self.muted else "")

    def radar_markers(self):
        if not self.connected or self.last_event is None:
            return []
        age = max(0.0, time.time() - self.last_event["ts"])
        return [{"fraction": min(.99, max(.01, age / 250)), "tag": "Shinobu event age", "color": "#d6a3ff"}]

    def _send_radar_bubble(self, payload, recorded_key):
        try:
            self._request("POST", "/api/bubble", payload)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            self.connected = False
            logger.debug("Shinobu radar bubble skipped: %s", type(exc).__name__)
            return False
        with self._bubble_lock:
            self._last_bubble = time.monotonic()
            self._radar_key = recorded_key
        return True

    def _run_bubble_worker(self, payload, recorded_key):
        try:
            self._send_radar_bubble(payload, recorded_key)
        finally:
            with self._bubble_lock:
                self._bubble_inflight = False

    def on_radar_state_changed(self, state):
        if not self._enabled() or not self.connected or not self.endpoint_path.is_file():
            return
        key = (state.phase, state.pricing_tier)
        with self._bubble_lock:
            if key == self._radar_key:
                return
            now = time.monotonic()
            if self.muted or now - self._last_bubble < 60:
                self._radar_key = key
                return
            if self._bubble_inflight or self._stop.is_set():
                return
            # Only fixed state labels leave Orion; never send titles or detail text.
            phase = state.phase if state.phase in {"empty", "active", "hot", "warning", "cold"} else "unknown"
            payload = {"text": f"Orion radar: {phase}; context {max(0, int(state.context_tokens))}",
                       "source": "external", "label": "acerola_orion", "respect_quiet": True}
            if self._host is not None:
                self._bubble_inflight = True
                thread = threading.Thread(
                    target=self._run_bubble_worker, args=(payload, key),
                    name="orion-shinobu-bubble", daemon=True,
                )
                self._bubble_thread = thread
                thread.start()
                return
        self._send_radar_bubble(payload, key)

    def decide_pending(self, approval_id, approved):
        if not self._enabled():
            return {}
        if approval_id not in self.pending or not approval_id or "/" in approval_id or type(approved) is not bool:
            raise ValueError("Select a pending approval and an explicit decision")
        return self._request("POST", "/api/approvals/" + quote(approval_id, safe="") + "/decide",
                             {"approved": approved, "actor": "acerola_orion"})

    def cancel_generation(self):
        return self._request("POST", "/api/chat/cancel", {})

    def _remember_frame(self, frame):
        self._frame = frame

    def _select_tab(self):
        if self._status_label is None:
            from tkinter import ttk

            self._status_label = ttk.Label(self._frame)
            self._status_label.pack(anchor="w", padx=12, pady=12)
            self._pending_box = ttk.Combobox(self._frame, state="readonly")
            self._pending_box.pack(anchor="w", padx=12)
            self._mute_button = ttk.Button(self._frame, text="Mute bubbles", command=self.toggle_mute)
            self._mute_button.pack(anchor="w", padx=12, pady=6)
            for text, approved in (("Approve pending", True), ("Reject pending", False)):
                ttk.Button(self._frame, text=text,
                           command=lambda a=approved: self._manual_decision(a)).pack(anchor="w", padx=12, pady=6)
            ttk.Button(self._frame, text="Cancel generation",
                       command=lambda: self._host.run_action("Cancel Shinobu generation", self.cancel_generation)).pack(anchor="w", padx=12, pady=6)
        self._refresh_ui()

    def _manual_decision(self, approved):
        approval_id = self._pending_box.get()
        self._host.run_action("Decide Shinobu approval", lambda: self.decide_pending(approval_id, approved))

    def _refresh_ui(self):
        if self._status_label is not None:
            self._status_label.configure(text=self.header_badge() + (f" | {self.error}" if self.error else ""))
            self._pending_box.configure(values=tuple(self.pending))
            self._mute_button.configure(text="Resume bubbles" if self.muted else "Mute bubbles")
        if self._host is not None:
            self._host.refresh_header_badge()
            self._host.redraw_radar_bar()

    def register_ui(self, host):
        if not self._enabled():
            return
        self._host = host
        host.format_header_badge(self.header_badge)
        host.add_tab(self.name, "Shinobu", self._remember_frame, on_select=self._select_tab)
        host.add_tray_items(lambda: [("Resume Shinobu bubbles" if self.muted else "Mute Shinobu bubbles", self.toggle_mute)])
        host.add_radar_markers(self.radar_markers)
        host.on_radar_state_changed(self.on_radar_state_changed)
        host.app.bind("<Destroy>", lambda event: self.close() if event.widget is host.app else None, add="+")
        self._start_observer()
