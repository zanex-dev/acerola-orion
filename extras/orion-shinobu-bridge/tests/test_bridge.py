import gc
import hashlib
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


def setUpModule():
    # Reclaim prior UI/DB test cycles on the main thread before ThreadingHTTPServer spawns worker threads.
    gc.collect()
def files_under(root):
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


class BridgeTests(unittest.TestCase):
    def setUp(self):
        from orion_shinobu_bridge.plugins.shinobu_bridge import ShinobuBridgePlugin
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.posts = []
        self.events = []
        posts, events = self.posts, self.events

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_GET(self):
                if self.headers.get("Authorization") != "Bearer test-local":
                    self.send_error(401)
                    return
                if self.path == "/events":
                    body = (": connected\n\n" + "".join("data: " + json.dumps(e) + "\n\n" for e in events)).encode()
                else:
                    body = json.dumps({"/state": {"state": "thinking", "mood": "calm"},
                                       "/api/approvals": {"pending": [{"id": "a-1"}], "count": 1}}[self.path]).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                posts.append((self.path, body))
                payload = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.shutdown)
        (self.home / "runtime").mkdir()
        self.endpoint = self.home / "runtime/endpoint.json"
        self.endpoint.write_text(json.dumps({"host": "127.0.0.1", "port": self.server.server_port,
                                             "url": f"http://127.0.0.1:{self.server.server_port}",
                                             "token": "test-local"}), encoding="utf-8")
        self.env = patch.dict(os.environ, {"ACEROLA_ORION_DISABLE_PLUGINS": "0",
                                          "ACEROLA_ORION_DISABLED_PLUGINS": ""})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.plugin = ShinobuBridgePlugin(self.home)
        self.addCleanup(self.plugin.close)

    def test_nonloopback_rejected_before_any_connection(self):
        for host in ("example.com", "127.0.0.2", "127.0.0.1.evil", "localhost@evil", "LOCALHOST "):
            self.endpoint.write_text(json.dumps({"host": host, "port": 80, "token": "x"}), encoding="utf-8")
            with self.subTest(host=host), patch("http.client.HTTPConnection") as connection:
                with self.assertRaises(ValueError):
                    self.plugin.poll_once()
                connection.assert_not_called()

    def test_endpoint_url_cannot_bypass_host_and_ipv6_is_loopback(self):
        for url in ("http://example.com:80", "http://127.0.0.1:80/path", "https://127.0.0.1:80", 1):
            self.endpoint.write_text(json.dumps({"host": "127.0.0.1", "port": 80, "url": url, "token": "x"}), encoding="utf-8")
            with self.subTest(url=url), patch("http.client.HTTPConnection") as connection:
                with self.assertRaises(ValueError):
                    self.plugin.poll_once()
                connection.assert_not_called()
        self.endpoint.write_text(json.dumps({"host": "::1", "port": 80, "url": "http://[::1]:80", "token": "x"}), encoding="utf-8")
        with patch("http.client.HTTPConnection") as connection:
            self.plugin._connection()
            connection.assert_called_once_with("::1", 80, timeout=.25)

    def test_offline_background_observer_does_not_block_header_or_build_tab(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        def unreachable():
            entered.set()
            release.wait(2)
            raise ConnectionError("mock offline")
        host = Mock()
        host.ui_call.side_effect = lambda fn: fn()
        with patch.object(self.plugin, "poll_once", side_effect=unreachable), \
             self.assertLogs("orion_shinobu_bridge.plugins.shinobu_bridge", level="WARNING"):
            self.plugin.register_ui(host)
            self.assertTrue(entered.wait(1))
            started = time.perf_counter()
            self.assertIn("offline", self.plugin.header_badge())
            self.assertLess(time.perf_counter() - started, .005)
            self.assertIsNone(self.plugin._status_label)
            release.set()
            self.plugin._thread.join(.05)
            self.plugin.close()
        self.assertEqual(self.plugin.error, "ConnectionError")

    def test_endpoint_discovery_and_localhost_normalization(self):
        from orion_shinobu_bridge.plugins.shinobu_bridge import ShinobuBridgePlugin
        with patch.dict(os.environ, {"SHINOBU_HOME": str(self.home)}):
            self.assertEqual(ShinobuBridgePlugin().endpoint_path, self.endpoint)
        with patch.dict(os.environ, {"SHINOBU_HOME": "", "SHINOBU_SUITE_HOME": str(self.home)}):
            self.assertEqual(ShinobuBridgePlugin().endpoint_path, self.home / "shinobu/runtime/endpoint.json")
        data = json.loads(self.endpoint.read_text(encoding="utf-8"))
        data.update(host="localhost", url=f"http://localhost:{self.server.server_port}")
        self.endpoint.write_text(json.dumps(data), encoding="utf-8")
        self.plugin.poll_once()
        self.assertTrue(self.plugin.connected)
        self.assertEqual(self.plugin.pending, ["a-1"])
        self.assertEqual(self.posts, [])

    def test_radar_transition_cooldown_mute_and_no_reflected_content(self):
        from acerola_orion.cache_radar import CacheRadarState
        hot = CacheRadarState(phase="hot", conv_title="private-dialogue")
        cold = CacheRadarState(phase="cold")
        self.plugin.poll_once()
        with patch("orion_shinobu_bridge.plugins.shinobu_bridge.time.monotonic", return_value=100):
            self.plugin.on_radar_state_changed(hot)
            self.plugin.on_radar_state_changed(cold)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0][0], "/api/bubble")
        body = self.posts[0][1]
        self.assertEqual((body["source"], body["label"], body["respect_quiet"]),
                         ("external", "acerola_orion", True))
        self.assertNotIn("private-dialogue", json.dumps(body))
        self.plugin.toggle_mute()
        with patch("orion_shinobu_bridge.plugins.shinobu_bridge.time.monotonic", return_value=200):
            self.plugin.on_radar_state_changed(hot)
        self.assertEqual(len(self.posts), 1)
        self.plugin.toggle_mute()
        with patch("orion_shinobu_bridge.plugins.shinobu_bridge.time.monotonic", return_value=201):
            self.plugin.on_radar_state_changed(cold)
            self.plugin.on_radar_state_changed(cold)
        self.assertEqual(len(self.posts), 2)

    def test_offline_radar_transition_skips_run_action_and_preserves_cooldown(self):
        from acerola_orion.cache_radar import CacheRadarState
        hot = CacheRadarState(phase="hot")
        cold = CacheRadarState(phase="cold")
        host = Mock()
        self.plugin._host = host
        saved_endpoint = self.endpoint.read_text(encoding="utf-8")
        # 1) Offline before initial connection / missing endpoint: no exception, no run_action, no cooldown spent.
        self.endpoint.unlink()
        with patch("orion_shinobu_bridge.plugins.shinobu_bridge.time.monotonic", return_value=100):
            self.plugin.on_radar_state_changed(hot)
        host.run_action.assert_not_called()
        self.assertEqual(self.posts, [])
        self.assertEqual(self.plugin._last_bubble, float("-inf"))
        # Recover online and verify 1 second later (< 60s) still sends immediately without run_action.
        self.endpoint.write_text(saved_endpoint, encoding="utf-8")
        self.plugin.poll_once()
        with patch("orion_shinobu_bridge.plugins.shinobu_bridge.time.monotonic", return_value=101):
            self.plugin.on_radar_state_changed(hot)
            if self.plugin._bubble_thread is not None:
                self.plugin._bubble_thread.join(timeout=2)
        host.run_action.assert_not_called()
        self.assertEqual(len(self.posts), 1)
        last_sent = self.plugin._last_bubble
        # 2) Simulate sudden offline failure while connected=True: background worker degrades silently without consuming cooldown.
        with ThreadingHTTPServer(("127.0.0.1", 0), lambda *args: None) as dead_server:
            dead_port = dead_server.server_port
        self.endpoint.write_text(json.dumps({"host": "127.0.0.1", "port": dead_port, "token": "test-local"}), encoding="utf-8")
        with patch("orion_shinobu_bridge.plugins.shinobu_bridge.time.monotonic", return_value=200):
            self.plugin.on_radar_state_changed(cold)
            if self.plugin._bubble_thread is not None:
                self.plugin._bubble_thread.join(timeout=2)
        host.run_action.assert_not_called()
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.plugin._last_bubble, last_sent)
        self.assertFalse(self.plugin.connected)

    def test_sse_lt1_and_both_echo_markers(self):
        for marker in ({"label": "acerola_orion"}, {"source": "acerola_orion"}):
            self.assertIsNone(self.plugin.observe_event({"kind": "bubble", "payload": marker, "ts": 100.5}))
        for stamp in (100.5, "1970-01-01T00:01:40.500Z"):
            event = self.plugin.observe_event({"kind": "bubble", "payload": {"text": "private-dialogue"}, "ts": stamp})
            self.assertEqual(event["ts"], 100.5)
            self.assertNotIn("private-dialogue", json.dumps(event))
        self.events.extend([
            {"kind": "bubble", "payload": {"label": "acerola_orion"}, "ts": 200},
            {"kind": "state_changed", "payload": {"to": "speaking"}, "ts": "1970-01-01T00:03:21Z"},
        ])
        self.plugin.read_events()
        self.assertEqual(self.plugin.last_event["ts"], 201)
        self.assertEqual(self.plugin.state, "speaking")
        self.assertIsNone(self.plugin.observe_event({"kind": "bubble", "ts": "invalid"}))

    def test_lazy_ui_actions_only_after_explicit_click(self):
        host = Mock()
        host.run_action.side_effect = lambda _label, fn: fn()
        host.ui_call.side_effect = lambda fn: fn()
        self.plugin.register_ui(host)
        factory = host.add_tab.call_args.args[2]
        selected = host.add_tab.call_args.kwargs["on_select"]
        frame = Mock()
        factory(frame)
        with patch("tkinter.ttk.Label") as label, patch("tkinter.ttk.Button") as button, \
             patch("tkinter.ttk.Combobox") as combo:
            self.assertFalse(label.called)
            self.plugin.poll_once()
            selected()
            selected()
            self.assertEqual(label.call_count, 1)
            self.assertEqual(self.posts, [])
            combo.return_value.get.return_value = "a-1"
            commands = {c.kwargs["text"]: c.kwargs["command"] for c in button.call_args_list}
            commands["Approve pending"]()
            commands["Reject pending"]()
            commands["Cancel generation"]()
        self.assertEqual([p[0] for p in self.posts],
                         ["/api/approvals/a-1/decide", "/api/approvals/a-1/decide", "/api/chat/cancel"])
        self.assertEqual([p[1]["approved"] for p in self.posts[:2]], [True, False])
        tray = host.add_tray_items.call_args.args[0]
        tray()[0][1]()
        self.assertTrue(self.plugin.muted)

    def test_disable_switches_suppress_slots_and_all_network(self):
        from acerola_orion.cache_radar import CacheRadarState
        for variables in ({"ACEROLA_ORION_DISABLE_PLUGINS": "YES"},
                          {"ACEROLA_ORION_DISABLED_PLUGINS": " SHINOBU_BRIDGE "},
                          {"ACEROLA_ORION_DISABLED_PLUGINS": "ShinobuBridgePlugin"}):
            with self.subTest(variables=variables), patch.dict(os.environ, variables), \
                 patch("http.client.HTTPConnection") as connection:
                host = Mock()
                self.plugin.register_ui(host)
                self.plugin.poll_once()
                self.plugin.on_radar_state_changed(CacheRadarState(phase="hot"))
                self.plugin.cancel_generation()
                self.assertEqual(host.mock_calls, [])
                connection.assert_not_called()
class ShinobuPluginTests(unittest.TestCase):
    def test_no_shinobu_import_sensor_budget_and_tail_tools_leave_l0_untouched(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"shinobu_core": None}):
            module = importlib.import_module("orion_shinobu_bridge.bridges.shinobu")
            module = importlib.reload(module)
            plugin = module.OrionPlugin(home=Path(tmp))
            kernel = Mock()
            kernel.system_prefix = "frozen-l0-prefix"
            plugin.register_sensors(kernel)
            sensor = kernel.register_sensor.call_args.args[1]
            before = files_under(Path(tmp))
            for _ in range(20):
                started = time.perf_counter()
                events = sensor()
                self.assertLess(time.perf_counter() - started, .005)
                self.assertEqual(events[0]["payload"]["schema"], "orion.pulse.v1")
            @dataclass
            class ToolSpec:
                name: str
                description: str
                parameters: dict
                handler: object
            with patch.dict(sys.modules, {"shinobu_core.protocol.engine": SimpleNamespace(ToolSpec=ToolSpec)}):
                plugin.register_tools(kernel)
            tools = [c.args[0] for c in kernel.register_tool.call_args_list]
            self.assertEqual({t.name for t in tools}, {"orion_pulse_status", "orion_eoq_status"})
            for tool in tools:
                self.assertIsInstance(json.loads(tool.handler()), dict)
            self.assertEqual(kernel.system_prefix, "frozen-l0-prefix")
            self.assertEqual(before, files_under(Path(tmp)))
