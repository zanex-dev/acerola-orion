# -*- coding: utf-8 -*-
"""
Acerola-Orion 纯 stdlib 只读任务拆解与交接单接力看板引擎 (`acerola_orion/plugins/task_board.py`)
- 严格只读（零写盘、零第三方依赖）：扫描白名单任务包与交接单的 Markdown，并读取任务包实时状态
- 严守 agent-blindfold 隐私隔离：拒绝敏感目录、跳过媒体/隐私文件、阻断逃逸工作区边界的 symlink、单文件硬上限 256 KiB
- 兼容解析 task-decomposer 7 列进度表与 stage-handoff 三类交接单（handoff / cold_rescue / note），并拼装极短剪贴板启动口令
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
from sys import float_info
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union


MAX_MD_FILE_BYTES: int = 256 * 1024  # 256 KiB single-file hard cap
_MAX_LIVE_JSON_BYTES = 65536
_TASK_LIVE_JSON = ".task_live.json"
_TASK_LIVE_LOG = ".task_live.log"
_WORKER_STATES = {
    "done": "worker_done",
    "failed": "worker_failed",
    "missing_context": "worker_failed",
    "worker_done": "worker_done",
    "worker_failed": "worker_failed",
}

# Align with agent-blindfold isolation lists
_SKIP_DIR_NAMES_LOWER: Set[str] = {
    ".user_uploaded",
    "browser_sandbox",
    "tempmediastorage",
    "__pycache__",
    ".git",
    "node_modules",
    "_versions",
}
_SKIP_FILE_NAMES_LOWER: Set[str] = {
    ".allow_media",
    "agent-blindfold.json",
    ".ds_store",
    "thumbs.db",
    "desktop.ini",
}
_SENSITIVE_USER_DIR_NAMES: Tuple[str, ...] = (
    "Pictures",
    "Videos",
    "Music",
    "Desktop",
    "Documents",
)

_H1_RE = re.compile(r"^\s*#\s+(.+?)\s*$")
_H2_RE = re.compile(r"^\s*#{2,3}\s+(.+?)\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")

_PLAN_PACK_ID_RE = re.compile(r"^\s*[-*]\s*任务包\s*ID\s*[:：]\s*(.+?)\s*$", re.IGNORECASE)
_PLAN_CREATED_RE = re.compile(r"^\s*[-*]\s*创建时间\s*[:：]\s*(.+?)\s*$")
_PLAN_GOAL_RE = re.compile(r"^\s*[-*]\s*总目标\s*[:：]\s*(.+?)\s*$")

_CKPT_TIME_RE = re.compile(
    r"(?:落盘时间|生成时间|创建时间)\s*[:：]\s*`?([^|\r\n`]+?)`?(?:\s*\||\s*$)",
    re.MULTILINE,
)
_CKPT_WATERMARK_RE = re.compile(
    r"(?:收口水位|拦截前上下文|当前水位|水位)\s*[:：]\s*`?([^|\r\n`]+?)`?(?:\s*\(|\s*（|\s*\||\s*$)",
    re.MULTILINE,
)
_CKPT_SESSION_RE = re.compile(r"来源会话\s*[:：]\s*`?([0-9a-fA-F-]{6,64})`?")
_DEP_SPLIT_RE = re.compile(r"[,，、;/+&|\s]+")
_NO_DEP_TOKENS: Set[str] = {"", "-", "—", "–", "--", "none", "null", "n/a", "无", "无依赖", "暂无"}
_NO_DEP_CELL_RE = re.compile(
    r"^(?:无依赖|无|暂无|none|null|n/a|[-—–]+)(?:\s*[（(][^）)]*[）)])?$",
    re.IGNORECASE,
)
_DEP_MODIFIER_TOKENS: Set[str] = {
    "and",
    "all",
    "done",
    "[x]",
    "和",
    "与",
    "及",
    "全部",
    "均",
    "前置",
    "前置依赖",
    "依赖",
    "完成",
    "完成后",
    "已完成",
    "均完成",
    "全部完成",
    "已验收",
}
_DEP_RANGE_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(?P<prefix>[A-Za-z](?:[A-Za-z0-9_]*[A-Za-z_])?)(?P<start>\d+)"
    r"(?:"
    r"\s*(?:[~～–—]|\.{2,3}|至|到|\bto\b)\s*(?P<end_prefix1>[A-Za-z](?:[A-Za-z0-9_]*[A-Za-z_])?)?(?P<end1>\d+)"
    r"|"
    r"\s*-\s*(?P<end_prefix2>[A-Za-z](?:[A-Za-z0-9_]*[A-Za-z_])?)(?P<end2>\d+)"
    r")"
    r"(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_DEP_PAREN_RE = re.compile(r"[（(]([^）)]*)[）)]")
_TASK_ID_LIKE_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9_]*\d+(?![A-Za-z0-9_])")
_MD_LINK_RE = re.compile(r"^\[[^\]]*\]\(([^)]+)\)$")
_MAX_DEP_RANGE_EXPANSION: int = 500


@dataclass
class TaskCardItem:
    task_id: str
    status: str
    status_symbol: str
    filename: str
    file_path: str
    depends_on: List[str]
    parallel_group: str
    recommended_model: str
    goal: str
    is_ready: bool
    blocked_by: List[str]
    execute_prompt: str
    live_state: str = ""
    live_detail: str = ""
    live_phase: str = ""
    live_model: str = ""
    live_attempt: str = ""
    live_gate_alerts: List[str] = field(default_factory=list)
    live_recent_actions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TaskPackItem:
    pack_id: str
    title: str
    workspace: str
    pack_dir: str
    plan_path: str
    created_at: str
    goal: str
    tasks: List[TaskCardItem]
    done_count: int
    in_progress_count: int
    total_count: int
    ready_count: int
    mtime: float
    live_status: str = ""
    live_card_id: str = ""
    live_phase: str = ""
    live_attempt: str = ""
    live_activity: str = ""
    live_updated_at: float = 0.0
    live_log_path: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CheckpointItem:
    filename: str
    file_path: str
    workspace: str
    kind: str
    title: str
    created_at: str
    watermark: str
    source_session: str
    resume_prompt: str
    mtime: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TaskBoardSnapshot:
    workspaces: List[str]
    packs: List[TaskPackItem]
    checkpoints: List[CheckpointItem]
    warnings: List[str]
    scanned_at: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _strip_code_ticks(text: str) -> str:
    s = text.strip()
    if len(s) >= 2 and s.startswith("`") and s.endswith("`"):
        return s[1:-1].strip()
    return s


def _clean_inline_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _clean_prompt_path(path_val: Union[str, Path]) -> str:
    raw = os.fspath(path_val) if isinstance(path_val, os.PathLike) else str(path_val or "")
    s = raw.strip().replace("\r", "").replace("\n", "")
    if not s:
        return ""
    try:
        return os.path.abspath(os.path.expanduser(s))
    except (OSError, ValueError):
        return s


def _format_mtime(epoch: float) -> str:
    if epoch <= 0:
        return ""
    try:
        return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return ""


def _collect_blocked_roots() -> Tuple[Set[str], Set[str]]:
    home_variants: List[str] = []
    try:
        h_abs = os.path.abspath(str(Path.home()))
        home_variants.append(h_abs)
        h_real = os.path.realpath(h_abs)
        if os.path.normcase(h_real) != os.path.normcase(h_abs):
            home_variants.append(h_real)
    except Exception:
        return set(), set()

    exact: Set[str] = set()
    subtree: Set[str] = set()
    for hv in home_variants:
        hv_clean = hv.rstrip("\\/") or hv
        exact.add(os.path.normcase(hv_clean))
        for name in _SENSITIVE_USER_DIR_NAMES:
            subtree.add(os.path.normcase(os.path.abspath(os.path.join(hv, name)).rstrip("\\/")))
            subtree.add(os.path.normcase(os.path.abspath(os.path.join(hv, "OneDrive", name)).rstrip("\\/")))
    return exact, subtree


def _is_sensitive_workspace(abs_path: str) -> Optional[str]:
    if os.path.dirname(abs_path) == abs_path:
        return f"跳过文件系统根目录: {abs_path}"
    exact, subtree = _collect_blocked_roots()
    candidates = [abs_path]
    try:
        rp = os.path.realpath(abs_path)
        if os.path.normcase(rp) != os.path.normcase(abs_path):
            candidates.append(rp)
    except OSError:
        pass
    sep = os.sep
    for cand in candidates:
        c_clean = cand.rstrip("\\/") or cand
        c_nc = os.path.normcase(c_clean)
        if c_nc in exact:
            return f"隐私隔离：跳过用户主目录根: {abs_path}"
        for b_nc in subtree:
            if c_nc == b_nc or c_nc.startswith(b_nc + sep):
                return f"隐私隔离：跳过个人敏感目录: {abs_path}"
        parts_lower = {p.lower() for p in Path(c_clean).parts}
        if parts_lower & {".user_uploaded", "tempmediastorage", "browser_sandbox"}:
            return f"隐私隔离：跳过隐私媒体/沙箱目录: {abs_path}"
    return None


def _is_within_root(target: Path, root_real_nc: str) -> bool:
    """Return True iff `realpath(target)` stays strictly inside (or equal to) `root_real_nc`."""
    try:
        resolved = os.path.realpath(str(target))
    except OSError:
        return False
    res_clean = resolved.rstrip("\\/") or resolved
    res_nc = os.path.normcase(res_clean)
    return res_nc == root_real_nc or res_nc.startswith(root_real_nc + os.sep)


def _is_pid_alive(pid: int) -> bool:
    if os.name != "nt" or type(pid) is not int or not 0 < pid <= 0xFFFFFFFF:
        return False
    kernel32 = ctypes.WinDLL("kernel32")
    open_process = kernel32.OpenProcess
    open_process.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    open_process.restype = wintypes.HANDLE
    get_exit_code = kernel32.GetExitCodeProcess
    get_exit_code.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    get_exit_code.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = (wintypes.HANDLE,)
    close_handle.restype = wintypes.BOOL

    handle = open_process(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        exit_code = wintypes.DWORD()
        still_active = 259
        return bool(get_exit_code(handle, ctypes.byref(exit_code))) and exit_code.value == still_active
    finally:
        close_handle(handle)


def _stat_live_file(path: Path, root_real_nc: str) -> Optional[os.stat_result]:
    try:
        info = path.lstat()
    except OSError:
        return None
    return info if stat.S_ISREG(info.st_mode) and _is_within_root(path, root_real_nc) else None


def _clean_live_text(value: Any) -> str:
    return value.encode("utf-8", errors="replace").decode("utf-8").strip() if isinstance(value, str) else ""


def _format_live_attempt(attempt: Any, max_attempts: Any) -> str:
    if type(attempt) is not int or attempt <= 0:
        return ""
    if type(max_attempts) is int and max_attempts > 0:
        return f"{attempt}/{max_attempts}"
    return str(attempt)


def _clean_live_str_list(value: Any, limit: int = 20, *, take_tail: bool = False) -> List[str]:
    if not isinstance(value, list):
        return []
    cleaned: List[str] = []
    for item in value:
        text = _clean_live_text(item)
        if text:
            cleaned.append(text)
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[-limit:] if take_tail else cleaned[:limit]


def _normalize_live_card_map(raw: Any) -> Dict[str, Dict[str, Any]]:
    if not isinstance(raw, dict):
        return {}
    result: Dict[str, Dict[str, Any]] = {}
    for card_id, entry in raw.items():
        if isinstance(card_id, str) and isinstance(entry, dict):
            key = _clean_live_text(card_id).upper()
            if key:
                result[key] = entry
    return result


def _read_task_live(path: Path, root_real_nc: str) -> Tuple[Dict[str, Any], float]:
    info = _stat_live_file(path, root_real_nc)
    if info is None or info.st_size > _MAX_LIVE_JSON_BYTES:
        return {}, 0.0
    try:
        with path.open("rb") as stream:
            raw = stream.read(_MAX_LIVE_JSON_BYTES + 1)
        if len(raw) <= _MAX_LIVE_JSON_BYTES:
            state = json.loads(raw.decode("utf-8-sig"))
            if isinstance(state, dict):
                return state, info.st_mtime
    except (OSError, ValueError, RecursionError):
        # An optional sidecar can disappear or contain an incomplete payload during a scan.
        pass
    return {}, 0.0


def resolve_task_live_log(pack: TaskPackItem) -> str:
    """Revalidate the task pack's fixed log path immediately before opening it."""
    path = Path(pack.pack_dir) / _TASK_LIVE_LOG
    try:
        root_real_nc = os.path.normcase(os.path.realpath(pack.workspace).rstrip("\\/"))
    except OSError:
        return ""
    return str(path) if _stat_live_file(path, root_real_nc) is not None else ""


def _read_bounded_markdown(
    file_path: Path,
    root_real_nc: str,
    warnings: List[str],
) -> Optional[Tuple[str, float]]:
    """
    Safely read a `.md` file strictly within `root_real_nc` and `<= MAX_MD_FILE_BYTES`.
    Returns `(text, mtime)` or `None` when skipped/blocked.
    """
    name_lower = file_path.name.lower()
    if name_lower in _SKIP_FILE_NAMES_LOWER or not name_lower.endswith(".md"):
        return None
    if not _is_within_root(file_path, root_real_nc):
        warnings.append(f"安全拦截：跳过逃逸工作区边界的符号链接文件: {file_path}")
        return None
    try:
        st = os.stat(file_path)
    except OSError as exc:
        warnings.append(f"无法读取文件元信息 {file_path}: {exc}")
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    if st.st_size > MAX_MD_FILE_BYTES:
        warnings.append(
            f"跳过超大 Markdown 文件（{st.st_size} bytes > {MAX_MD_FILE_BYTES} bytes）: {file_path}"
        )
        return None
    try:
        with open(file_path, "rb") as fh:
            raw = fh.read(MAX_MD_FILE_BYTES + 1)
    except OSError as exc:
        warnings.append(f"读取文件失败 {file_path}: {exc}")
        return None
    if len(raw) > MAX_MD_FILE_BYTES:
        warnings.append(f"跳过超大 Markdown 文件（读取超 {MAX_MD_FILE_BYTES} bytes）: {file_path}")
        return None
    return raw.decode("utf-8-sig", errors="replace"), float(st.st_mtime)


# ---------------------------------------------------------------------------
# Prompt builders (coupled with task-decomposer & stage-handoff skills)
# ---------------------------------------------------------------------------

def build_decompose_prompt(workspace: Union[str, Path], requirement: str = "") -> str:
    """Build a concise one-shot prompt to trigger `task-decomposer` read-only planning."""
    ws = _clean_prompt_path(workspace)
    req = _clean_inline_text(requirement)
    if req:
        return f"请激活 task-decomposer 技能（只读不改源码），在工作区 {ws} 拆解需求落盘任务包：{req}"
    return f"请激活 task-decomposer 技能（只读不改源码），在工作区 {ws} 梳理需求落盘任务包（完成后停下来交给我）。"


def build_execute_task_prompt(pack_dir: Union[str, Path], task_id: str) -> str:
    """Build the standard single-step `task-decomposer` execution prompt for a specific card."""
    p_dir = _clean_prompt_path(pack_dir)
    tid = _clean_inline_text(task_id) or "T01"
    return f"请激活 task-decomposer 技能，执行任务包 {p_dir} 的 {tid}（完成后停下来问我）。"


def build_handoff_prompt(workspace: Union[str, Path], topic: str = "") -> str:
    """Build a concise prompt to trigger `stage-handoff` checkpoint creation."""
    ws = _clean_prompt_path(workspace)
    ckpt_dir = os.path.join(ws, ".agents", "checkpoints") if ws else ".agents/checkpoints"
    t = _clean_inline_text(topic)
    if t:
        return f"请激活 stage-handoff 技能，落盘交接单至 {ckpt_dir}（主题：{t}，落盘后立即收口）。"
    return f"请激活 stage-handoff 技能，落盘交接单至 {ckpt_dir}（落盘后立即收口）。"


def build_resume_checkpoint_prompt(checkpoint_path: Union[str, Path], extracted_prompt: str = "") -> str:
    """
    Return the extracted `## 4.` blockquote resume prompt when present;
    otherwise build a clean fallback prompt referencing `checkpoint_path`.
    """
    cleaned = _clean_inline_text(re.sub(r"^\s*>\s*", "", str(extracted_prompt or "")))
    if cleaned:
        return cleaned
    ckpt = _clean_prompt_path(checkpoint_path)
    return (
        f"请先读取交接单 `{ckpt}`，严格承接其中的结论、关键文件锚点与硬约束，"
        f"直接继续执行下一阶段目标。"
    )


# ---------------------------------------------------------------------------
# PLAN.md parser
# ---------------------------------------------------------------------------

def _parse_status_cell(cell: str) -> Tuple[str, str]:
    s = cell.strip()
    low = s.lower()
    if low in ("[x]", "x", "✅", "done", "已完成") or "[x]" in low:
        return "done", "[x]"
    if low in ("[~]", "~", "[-]", "🔄", "in_progress", "进行中") or "[~]" in low:
        return "in_progress", "[~]"
    return "todo", "[ ]"


def _strip_md_inline(text: str) -> str:
    return re.sub(r"`|\*\*|__", "", str(text or "")).strip()


def _extract_card_filename(cell: str) -> str:
    s = _strip_code_ticks(cell).strip()
    m = _MD_LINK_RE.match(s)
    if m:
        s = m.group(1).strip()
    return _strip_code_ticks(s).strip()


def _expand_dep_range_match(match: re.Match[str]) -> str:
    prefix = match.group("prefix")
    start_str = match.group("start")
    end_prefix = match.group("end_prefix1") if match.group("end1") is not None else match.group("end_prefix2")
    end_str = match.group("end1") if match.group("end1") is not None else match.group("end2")
    if not end_str:
        return match.group(0)
    if end_prefix and end_prefix.upper() != prefix.upper():
        return match.group(0)
    start_num = int(start_str)
    end_num = int(end_str)
    if end_num < start_num or (end_num - start_num) > _MAX_DEP_RANGE_EXPANSION:
        return match.group(0)
    width = 1
    if start_str.startswith("0") and len(start_str) > width:
        width = len(start_str)
    if end_str.startswith("0") and len(end_str) > width:
        width = len(end_str)
    return ", ".join(f"{prefix}{n:0{width}d}" for n in range(start_num, end_num + 1))


def _parse_depends_cell(cell: str) -> List[str]:
    s = _strip_md_inline(cell)
    if s.lower() in _NO_DEP_TOKENS or _NO_DEP_CELL_RE.match(s):
        return []
    expanded = _DEP_RANGE_RE.sub(_expand_dep_range_match, s)

    def _handle_paren(m: re.Match[str]) -> str:
        inner = m.group(1)
        if _TASK_ID_LIKE_RE.search(inner):
            return f" {inner} "
        return " "

    cleaned = _DEP_PAREN_RE.sub(_handle_paren, expanded)
    raw_tokens: List[str] = []
    seen: Set[str] = set()
    for part in _DEP_SPLIT_RE.split(cleaned):
        tok = _strip_md_inline(part)
        if tok.lower() in _NO_DEP_TOKENS:
            continue
        key = tok.upper()
        if key not in seen:
            seen.add(key)
            raw_tokens.append(tok)
    non_modifiers = [t for t in raw_tokens if t.lower() not in _DEP_MODIFIER_TOKENS]
    return non_modifiers if non_modifiers else raw_tokens


def _split_md_table_row(line: str) -> List[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _parse_plan_markdown(
    text: str,
    *,
    workspace: str,
    pack_dir: Path,
    plan_path: Path,
    plan_mtime: float,
    root_real_nc: str,
) -> TaskPackItem:
    lines = text.splitlines()
    title = ""
    pack_id = ""
    created_at = ""
    goal = ""

    for line in lines:
        if not title:
            m_h1 = _H1_RE.match(line)
            if m_h1:
                raw_t = m_h1.group(1).strip()
                title = re.sub(r"^任务包\s*[:：]\s*", "", raw_t).strip() or raw_t
                continue
        if not pack_id:
            m_id = _PLAN_PACK_ID_RE.match(line)
            if m_id:
                pack_id = _strip_code_ticks(m_id.group(1))
                continue
        if not created_at:
            m_ct = _PLAN_CREATED_RE.match(line)
            if m_ct:
                created_at = _strip_code_ticks(m_ct.group(1))
                continue
        if not goal:
            m_g = _PLAN_GOAL_RE.match(line)
            if m_g:
                goal = m_g.group(1).strip()
                continue

    if not pack_id:
        pack_id = pack_dir.name
    if not title:
        title = pack_id
    if not created_at:
        created_at = _format_mtime(plan_mtime)

    # Locate the 7-column progress table (状态 | 编号 | 任务卡 | 依赖 | 并行组 | 建议模型 | 一句话目标)
    raw_rows: List[Tuple[str, str, str, str, List[str], str, str, str]] = []
    in_table = False
    header_seen = False
    for line in lines:
        stripped = line.strip()
        if not in_table:
            if stripped.startswith("|") and ("状态" in stripped) and ("编号" in stripped):
                in_table = True
                header_seen = True
                continue
        else:
            if not stripped.startswith("|"):
                break
            if header_seen and _TABLE_SEP_RE.match(stripped):
                header_seen = False
                continue
            header_seen = False
            cells = _split_md_table_row(stripped)
            if len(cells) < 3:
                continue
            # Pad or merge overflow columns into the last goal column
            while len(cells) < 7:
                cells.append("")
            if len(cells) > 7:
                cells = cells[:6] + [" | ".join(cells[6:])]

            status, symbol = _parse_status_cell(cells[0])
            task_id = _strip_md_inline(cells[1])
            if not task_id:
                continue
            filename = _extract_card_filename(cells[2])
            deps = _parse_depends_cell(cells[3])
            pgroup = _strip_code_ticks(cells[4]).strip() or "-"
            model = _strip_code_ticks(cells[5]).strip() or "-"
            card_goal = cells[6].strip()
            raw_rows.append((task_id, status, symbol, filename, deps, pgroup, model, card_goal))

    live, live_mtime = _read_task_live(pack_dir / _TASK_LIVE_JSON, root_real_nc)
    log_path = pack_dir / _TASK_LIVE_LOG
    log_info = _stat_live_file(log_path, root_real_nc)
    max_mtime = max(plan_mtime, live_mtime, log_info.st_mtime if log_info else 0.0)

    def live_text(key: str) -> str:
        return _clean_live_text(live.get(key))

    live_status = live_text("status")
    if live_status not in ("running", "done", "failed"):
        live_status = ""
    elif live_status == "running":
        pid = live.get("pid")
        if type(pid) is not int or not _is_pid_alive(pid):
            live_status = "interrupted"
    live_card_id = live_text("active_card")
    live_card_key = live_card_id.upper()
    live_phase = live_text("phase")
    live_model = live_text("model")
    live_activity = live_text("last_activity")
    live_attempt = _format_live_attempt(live.get("attempt"), live.get("max_attempts"))
    updated_at = live.get("updated_at")
    if type(updated_at) not in (int, float) or not 0 < updated_at <= float_info.max:
        updated_at = 0.0
    completed = live.get("completed_cards")
    worker_states = {
        card_id.upper(): _WORKER_STATES[state]
        for card_id, state in completed.items()
        if isinstance(card_id, str) and isinstance(state, str) and state in _WORKER_STATES
    } if isinstance(completed, dict) else {}
    active_cards_map = _normalize_live_card_map(live.get("active_cards"))
    card_details_map = _normalize_live_card_map(live.get("card_details"))
    if not live_card_id and live_status in ("running", "interrupted") and active_cards_map:
        live_card_id = next(reversed(active_cards_map))
        live_card_key = live_card_id.upper()

    done_ids_upper: Set[str] = {r[0].upper() for r in raw_rows if r[1] == "done"}
    pack_dir_str = str(pack_dir)
    tasks: List[TaskCardItem] = []

    for task_id, status, symbol, filename, deps, pgroup, model, card_goal in raw_rows:
        card_file_str = ""
        # Resolve card file path safely (disallow path traversal / escaping symlinks)
        if filename and ("/" not in filename) and ("\\" not in filename) and (".." not in filename):
            cand = pack_dir / filename
            if _is_within_root(cand, root_real_nc):
                card_file_str = str(cand)
                try:
                    st = os.stat(cand)
                    if stat.S_ISREG(st.st_mode) and st.st_mtime > max_mtime:
                        max_mtime = float(st.st_mtime)
                except OSError:
                    pass

        blocked_by = [d for d in deps if d.upper() not in done_ids_upper]
        is_ready = (status != "done") and (len(blocked_by) == 0)
        live_state = ""
        live_detail = ""
        card_live_phase = ""
        card_live_model = ""
        card_live_attempt = ""
        card_gate_alerts: List[str] = []
        card_recent_actions: List[str] = []
        if status != "done":
            task_key = task_id.upper()
            active_entry = active_cards_map.get(task_key)
            detail_entry = card_details_map.get(task_key)
            is_active_card = (
                live_status in ("running", "interrupted")
                and (active_entry is not None or task_key == live_card_key)
            )
            if is_active_card:
                live_state = live_status
                primary = active_entry or {}
                fallback = detail_entry or {}
                card_live_phase = (
                    _clean_live_text(primary.get("phase"))
                    or _clean_live_text(fallback.get("phase"))
                    or (live_phase if task_key == live_card_key else "")
                )
                card_live_model = (
                    _clean_live_text(primary.get("model"))
                    or _clean_live_text(fallback.get("model"))
                    or (live_model if task_key == live_card_key else "")
                )
                card_live_attempt = (
                    _format_live_attempt(primary.get("attempt"), primary.get("max_attempts"))
                    or _format_live_attempt(fallback.get("attempt"), fallback.get("max_attempts"))
                    or (live_attempt if task_key == live_card_key else "")
                )
                card_gate_alerts = (
                    _clean_live_str_list(primary.get("gate_alerts"), limit=20)
                    or _clean_live_str_list(fallback.get("gate_alerts"), limit=20)
                )
                card_recent_actions = (
                    _clean_live_str_list(primary.get("recent_actions"), limit=5, take_tail=True)
                    or _clean_live_str_list(fallback.get("recent_actions"), limit=5, take_tail=True)
                )
                if card_recent_actions:
                    live_detail = card_recent_actions[-1]
                elif task_key == live_card_key:
                    live_detail = live_activity
            else:
                live_state = worker_states.get(task_key, "")
                if not live_state and detail_entry is not None:
                    detail_status = _clean_live_text(detail_entry.get("status"))
                    if detail_status in _WORKER_STATES:
                        live_state = _WORKER_STATES[detail_status]
                if detail_entry is not None:
                    card_live_phase = _clean_live_text(detail_entry.get("phase"))
                    card_live_model = _clean_live_text(detail_entry.get("model"))
                    card_live_attempt = _format_live_attempt(
                        detail_entry.get("attempt"), detail_entry.get("max_attempts")
                    )
                    card_gate_alerts = _clean_live_str_list(detail_entry.get("gate_alerts"), limit=20)
                    card_recent_actions = _clean_live_str_list(
                        detail_entry.get("recent_actions"), limit=5, take_tail=True
                    )
                    summary = _clean_live_text(detail_entry.get("summary"))
                    live_detail = summary or (card_recent_actions[-1] if card_recent_actions else "")
        tasks.append(
            TaskCardItem(
                task_id=task_id,
                status=status,
                status_symbol=symbol,
                filename=filename,
                file_path=card_file_str,
                depends_on=deps,
                parallel_group=pgroup,
                recommended_model=model,
                goal=card_goal,
                is_ready=is_ready,
                blocked_by=blocked_by,
                execute_prompt=build_execute_task_prompt(pack_dir_str, task_id),
                live_state=live_state,
                live_detail=live_detail,
                live_phase=card_live_phase,
                live_model=card_live_model,
                live_attempt=card_live_attempt,
                live_gate_alerts=card_gate_alerts,
                live_recent_actions=card_recent_actions,
            )
        )

    done_count = sum(1 for t in tasks if t.status == "done")
    in_progress_count = sum(1 for t in tasks if t.status == "in_progress")
    ready_count = sum(1 for t in tasks if t.is_ready)

    return TaskPackItem(
        pack_id=pack_id,
        title=title,
        workspace=workspace,
        pack_dir=pack_dir_str,
        plan_path=str(plan_path),
        created_at=created_at,
        goal=goal,
        tasks=tasks,
        done_count=done_count,
        in_progress_count=in_progress_count,
        total_count=len(tasks),
        ready_count=ready_count,
        mtime=max_mtime,
        live_status=live_status,
        live_card_id=live_card_id,
        live_phase=live_phase,
        live_attempt=live_attempt,
        live_activity=live_activity,
        live_updated_at=float(updated_at),
        live_log_path=str(log_path) if log_info else "",
    )


# ---------------------------------------------------------------------------
# Checkpoint (.agents/checkpoints/*.md) parser
# ---------------------------------------------------------------------------

def _extract_checkpoint_section4_prompt(lines: List[str]) -> str:
    """
    Extract the resume instruction under `## 4.` (or a heading mentioning 启动指令):
    prefers `> ` blockquote lines; falls back to a fenced code block inside that section.
    """
    in_sec = False
    sec_lines: List[str] = []
    for line in lines:
        m_h2 = _H2_RE.match(line)
        if m_h2:
            heading = m_h2.group(1).strip()
            if not in_sec:
                if heading.startswith("4.") or heading.startswith("4 ") or ("启动指令" in heading):
                    in_sec = True
                    continue
            else:
                break
        elif in_sec:
            sec_lines.append(line)

    if not sec_lines:
        return ""

    # 1) Prefer blockquote (`> ...`) lines
    quote_parts: List[str] = []
    for ln in sec_lines:
        stripped = ln.strip()
        if stripped.startswith(">"):
            body = stripped[1:].strip()
            if body:
                quote_parts.append(body)
        elif quote_parts:
            break
    if quote_parts:
        return " ".join(quote_parts).strip()

    # 2) Fallback: first fenced code block inside Section 4
    in_fence = False
    fence_parts: List[str] = []
    for ln in sec_lines:
        stripped = ln.strip()
        if stripped.startswith("```"):
            if in_fence:
                break
            in_fence = True
            continue
        if in_fence and stripped:
            fence_parts.append(stripped)
    if fence_parts:
        return " ".join(fence_parts).strip()

    return ""


def _classify_checkpoint_kind(filename: str, raw_h1: str) -> str:
    fn_low = filename.lower()
    if fn_low.startswith("cold_rescue") or ("冷窗" in raw_h1 and "急救" in raw_h1):
        return "cold_rescue"
    if fn_low.startswith("handoff") or ("交接单" in raw_h1):
        return "handoff"
    return "note"


def _parse_checkpoint_markdown(
    text: str,
    *,
    workspace: str,
    file_path: Path,
    mtime: float,
) -> CheckpointItem:
    lines = text.splitlines()
    raw_h1 = ""
    for line in lines:
        m_h1 = _H1_RE.match(line)
        if m_h1:
            raw_h1 = m_h1.group(1).strip()
            break

    kind = _classify_checkpoint_kind(file_path.name, raw_h1)
    if raw_h1:
        title = re.sub(r"^(?:阶段交接单|交接单)\s*[:：]\s*", "", raw_h1).strip() or raw_h1
    else:
        title = file_path.stem

    # Scan top metadata lines (first 20 lines) for time, watermark & source session
    head_block = "\n".join(lines[:20])
    m_time = _CKPT_TIME_RE.search(head_block)
    created_at = _strip_code_ticks(m_time.group(1)) if m_time else _format_mtime(mtime)

    m_wm = _CKPT_WATERMARK_RE.search(head_block)
    watermark = _strip_code_ticks(m_wm.group(1)) if m_wm else ""

    m_sess = _CKPT_SESSION_RE.search(head_block)
    source_session = _strip_code_ticks(m_sess.group(1)) if m_sess else ""

    extracted_prompt = _extract_checkpoint_section4_prompt(lines)
    resume_prompt = build_resume_checkpoint_prompt(file_path, extracted_prompt)

    return CheckpointItem(
        filename=file_path.name,
        file_path=str(file_path),
        workspace=workspace,
        kind=kind,
        title=title,
        created_at=created_at,
        watermark=watermark,
        source_session=source_session,
        resume_prompt=resume_prompt,
        mtime=mtime,
    )


# ---------------------------------------------------------------------------
# Main read-only whitelist scanner
# ---------------------------------------------------------------------------

def scan_task_board(
    workspaces: Sequence[Union[str, Path]],
    max_checkpoints: int = 30,
) -> TaskBoardSnapshot:
    """
    Strictly read-only whitelist scan across `workspaces` for:
      - `<ws>/.agents/tasks/<pack>/PLAN.md`, optional `.task_live.json`, and card/log mtimes
      - `<ws>/.agents/checkpoints/*.md`
    Enforces agent-blindfold privacy boundaries, non-escaping symlink verification,
    bounded Markdown and live JSON reads, and descending `mtime` sorting.
    """
    try:
        ckpt_limit = max(0, int(max_checkpoints))
    except (TypeError, ValueError):
        ckpt_limit = 30

    warnings: List[str] = []
    valid_workspaces: List[str] = []
    packs: List[TaskPackItem] = []
    checkpoints: List[CheckpointItem] = []
    seen_ws: Set[str] = set()

    if isinstance(workspaces, (str, bytes, os.PathLike)):
        warnings.append("workspaces 参数应为路径序列而非单个路径")
        return TaskBoardSnapshot(
            workspaces=[],
            packs=[],
            checkpoints=[],
            warnings=warnings,
            scanned_at=time.time(),
        )

    for raw_ws in workspaces:
        if isinstance(raw_ws, os.PathLike):
            raw_str = os.fspath(raw_ws)
        elif isinstance(raw_ws, str):
            raw_str = raw_ws
        else:
            warnings.append(f"跳过无效工作区项: {raw_ws!r}")
            continue
        if not isinstance(raw_str, str) or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw_str):
            warnings.append(f"跳过包含非法控制字符的工作区路径: {raw_str!r}")
            continue
        s = raw_str.strip()
        if not s:
            continue
        try:
            ws_abs = os.path.abspath(os.path.expanduser(s))
        except (OSError, ValueError) as exc:
            warnings.append(f"无效工作区路径 {s}: {exc}")
            continue

        block_reason = _is_sensitive_workspace(ws_abs)
        if block_reason:
            warnings.append(block_reason)
            continue

        ws_key = os.path.normcase(ws_abs)
        if ws_key in seen_ws:
            continue
        seen_ws.add(ws_key)

        ws_path = Path(ws_abs)
        if not ws_path.is_dir():
            warnings.append(f"工作区目录不存在或不可访问: {ws_abs}")
            continue

        valid_workspaces.append(ws_abs)
        ws_real = os.path.realpath(ws_abs).rstrip("\\/") or os.path.realpath(ws_abs)
        ws_real_nc = os.path.normcase(ws_real)

        # 1) Scan <ws>/.agents/tasks/<pack>/PLAN.md
        tasks_root = ws_path / ".agents" / "tasks"
        if tasks_root.exists():
            if not _is_within_root(tasks_root, ws_real_nc):
                warnings.append(f"安全拦截：跳过逃逸工作区边界的 tasks 目录: {tasks_root}")
            elif tasks_root.is_dir():
                try:
                    entries = list(os.scandir(tasks_root))
                except OSError as exc:
                    warnings.append(f"扫描 tasks 目录失败 {tasks_root}: {exc}")
                    entries = []
                for entry in entries:
                    if entry.name.startswith(".") or entry.name.lower() in _SKIP_DIR_NAMES_LOWER:
                        continue
                    pack_dir = Path(entry.path)
                    if not _is_within_root(pack_dir, ws_real_nc):
                        warnings.append(f"安全拦截：跳过逃逸工作区边界的任务包目录: {pack_dir}")
                        continue
                    try:
                        if not pack_dir.is_dir():
                            continue
                    except OSError:
                        continue
                    plan_path = pack_dir / "PLAN.md"
                    if not plan_path.exists():
                        continue
                    read_res = _read_bounded_markdown(plan_path, ws_real_nc, warnings)
                    if read_res is None:
                        continue
                    plan_text, plan_mtime = read_res
                    packs.append(
                        _parse_plan_markdown(
                            plan_text,
                            workspace=ws_abs,
                            pack_dir=pack_dir,
                            plan_path=plan_path,
                            plan_mtime=plan_mtime,
                            root_real_nc=ws_real_nc,
                        )
                    )

        # 2) Scan <ws>/.agents/checkpoints/*.md
        ckpt_root = ws_path / ".agents" / "checkpoints"
        if ckpt_root.exists():
            if not _is_within_root(ckpt_root, ws_real_nc):
                warnings.append(f"安全拦截：跳过逃逸工作区边界的 checkpoints 目录: {ckpt_root}")
            elif ckpt_root.is_dir():
                try:
                    entries = list(os.scandir(ckpt_root))
                except OSError as exc:
                    warnings.append(f"扫描 checkpoints 目录失败 {ckpt_root}: {exc}")
                    entries = []
                for entry in entries:
                    name_low = entry.name.lower()
                    if name_low in _SKIP_FILE_NAMES_LOWER or not name_low.endswith(".md"):
                        continue
                    ckpt_path = Path(entry.path)
                    read_res = _read_bounded_markdown(ckpt_path, ws_real_nc, warnings)
                    if read_res is None:
                        continue
                    ckpt_text, ckpt_mtime = read_res
                    checkpoints.append(
                        _parse_checkpoint_markdown(
                            ckpt_text,
                            workspace=ws_abs,
                            file_path=ckpt_path,
                            mtime=ckpt_mtime,
                        )
                    )

    packs.sort(key=lambda p: (p.mtime, p.pack_id), reverse=True)
    checkpoints.sort(key=lambda c: (c.mtime, c.filename), reverse=True)
    if ckpt_limit == 0:
        checkpoints = []
    elif len(checkpoints) > ckpt_limit:
        checkpoints = checkpoints[:ckpt_limit]

    return TaskBoardSnapshot(
        workspaces=valid_workspaces,
        packs=packs,
        checkpoints=checkpoints,
        warnings=warnings,
        scanned_at=time.time(),
    )
