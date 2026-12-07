# -*- coding: utf-8 -*-
"""
Unit tests for built-in optional plugin package `acerola_orion.plugins`
and the `tasks_board` plugin (`_helpers`, `workspace_prefs`, `task_board`, `tasks_plugin`).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from acerola_orion.plugins import _helpers, task_board, workspace_prefs
from acerola_orion.plugins.tasks_plugin import (
    TASKS_TAB_KEY,
    TASKS_TAB_TITLE,
    TasksPlugin,
)


class TestPluginHelpers(unittest.TestCase):
    def test_exports_and_no_private_symbols(self) -> None:
        expected = {
            "resolve_callable",
            "default_clipboard_writer",
            "default_ui_call",
            "ps_single_quote",
            "ps1_cli",
            "invoke_host_action",
        }
        self.assertEqual(set(_helpers.__all__), expected)
        self.assertFalse(hasattr(_helpers, "PRIV_EXT_KEY"))
        self.assertFalse(hasattr(_helpers, "extract_latest_log_endpoint"))

    def test_resolve_callable_and_invoke_host_action(self) -> None:
        class DummyHost:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def _px(self, n: int) -> int:
                return n * 2

            def run_action(self, label: str, fn):
                self.calls.append(label)
                return fn()

        host = DummyHost()
        fn = _helpers.resolve_callable(host, "px", "_px")
        self.assertIsNotNone(fn)
        self.assertEqual(fn(10), 20)
        self.assertIsNone(_helpers.resolve_callable(host, "missing_a", "missing_b"))

        res = _helpers.invoke_host_action(host, "demo", lambda: 42)
        self.assertEqual(res, 42)
        self.assertEqual(host.calls, ["demo"])
        self.assertEqual(_helpers.invoke_host_action(object(), "inline", lambda: "ok"), "ok")

    def test_ps_helpers_and_ui_fallbacks(self) -> None:
        quoted = _helpers.ps_single_quote("C:\\a'b\r\n")
        self.assertEqual(quoted, "'C:\\a''b'")
        snippet = _helpers.ps1_cli("python.exe", Path("C:/work/demo"), "status --json")
        self.assertIn("Set-Location -LiteralPath 'C:\\work\\demo'", snippet)
        self.assertIn("& 'python.exe' -m acerola_orion status --json", snippet)

        events: list[str] = []

        class FakeWidget:
            def clipboard_clear(self) -> None:
                events.append("clear")

            def clipboard_append(self, val: str) -> None:
                events.append(f"append:{val}")

            def update_idletasks(self) -> None:
                events.append("update")

            def after(self, delay: int, cb) -> None:
                events.append(f"after:{delay}")
                cb()

        class FakeHud:
            def flash_toast(self, msg: str, duration_sec: float = 2.0) -> None:
                events.append(f"toast:{msg}:{duration_sec}")

        w = FakeWidget()
        logs: list[str] = []
        writer = _helpers.default_clipboard_writer(w, log_fn=logs.append, hud_getter=lambda: FakeHud())
        self.assertEqual(writer("  hello  ", toast="ok", console_msg="logged"), "hello")
        self.assertEqual(writer("   "), "")
        self.assertIn("append:hello", events)
        self.assertIn("toast:ok:2.0", events)
        self.assertEqual(logs, ["logged"])

        ran: list[bool] = []
        _helpers.default_ui_call(w)(lambda: ran.append(True))
        self.assertEqual(ran, [True])


class TestWorkspacePrefs(unittest.TestCase):
    def test_crud_and_privacy_isolation(self) -> None:
        store: dict = {"keep_me": "untouched"}

        def fake_load() -> dict:
            return dict(store)

        def fake_update(mutator) -> dict:
            mutator(store)
            return dict(store)

        with tempfile.TemporaryDirectory() as td:
            ws_a = str(Path(td) / "proj_a")
            ws_b = str(Path(td) / "proj_b")
            os.makedirs(ws_a, exist_ok=True)
            os.makedirs(ws_b, exist_ok=True)

            with (
                patch.object(workspace_prefs, "load_app_config", side_effect=fake_load),
                patch.object(workspace_prefs, "update_app_config", side_effect=fake_update),
            ):
                # Explicit save with valid + sensitive paths + duplicate
                home_dir = Path.home()
                res_save = workspace_prefs.save_task_workspaces(
                    [ws_a, ws_a, str(home_dir), str(home_dir / "Pictures"), str(Path(td) / ".user_uploaded")]
                )
                self.assertTrue(res_save["ok"])
                self.assertEqual(res_save["workspaces"], [os.path.abspath(ws_a)])
                self.assertEqual(len(res_save["rejected"]), 3)
                self.assertEqual(store["keep_me"], "untouched")

                # Add second workspace + dedup check
                res_add = workspace_prefs.add_task_workspace(ws_b)
                self.assertTrue(res_add["ok"])
                self.assertTrue(res_add["added"])
                self.assertEqual(len(res_add["workspaces"]), 2)

                res_dup = workspace_prefs.add_task_workspace(ws_b)
                self.assertTrue(res_dup["ok"])
                self.assertFalse(res_dup["added"])

                # Remove first workspace
                res_rm = workspace_prefs.remove_task_workspace(ws_a)
                self.assertTrue(res_rm["ok"])
                self.assertTrue(res_rm["removed"])
                self.assertEqual(res_rm["workspaces"], [os.path.abspath(ws_b)])

                # Empty list stays explicit [] (does not fall back to defaults)
                res_empty = workspace_prefs.save_task_workspaces([])
                self.assertTrue(res_empty["ok"])
                self.assertEqual(res_empty["workspaces"], [])
                self.assertEqual(workspace_prefs.get_task_workspaces(), [])

                # Control char and root directory rejected
                bad_ctrl = workspace_prefs.add_task_workspace("C:\\bad\npath")
                self.assertFalse(bad_ctrl["ok"])
                root_dir = Path(os.path.abspath(ws_a)).anchor
                bad_root = workspace_prefs.add_task_workspace(root_dir)
                self.assertFalse(bad_root["ok"])


class TestTaskBoardEngine(unittest.TestCase):
    def test_scan_packs_checkpoints_and_limits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "demo_ws"
            pack_dir = ws / ".agents" / "tasks" / "20261125_1900_demo"
            ckpt_dir = ws / ".agents" / "checkpoints"
            pack_dir.mkdir(parents=True, exist_ok=True)
            ckpt_dir.mkdir(parents=True, exist_ok=True)

            (pack_dir / "T01_init.md").write_text("# T01\n", encoding="utf-8")
            (pack_dir / "T02_next.md").write_text("# T02\n", encoding="utf-8")
            (pack_dir / "PLAN.md").write_text(
                "\n".join(
                    [
                        "# 任务包：白帽插件迁移演练",
                        "- 任务包ID：`20261125_1900_demo`",
                        "- 创建时间：`2026-11-25 19:00`",
                        "- 总目标：验证只读任务看板解析",
                        "",
                        "## 任务进度表",
                        "| 状态 | 编号 | 任务卡 | 依赖 | 并行组 | 建议模型 | 一句话目标 |",
                        "|---|---|---|---|---|---|---|",
                        "| [x] | T01 | `T01_init.md` | - | P1 | high | 初始化目录 |",
                        "| [ ] | T02 | `T02_next.md` | T01 | P2 | standard | 迁入核心模块 |",
                        "| [ ] | T03 | `T03_final.md` | T02 | P3 | standard | 端到端收口 |",
                    ]
                ),
                encoding="utf-8",
            )

            (ckpt_dir / "handoff_20261125_1910_demo.md").write_text(
                "\n".join(
                    [
                        "# 阶段交接单：白帽底座迁入",
                        "- 落盘时间：2026-11-25 19:10 | 收口水位：112K",
                        "- 来源会话：12345678-abcd-ef00-1111-222233334444",
                        "",
                        "## 4. 下一窗口直接启动指令",
                        "> 请读取交接单继续推进 T02 迁移。",
                    ]
                ),
                encoding="utf-8",
            )
            (ckpt_dir / "cold_rescue_20261125_1912.md").write_text(
                "# 冷窗急救：状态保存\n\n## 4. 启动指令\n```\n继续恢复现场\n```\n",
                encoding="utf-8",
            )
            # Oversized markdown file should be skipped with warning
            (ckpt_dir / "oversized.md").write_bytes(b"a" * (task_board.MAX_MD_FILE_BYTES + 16))

            snap = task_board.scan_task_board([ws, Path.home() / "Pictures"])
            self.assertEqual(len(snap.workspaces), 1)
            self.assertEqual(len(snap.packs), 1)
            pack = snap.packs[0]
            self.assertEqual(pack.pack_id, "20261125_1900_demo")
            self.assertEqual(pack.title, "白帽插件迁移演练")
            self.assertEqual((pack.done_count, pack.total_count, pack.ready_count), (1, 3, 1))

            by_id = {c.task_id: c for c in pack.tasks}
            self.assertEqual(by_id["T01"].status, "done")
            self.assertFalse(by_id["T01"].is_ready)
            self.assertTrue(by_id["T02"].is_ready)
            self.assertEqual(by_id["T02"].blocked_by, [])
            self.assertFalse(by_id["T03"].is_ready)
            self.assertEqual(by_id["T03"].blocked_by, ["T02"])
            self.assertIn("T02", by_id["T02"].execute_prompt)

            by_name = {c.filename: c for c in snap.checkpoints}
            self.assertEqual(set(by_name.keys()), {"handoff_20261125_1910_demo.md", "cold_rescue_20261125_1912.md"})
            self.assertEqual(by_name["handoff_20261125_1910_demo.md"].kind, "handoff")
            self.assertEqual(by_name["handoff_20261125_1910_demo.md"].watermark, "112K")
            self.assertEqual(
                by_name["handoff_20261125_1910_demo.md"].resume_prompt,
                "请读取交接单继续推进 T02 迁移。",
            )
            self.assertEqual(by_name["cold_rescue_20261125_1912.md"].kind, "cold_rescue")
            self.assertEqual(by_name["cold_rescue_20261125_1912.md"].resume_prompt, "继续恢复现场")

            # Expect warnings for Pictures privacy skip and oversized markdown
            self.assertTrue(any("隐私隔离" in w for w in snap.warnings))
            self.assertTrue(any("超大 Markdown" in w for w in snap.warnings))

            # Prompt builders
            self.assertIn("task-decomposer", task_board.build_decompose_prompt(ws, "新增导出"))
            self.assertIn("stage-handoff", task_board.build_handoff_prompt(ws, "阶段收口"))

    def test_parse_depends_ranges_and_real_world_formats(self) -> None:
        parse = task_board._parse_depends_cell
        # Range syntaxes (tilde, fullwidth tilde, hyphen with prefix, en/em dash, dots, CJK, spaces, backticks)
        expected_1_to_4 = ["T01", "T02", "T03", "T04"]
        for expr in (
            "T01~T04",
            "T01 ~ T04",
            "`T01` ~ `T04`",
            "T01～T04",
            "T01~04",
            "T01-T04",
            "T01 - T04",
            "T01–T04",
            "T01—T04",
            "T01..T04",
            "T01...T04",
            "T01至T04",
            "T01 到 T04",
            "T01 to T04",
            "T01~T04 全部 [x]",
            "T01~T04（全部）",
            "全部（T01~T04）",
        ):
            self.assertEqual(parse(expr), expected_1_to_4, f"failed for {expr!r}")

        # Mixed ranges, connectors, annotations, zero-padding preservation
        self.assertEqual(parse("T01~T03, T05 + T07-T08 & T10 和 T11"), ["T01", "T02", "T03", "T05", "T07", "T08", "T10", "T11"])
        self.assertEqual(parse("T01（核心），T02 (待验证)"), ["T01", "T02"])
        self.assertEqual(parse("T1~T3"), ["T1", "T2", "T3"])
        self.assertEqual(parse("T001~T003"), ["T001", "T002", "T003"])

        # No-dependency phrasings
        for empty_expr in ("", "-", "—", "无", "无依赖", "暂无", "None", "无（P1 可并行）", "None (parallel)"):
            self.assertEqual(parse(empty_expr), [], f"expected empty for {empty_expr!r}")

        # Safety guards: hyphenated subtask IDs, mismatched prefix, reversed/excessive range, standalone modifier fail closed
        self.assertEqual(parse("T1-2"), ["T1-2"])
        self.assertEqual(parse("PHASE-1"), ["PHASE-1"])
        self.assertEqual(parse("T01-A03"), ["T01-A03"])
        self.assertEqual(parse("T04~T01"), ["T04~T01"])
        self.assertEqual(parse("T01~T9999"), ["T01~T9999"])
        self.assertEqual(parse("全部"), ["全部"])

    def test_scan_pack_unlocks_range_dependency_and_markdown_link(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "range_ws"
            pack_dir = ws / ".agents" / "tasks" / "20261129_0400_range_demo"
            pack_dir.mkdir(parents=True, exist_ok=True)
            for name in ("T01.md", "T02.md", "T03.md", "T04.md"):
                (pack_dir / name).write_text(f"# {name}\n", encoding="utf-8")
            (pack_dir / "PLAN.md").write_text(
                "\n".join(
                    [
                        "# PLAN — 区间依赖解析验证",
                        "| 状态 | 编号 | 任务卡 | 依赖 | 并行组 | 建议模型 | 一句话目标 |",
                        "|---|---|---|---|---|---|---|",
                        "| [x] | **T01** | [T01.md](T01.md) | 无（P1） | P1 | Flash | 卡一 |",
                        "| [x] | T02 | [T02.md](T02.md) | 无 | P1 | Flash | 卡二 |",
                        "| [x] | T03 | [T03.md](T03.md) | 无 | P1 | Flash | 卡三 |",
                        "| [ ] | T04 | [T04.md](T04.md) | T01~T03 | P2 | Flash | 终检卡 |",
                    ]
                ),
                encoding="utf-8",
            )
            snap = task_board.scan_task_board([ws])
            self.assertEqual(len(snap.packs), 1)
            pack = snap.packs[0]
            self.assertEqual((pack.done_count, pack.total_count, pack.ready_count), (3, 4, 1))
            by_id = {c.task_id: c for c in pack.tasks}
            self.assertIn("T01", by_id)
            self.assertEqual(by_id["T01"].filename, "T01.md")
            self.assertTrue(by_id["T01"].file_path.endswith("T01.md"))
            self.assertEqual(by_id["T04"].depends_on, ["T01", "T02", "T03"])
            self.assertEqual(by_id["T04"].blocked_by, [])
            self.assertTrue(by_id["T04"].is_ready)


class TestTaskBoardLiveEngine(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name)
        pack_dir = self.workspace / ".agents" / "tasks" / "live_demo"
        pack_dir.mkdir(parents=True)
        self.plan = pack_dir / "PLAN.md"
        self.plan.write_text(
            "# 实时任务包\n"
            "| 状态 | 编号 | 任务卡 | 依赖 | 并行组 | 建议模型 | 一句话目标 |\n"
            "|---|---|---|---|---|---|---|\n"
            "| [x] | T01 | T01.md | - | P1 | high | 已验收 |\n"
            "| [ ] | T02 | T02.md | T01 | P2 | high | 运行中 |\n"
            "| [ ] | T03 | T03.md | T02 | P3 | high | 等待 |\n"
            "| [ ] | T04 | T04.md | - | P3 | high | 等待 |\n",
            encoding="utf-8",
        )
        self.live_json = pack_dir / ".task_live.json"
        self.live_log = pack_dir / ".task_live.log"
        self.live_json.write_text(
            json.dumps(
                {
                    "status": "running", "pid": 123, "active_card": "T02", "phase": "verify",
                    "attempt": 2, "max_attempts": 3, "last_activity": "正在运行单测",
                    "updated_at": 1700000020.0, "live_log": str(self.workspace / "untrusted.log"),
                    "completed_cards": {"T01": "worker_failed", "T03": "worker_done", "T04": "worker_failed"},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.live_log.write_text("最新动作\n", encoding="utf-8")
        for i, path in enumerate((self.plan, self.live_json, self.live_log)):
            os.utime(path, (1700000000.0 + i, 1700000000.0 + i))

    def test_running_pack_reads_metadata_and_only_uses_sibling_log(self) -> None:
        with patch.object(task_board, "_is_pid_alive", return_value=True) as pid_alive:
            pack = task_board.scan_task_board([self.workspace]).packs[0]
        pid_alive.assert_called_once_with(123)
        self.assertEqual((pack.live_status, pack.live_card_id, pack.live_phase), ("running", "T02", "verify"))
        self.assertEqual((pack.live_attempt, pack.live_activity), ("2/3", "正在运行单测"))
        self.assertEqual(pack.live_updated_at, 1700000020.0)
        self.assertEqual(pack.live_log_path, str(self.live_log))
        self.assertEqual(pack.mtime, self.live_log.stat().st_mtime)
        self.assertEqual((pack.tasks[1].live_state, pack.tasks[1].live_detail), ("running", "正在运行单测"))

    def test_dead_pid_changes_only_in_memory(self) -> None:
        paths = (self.plan, self.live_json, self.live_log)
        before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in paths]
        before_entries = set(self.plan.parent.iterdir())
        with patch.object(task_board, "_is_pid_alive", return_value=False):
            pack = task_board.scan_task_board([self.workspace]).packs[0]
        self.assertEqual(pack.live_status, "interrupted")
        self.assertEqual(pack.tasks[1].live_state, "interrupted")
        self.assertEqual([(p.read_bytes(), p.stat().st_mtime_ns) for p in paths], before)
        self.assertEqual(set(self.plan.parent.iterdir()), before_entries)

    def test_worker_results_do_not_override_plan_acceptance_or_dependencies(self) -> None:
        with patch.object(task_board, "_is_pid_alive", return_value=True):
            pack = task_board.scan_task_board([self.workspace]).packs[0]
        accepted, active, pending_review, failed = pack.tasks
        self.assertEqual((accepted.status, accepted.live_state), ("done", ""))
        self.assertEqual(pending_review.live_state, "worker_done")
        self.assertEqual(failed.live_state, "worker_failed")
        self.assertEqual(pack.done_count, 1)
        self.assertEqual(pending_review.blocked_by, [active.task_id])

    def test_live_json_limit_and_invalid_payload(self) -> None:
        payload = self.live_json.read_bytes()
        at_limit = payload.ljust(65536, b" ")
        with patch.object(task_board, "_is_pid_alive", return_value=True) as pid_alive:
            self.live_json.write_bytes(at_limit)
            self.assertEqual(task_board.scan_task_board([self.workspace]).packs[0].live_status, "running")
            for invalid in (at_limit + b" ", b"[{}]", b"{invalid json"):
                with self.subTest(size=len(invalid)):
                    self.live_json.write_bytes(invalid)
                    self.assertEqual(task_board.scan_task_board([self.workspace]).packs[0].live_status, "")
        pid_alive.assert_called_once_with(123)

    def test_malformed_optional_fields_keep_valid_session_state(self) -> None:
        state = json.loads(self.live_json.read_text(encoding="utf-8"))
        state.update(updated_at=10**400, phase=["verify"], completed_cards={"T03": {}})
        self.live_json.write_text(json.dumps(state), encoding="utf-8")
        with patch.object(task_board, "_is_pid_alive", return_value=True):
            pack = task_board.scan_task_board([self.workspace]).packs[0]
        self.assertEqual((pack.live_status, pack.live_phase, pack.live_updated_at), ("running", "", 0.0))
        self.assertEqual(pack.tasks[2].live_state, "")

    def test_live_sidecars_cannot_escape_workspace(self) -> None:
        realpath = os.path.realpath

        def redirect_live_paths(path):
            if Path(path) in (self.live_json, self.live_log):
                return str(self.workspace.parent / Path(path).name)
            return realpath(path)

        with patch.object(task_board.os.path, "realpath", side_effect=redirect_live_paths):
            pack = task_board.scan_task_board([self.workspace]).packs[0]
            self.assertEqual((pack.live_status, pack.live_log_path), ("", ""))
            self.assertEqual(task_board.resolve_task_live_log(pack), "")

    def test_enhanced_live_json_parses_parallel_cards_alerts_and_details(self) -> None:
        self.live_json.write_text(
            json.dumps(
                {
                    "status": "running",
                    "pid": 123,
                    "active_card": "T03",
                    "phase": "verify",
                    "attempt": 3,
                    "max_attempts": 3,
                    "model": "gpt-6-astra",
                    "last_activity": "T03 正在跑单测",
                    "updated_at": 1700000050.0,
                    "active_cards": {
                        "T02": {
                            "phase": "build",
                            "attempt": 1,
                            "max_attempts": 3,
                            "model": "gpt-6.1-sol",
                            "gate_alerts": ["unplanned file touched: extra.py"],
                            "recent_actions": ["读取卡片", "修改 task_board.py"],
                        },
                        "T03": {
                            "phase": "verify",
                            "attempt": 3,
                            "max_attempts": 3,
                            "model": "gpt-6-astra",
                            "gate_alerts": [],
                            "recent_actions": ["切回兜底模型", "运行 unittest"],
                        },
                    },
                    "card_details": {
                        "T01": {
                            "status": "failed",
                            "model": "gpt-6.1-sol",
                            "attempt": 2,
                            "max_attempts": 3,
                            "gate_alerts": ["should not override accepted card"],
                        },
                        "T04": {
                            "status": "failed",
                            "phase": "failed",
                            "model": "gpt-6-astra",
                            "attempt": 3,
                            "max_attempts": 3,
                            "gate_alerts": ["max_added_lines exceeded (420 > 300)", "verify failed"],
                            "recent_actions": ["运行验收命令失败", "导出 T04_failed.diff"],
                            "summary": "验收命令返回非零退出码",
                        },
                    },
                    "completed_cards": {"T01": "failed", "T04": "failed"},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        with patch.object(task_board, "_is_pid_alive", return_value=True):
            pack = task_board.scan_task_board([self.workspace]).packs[0]

        accepted, card2, card3, failed = pack.tasks
        # Accepted [x] card stays clean
        self.assertEqual((accepted.status, accepted.live_state, accepted.live_model), ("done", "", ""))
        self.assertEqual(accepted.live_gate_alerts, [])

        # Parallel running cards keep independent model/attempt/phase/alerts/actions
        self.assertEqual((card2.live_state, card2.live_model, card2.live_attempt, card2.live_phase),
                         ("running", "gpt-6.1-sol", "1/3", "build"))
        self.assertEqual(card2.live_gate_alerts, ["unplanned file touched: extra.py"])
        self.assertEqual(card2.live_recent_actions, ["读取卡片", "修改 task_board.py"])
        self.assertEqual(card2.live_detail, "修改 task_board.py")

        self.assertEqual((card3.live_state, card3.live_model, card3.live_attempt, card3.live_phase),
                         ("running", "gpt-6-astra", "3/3", "verify"))
        self.assertEqual(card3.live_gate_alerts, [])
        self.assertEqual(card3.live_detail, "运行 unittest")

        # Finished failed card gets details from card_details
        self.assertEqual((failed.live_state, failed.live_model, failed.live_attempt, failed.live_phase),
                         ("worker_failed", "gpt-6-astra", "3/3", "failed"))
        self.assertEqual(len(failed.live_gate_alerts), 2)
        self.assertEqual(failed.live_detail, "验收命令返回非零退出码")
        self.assertEqual(failed.live_recent_actions, ["运行验收命令失败", "导出 T04_failed.diff"])

        card_dict = card2.to_dict()
        self.assertEqual(card_dict["live_model"], "gpt-6.1-sol")
        self.assertEqual(card_dict["live_attempt"], "1/3")
        self.assertEqual(card_dict["live_gate_alerts"], ["unplanned file touched: extra.py"])

    def test_enhanced_live_json_missing_context_and_malformed_nested_fields(self) -> None:
        self.live_json.write_text(
            json.dumps(
                {
                    "status": "failed",
                    "pid": 123,
                    "active_cards": ["not-a-dict"],
                    "card_details": {
                        "T02": {
                            "status": "missing_context",
                            "phase": "missing_context",
                            "model": "gpt-6.1-sol",
                            "attempt": 1,
                            "max_attempts": 3,
                            "gate_alerts": ["missing_context_report", 999, ""],
                            "recent_actions": ["a1", "a2", "a3", "a4", "a5", "a6"],
                        },
                        "T03": "bad-entry",
                    },
                    "completed_cards": {"T02": "missing_context"},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        with patch.object(task_board, "_is_pid_alive", return_value=False):
            pack = task_board.scan_task_board([self.workspace]).packs[0]

        card2 = pack.tasks[1]
        self.assertEqual(card2.live_state, "worker_failed")
        self.assertEqual(card2.live_phase, "missing_context")
        self.assertEqual(card2.live_model, "gpt-6.1-sol")
        self.assertEqual(card2.live_attempt, "1/3")
        self.assertEqual(card2.live_gate_alerts, ["missing_context_report"])
        self.assertEqual(card2.live_recent_actions, ["a2", "a3", "a4", "a5", "a6"])
        self.assertEqual(card2.live_detail, "a6")
        self.assertEqual(pack.tasks[2].live_state, "")

    def test_task_board_tab_live_formatters_render_model_attempt_alerts_and_emergency(self) -> None:
        from acerola_orion.plugins.task_board_tab import format_card_live_detail, format_card_live_status

        running_card = task_board.TaskCardItem(
            task_id="T02", status="pending", status_symbol="[ ]", filename="T02.md", file_path="",
            depends_on=[], parallel_group="P2", recommended_model="high", goal="实现功能",
            is_ready=True, blocked_by=[], execute_prompt="",
            live_state="running", live_phase="verify", live_model="gpt-6.1-sol",
            live_attempt="2/3", live_gate_alerts=["diff limit warning"],
            live_recent_actions=["改完代码", "跑单测中"], live_detail="跑单测中",
        )
        st_lbl, tag = format_card_live_status(running_card)
        self.assertIn("gpt-6.1-sol", st_lbl)
        self.assertIn("2/3", st_lbl)
        self.assertIn("验收中", st_lbl)
        self.assertIn("1告警", st_lbl)
        self.assertEqual(tag, "worker_failed")

        detail_txt, tone = format_card_live_detail(running_card)
        self.assertIn("gpt-6.1-sol", detail_txt)
        self.assertIn("2/3", detail_txt)
        self.assertIn("diff limit warning", detail_txt)
        self.assertIn("跑单测中", detail_txt)
        self.assertEqual(tone, "ACCENT_AMBER")

        failed_card = task_board.TaskCardItem(
            task_id="T04", status="pending", status_symbol="[ ]", filename="T04.md", file_path="",
            depends_on=[], parallel_group="P3", recommended_model="high", goal="验收",
            is_ready=True, blocked_by=[], execute_prompt="",
            live_state="worker_failed", live_phase="missing_context", live_model="gpt-6-astra",
            live_attempt="3/3", live_gate_alerts=["stop-loss triggered"],
            live_recent_actions=["导出失败补丁"], live_detail="缺少上下文",
        )
        f_lbl, f_tag = format_card_live_status(failed_card)
        self.assertIn("失败急诊", f_lbl)
        self.assertIn("gpt-6-astra", f_lbl)
        self.assertIn("3/3", f_lbl)
        self.assertIn("缺料", f_lbl)
        self.assertEqual(f_tag, "worker_failed")

        f_detail, f_tone = format_card_live_detail(failed_card)
        self.assertIn("失败急诊", f_detail)
        self.assertIn("T04_failed.diff", f_detail)
        self.assertIn("stop-loss triggered", f_detail)
        self.assertEqual(f_tone, "ACCENT_ROSE")

        # Legacy card (without live_model / live_phase) still falls back to pack-level metadata
        legacy_card = task_board.TaskCardItem(
            task_id="T05", status="pending", status_symbol="[ ]", filename="T05.md", file_path="",
            depends_on=[], parallel_group="P1", recommended_model="standard", goal="旧版兼容",
            is_ready=True, blocked_by=[], execute_prompt="",
            live_state="running", live_detail="旧版日志",
        )
        l_lbl, l_tag = format_card_live_status(legacy_card, pack_live_phase="build", pack_live_attempt="1/2")
        self.assertIn("1/2", l_lbl)
        self.assertIn("施工中", l_lbl)
        self.assertEqual(l_tag, "in_progress")


class TestTasksPluginContract(unittest.TestCase):
    def test_plugin_metadata_and_ui_registration(self) -> None:
        telemetry_seen: list[object] = []
        plugin = TasksPlugin(on_telemetry_refresh=telemetry_seen.append)
        self.assertEqual(plugin.name, "tasks_board")
        self.assertEqual(TASKS_TAB_KEY, "tasks")
        self.assertEqual(TASKS_TAB_TITLE, "📋 任务拆解与接力 (Tasks)")
        self.assertIsNone(plugin.handle_cli("unknown", None))
        self.assertEqual(plugin.extra_launchers("py", "pyw", _REPO_ROOT), {})

        registered: dict = {}

        class FakeHost:
            def add_tab(self, *, key, title, factory_fn, on_select, on_refresh) -> None:
                registered.update(
                    {
                        "key": key,
                        "title": title,
                        "factory_fn": factory_fn,
                        "on_select": on_select,
                        "on_refresh": on_refresh,
                    }
                )

        plugin.register_ui(FakeHost())
        self.assertEqual(registered["key"], TASKS_TAB_KEY)
        self.assertEqual(registered["title"], TASKS_TAB_TITLE)

        refresh_calls: list[bool] = []

        class FakeTab:
            def __init__(self, parent, **kwargs) -> None:
                self.parent = parent
                self.kwargs = kwargs

            def pack(self, **_kw) -> None:
                pass

            def refresh_async(self, silent: bool = False) -> None:
                refresh_calls.append(silent)

        with patch("acerola_orion.plugins.task_board_tab.TaskBoardTab", FakeTab):
            tab = registered["factory_fn"](object(), FakeHost())
            self.assertIsInstance(tab, FakeTab)

        registered["on_select"]()
        self.assertEqual(refresh_calls, [True])

        class FakeReport:
            extensions = {}

        rep = FakeReport()
        registered["on_refresh"](rep)
        self.assertEqual(telemetry_seen, [rep])
        self.assertEqual(refresh_calls, [True, True])

    def test_plugins_subpackage_cleanroom_keywords(self) -> None:
        plugins_dir = _REPO_ROOT / "acerola_orion" / "plugins"
        forbidden = [
            "orion_" + "private",
            "v1" + "internal",
            "scal" + "pel",
            "orion-" + "mux",
        ]
        py_files = sorted(plugins_dir.glob("*.py"))
        self.assertGreaterEqual(len(py_files), 6)
        for path in py_files:
            content = path.read_text(encoding="utf-8").lower()
            for word in forbidden:
                self.assertNotIn(word.lower(), content, f"Forbidden token {word!r} leaked into {path.name}")


if __name__ == "__main__":
    unittest.main()
