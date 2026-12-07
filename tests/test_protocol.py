import gc
import hashlib
from contextlib import closing
from datetime import UTC, datetime
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def setUpModule():
    # Reclaim prior UI/DB test cycles on the main thread before ThreadingHTTPServer spawns worker threads.
    gc.collect()
def files_under(root):
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


class PulseTests(unittest.TestCase):
    def test_real_radar_metrics_and_no_plugin_hooks(self):
        from acerola_orion.protocol import collect_pulse
        from acerola_orion.rpc import RawProcEntry
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            logs = home / "brain/11111111-1111-1111-1111-111111111111/.system_generated/logs"
            logs.mkdir(parents=True)
            (logs / "transcript.jsonl").write_text(json.dumps({
                "type": "PLANNER_RESPONSE", "status": "DONE", "step_index": 1,
                "created_at": datetime.now(UTC).isoformat(), "input_tokens": 100000,
                "cache_read_tokens": 100000, "output_tokens": 10,
                "text": "private-dialogue", "password": "private-secret"}) + "\n", encoding="utf-8")
            before = files_under(home)
            with patch("acerola_orion.cache_radar.get_kernel", side_effect=AssertionError("No hooks")), \
                 patch("acerola_orion.rpc.snapshot_processes_fast", return_value=[
                     RawProcEntry(pid=12, ppid=99999, name="language_server.exe")]), \
                 patch("acerola_orion.rpc.is_mutex_held", return_value=True):
                pulse = collect_pulse(home).to_dict()
            self.assertEqual(pulse["context"]["tokens"], 200010)
            self.assertTrue(pulse["context"]["over_limit"])
            self.assertEqual(pulse["cache"]["hit_rate"], .5)
            if sys.platform == "win32":
                self.assertEqual(pulse["guard"]["orphans"], 1)
                self.assertTrue(pulse["guard"]["running"])
            self.assertEqual(files_under(home), before)
            self.assertNotIn("private-", json.dumps(pulse))

    def test_active_wal_files_and_corrupt_database_never_written(self):
        from acerola_orion.protocol import collect_pulse
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with closing(sqlite3.connect(home / "ledger.db")) as writer:
                writer.execute("PRAGMA journal_mode=WAL")
                writer.execute("CREATE TABLE session_index(title TEXT)")
                writer.commit()
                writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                writer.execute("INSERT INTO session_index VALUES('private-dialogue')")
                writer.commit()
                before = files_under(home)
                pulse = collect_pulse(home).to_dict()
                self.assertEqual(pulse["ledger"]["status"], "checkpointed")
                self.assertEqual(pulse["ledger"]["sessions"], 0)
                self.assertEqual(files_under(home), before)
            (home / "ledger.db").write_bytes(b"invalid database")
            before = files_under(home)
            self.assertEqual(collect_pulse(home).ledger["status"], "unavailable")
            self.assertEqual(files_under(home), before)

    def test_absent_home_and_existing_ledger_are_read_only(self):
        from acerola_orion.protocol import collect_pulse
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "absent"
            pulse = collect_pulse(home).to_dict()
            self.assertFalse(home.exists())
            self.assertEqual(pulse["schema"], "orion.pulse.v1")
            home.mkdir()
            with closing(sqlite3.connect(home / "ledger.db")) as db:
                db.executescript("CREATE TABLE session_index(title TEXT);"
                                 "INSERT INTO session_index VALUES('private-dialogue');"
                                 "CREATE TABLE step_ledger(secret TEXT);"
                                 "CREATE TABLE quota_snapshots(secret TEXT);")
            (home / "eoq_guard_config.json").write_text(json.dumps({
                "enabled": False, "unattended_mode": True,
                "deferred_log_path": "private-path", "password": "private-secret"}), encoding="utf-8")
            before = files_under(home)
            real_connect = sqlite3.connect
            def readonly_connection(*args, **kwargs):
                conn = real_connect(*args, **kwargs)
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute("CREATE TABLE forbidden_write(value TEXT)")
                return conn
            with patch("acerola_orion.protocol.sqlite3.connect", side_effect=readonly_connection) as connect:
                pulse = collect_pulse(home).to_dict()
            self.assertIn("mode=ro", connect.call_args.args[0])
            self.assertTrue(connect.call_args.kwargs["uri"])
            self.assertEqual(pulse["ledger"]["sessions"], 1)
            self.assertTrue(pulse["eoq"]["unattended"]["enabled"])
            self.assertEqual(before, files_under(home))
            text = json.dumps(pulse)
            for secret in ("private-dialogue", "private-path", "private-secret", str(home)):
                self.assertNotIn(secret, text)

    def test_cli_never_discovers_plugins_even_when_enabled(self):
        from acerola_orion.__main__ import main
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as tmp, \
             patch("acerola_orion.__main__.get_kernel", side_effect=AssertionError("No discovery")), \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["pulse", "--json", "--home", tmp]), 0)
            self.assertEqual(json.loads(output.getvalue())["schema"], "orion.pulse.v1")

    def test_fresh_process_does_not_enumerate_optional_entry_points(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = '''
import sys
from unittest.mock import patch
with patch('importlib.metadata.entry_points', side_effect=AssertionError('unexpected discovery')):
    from acerola_orion.__main__ import main
    assert main(['pulse', '--json', '--home', sys.argv[1]]) == 0
assert 'acerola_orion.plugins' not in sys.modules
'''
            env = dict(os.environ, ACEROLA_ORION_DISABLE_PLUGINS='', PYTHONDONTWRITEBYTECODE='1')
            result = subprocess.run([sys.executable, '-B', '-c', code, tmp], env=env,
                                    cwd=ROOT, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_cli_and_full_mcp_handshake_without_plugin_discovery_or_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "absent"
            env = dict(os.environ, ACEROLA_ORION_HOME=str(home),
                       ACEROLA_ORION_DISABLE_PLUGINS="1", PYTHONDONTWRITEBYTECODE="1")
            def run(*args, input=None):
                return subprocess.run([sys.executable, "-B", "-m", "acerola_orion", *args],
                                      input=input, text=True, encoding="utf-8", capture_output=True,
                                      cwd=ROOT, env=env, timeout=20)
            cli = run("pulse", "--json", "--home", str(home))
            self.assertEqual(cli.returncode, 0, cli.stderr)
            self.assertEqual(json.loads(cli.stdout)["schema"], "orion.pulse.v1")
            messages = [
                {"id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                {"method": "notifications/initialized"},
                {"id": 2, "method": "ping"}, {"id": 3, "method": "tools/list"},
                {"id": 4, "method": "tools/call", "params": {"name": "orion_pulse", "arguments": {}}},
                {"id": 5, "method": "tools/call", "params": {"name": "orion_eoq_status"}},
                {"id": 6, "method": "tools/call", "params": {"name": "write"}},
            ]
            ndjson = "\n".join(json.dumps(dict(jsonrpc="2.0", **m)) for m in messages) + "\n"
            mcp = run("mcp", "--read-only", input=ndjson)
            self.assertEqual(mcp.returncode, 0, mcp.stderr)
            replies = [json.loads(line) for line in mcp.stdout.splitlines()]
            self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4, 5, 6])
            self.assertEqual(replies[0]["result"]["protocolVersion"], "2024-11-05")
            self.assertEqual({t["name"] for t in replies[2]["result"]["tools"]},
                             {"orion_pulse", "orion_eoq_status"})
            for reply in replies[3:5]:
                self.assertFalse(reply["result"].get("isError", False))
                self.assertIsInstance(json.loads(reply["result"]["content"][0]["text"]), dict)
            self.assertIn("error", replies[-1])
            rejected = run("mcp")
            self.assertNotEqual(rejected.returncode, 0)
            self.assertEqual(rejected.stdout, "")
            self.assertFalse(home.exists())
            home.mkdir()
            with closing(sqlite3.connect(home / "ledger.db")) as db:
                db.executescript("CREATE TABLE session_index(title TEXT);"
                                 "INSERT INTO session_index VALUES('private-dialogue');")
            before = files_under(home)
            existing = run("mcp", "--read-only", input=ndjson)
            self.assertEqual(existing.returncode, 0, existing.stderr)
            self.assertNotIn("private-dialogue", existing.stdout)
            self.assertEqual(files_under(home), before)

    def test_mcp_rejects_malformed_messages_and_nonempty_tool_arguments(self):
        from acerola_orion.protocol import serve_mcp
        requests = ['{', '[]', '{"jsonrpc":"2.0","id":1,"method":"tools/call",'
                    '"params":{"name":"orion_pulse","arguments":{"path":"x"}}}',
                    '{"jsonrpc":"2.0","id":2,"method":"unknown"}',
                    '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":[]}}']
        output = io.StringIO()
        serve_mcp(stdin=io.StringIO("\n".join(requests)), stdout=output)
        self.assertEqual([json.loads(l)["error"]["code"] for l in output.getvalue().splitlines()],
                         [-32700, -32600, -32602, -32601, -32602])
