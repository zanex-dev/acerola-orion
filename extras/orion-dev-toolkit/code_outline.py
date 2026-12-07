#!/usr/bin/env python3
"""Zero-dependency AST + lexical code outline & god-function bone X-ray tool.

Designed for fast, low-token orientation on both clean modular codebases and
wild, monolithic external repositories (1000+ line god functions, dynamic
dispatchers, monkey-patching, signal/hook wiring, and polyglot sources).

Strictly skips binary & media assets under the media privacy boundary.
"""

from __future__ import annotations

import argparse
import ast
from collections import defaultdict
from pathlib import Path
import re
import sys
from typing import Iterable

SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "__pycache__",
        "_versions",
        "node_modules",
        ".venv",
        "venv",
        "dist",
        "build",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        "target",
    }
)

# Strict media & binary skip list (media privacy safe)
SKIP_EXTS: frozenset[str] = frozenset(
    {
        ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".ico", ".heic", ".heif", ".avif",
        ".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv",
        ".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac",
        ".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe", ".bin", ".db", ".sqlite", ".sqlite3",
        ".zip", ".tar", ".gz", ".7z", ".whl", ".pdf", ".woff", ".woff2", ".ttf", ".otf",
    }
)

CODE_EXTS: frozenset[str] = frozenset(
    {
        ".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
        ".rs", ".go", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".gd", ".java", ".kt",
    }
)

_WIRING_CALL_NAMES: frozenset[str] = frozenset(
    {
        "connect", "register", "register_tool", "register_hooks", "register_cli",
        "register_probe", "register_sensor", "on", "emit", "subscribe", "add_parser",
        "add_route", "add_api_route", "mount", "setattr", "remote_exec", "set_tool_id",
    }
)

_SECTION_COMMENT_RE = re.compile(r"^\s*(?:#|//)\s*(?:[-=]{3,}|Step\s+\d+|SECTION\b|MARK:)(.*)$", re.I)
_VERSION_FILE_RE = re.compile(r"^(?P<stem>.+)_v(?P<num>\d+)(?P<ext>\.[^.]+)$")

_POLYGLOT_DECL_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?"
    r"(?:static\s+|virtual\s+|override\s+|abstract\s+|final\s+)*"
    r"(?P<kind>class|struct|enum|trait|interface|impl|fn|func|function|def)\s+"
    r"(?P<name>[A-Za-z_~][A-Za-z0-9_:<>*&]*)"
)
_POLYGLOT_ARROW_RE = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s*)?\([^;]*=>\s*\{"
)
_POLYGLOT_BONE_RE = re.compile(
    r"(?:\.(?:connect|on|emit|subscribe|register|addEventListener|use|get|post)\s*\("
    r"|\b(?:case\s+['\"\w]+:|if\s*\([^)]*(?:cmd|command|action|method|mode|type)\s*[=!]==?))"
)


def _compact_unparse(node: ast.AST | None, max_len: int = 48) -> str:
    if node is None:
        return ""
    try:
        text = ast.unparse(node)
    except Exception:
        return "..."
    text = " ".join(text.split())
    return text if len(text) <= max_len else text[: max_len - 3] + "..."


def _format_py_args(args: ast.arguments) -> str:
    parts: list[str] = []
    pos = list(args.posonlyargs) + list(args.args)
    defaults = [None] * (len(pos) - len(args.defaults)) + list(args.defaults)
    for arg, dflt in zip(pos, defaults):
        item = arg.arg
        if arg.annotation is not None:
            item += f": {_compact_unparse(arg.annotation, 24)}"
        if dflt is not None:
            item += f"={_compact_unparse(dflt, 16)}"
        parts.append(item)
    if args.vararg is not None:
        parts.append(f"*{args.vararg.arg}")
    elif args.kwonlyargs:
        parts.append("*")
    for kw, dflt in zip(args.kwonlyargs, args.kw_defaults):
        item = kw.arg
        if kw.annotation is not None:
            item += f": {_compact_unparse(kw.annotation, 24)}"
        if dflt is not None:
            item += f"={_compact_unparse(dflt, 16)}"
        parts.append(item)
    if args.kwarg is not None:
        parts.append(f"**{args.kwarg.arg}")
    joined = ", ".join(parts)
    return joined if len(joined) <= 96 else joined[:93] + "..."


def _extract_py_bones(
    stmts: list[ast.stmt],
    source_lines: list[str],
    start_line: int,
    end_line: int,
    *,
    max_bones: int,
) -> list[tuple[int, str]]:
    """Extract high-signal interior landmarks inside a long function or script block."""
    bones: list[tuple[int, str]] = []
    seen_lines: set[int] = set()

    def _add(lineno: int, label: str) -> None:
        if lineno not in seen_lines and len(bones) < max_bones:
            seen_lines.add(lineno)
            bones.append((lineno, label))

    # 1. Section banner comments inside range
    for ln in range(max(1, start_line), min(len(source_lines), end_line) + 1):
        m = _SECTION_COMMENT_RE.match(source_lines[ln - 1])
        if m:
            title = m.group(1).strip(" -=\t")
            if title:
                _add(ln, f"[section] {title[:60]}")

    # 2. Shallow + nested structural AST walk (skip descending into nested defs after recording them)
    def _walk_body(body: list[ast.stmt], depth: int = 0) -> None:
        if len(bones) >= max_bones or depth > 4:
            return
        for stmt in body:
            if len(bones) >= max_bones:
                return
            ln = getattr(stmt, "lineno", 0)
            end_ln = getattr(stmt, "end_lineno", ln) or ln

            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                prefix = "async def" if isinstance(stmt, ast.AsyncFunctionDef) else "def"
                _add(ln, f"[nested {prefix}] {stmt.name}({ _format_py_args(stmt.args) }) # L{ln}-L{end_ln}")
                continue
            if isinstance(stmt, ast.ClassDef):
                _add(ln, f"[nested class] {stmt.name} # L{ln}-L{end_ln}")
                continue
            if isinstance(stmt, ast.Match):
                subj = _compact_unparse(stmt.subject, 32)
                _add(ln, f"[match] {subj} ({len(stmt.cases)} cases) # L{ln}-L{end_ln}")
                for case in stmt.cases[:12]:
                    pat = _compact_unparse(case.pattern, 32)
                    c_ln = getattr(case.body[0], "lineno", ln) if case.body else ln
                    _add(c_ln, f"  case {pat}")
                continue
            if isinstance(stmt, ast.If):
                cond = _compact_unparse(stmt.test, 56)
                if any(
                    tok in cond
                    for tok in ("command", "cmd", "method", "action", "mode", "operation", "__name__")
                ) or (end_ln - ln >= 25 and depth <= 1):
                    _add(ln, f"[branch] if {cond} # L{ln}-L{end_ln}")
                _walk_body(stmt.body, depth + 1)
                _walk_body(stmt.orelse, depth + 1)
                continue
            if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)):
                if end_ln - ln >= 30 and depth <= 1:
                    kind = type(stmt).__name__.lower()
                    _add(ln, f"[block:{kind}] # L{ln}-L{end_ln}")
                _walk_body(getattr(stmt, "body", []), depth + 1)
                continue
            if isinstance(stmt, ast.Try):
                if end_ln - ln >= 25 and depth <= 1:
                    _add(ln, f"[try/except] # L{ln}-L{end_ln}")
                _walk_body(stmt.body, depth + 1)
                for h in stmt.handlers:
                    _walk_body(h.body, depth + 1)
                _walk_body(stmt.finalbody, depth + 1)
                continue

            # Inspect assignments & wiring calls inside statement
            if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                for tgt in targets:
                    if isinstance(tgt, ast.Attribute) and isinstance(tgt.value, ast.Name):
                        if tgt.value.id in ("self", "cls", "state", "app", "window", "globalThis"):
                            _add(ln, f"[write] {tgt.value.id}.{tgt.attr} = ...")
                    elif isinstance(tgt, ast.Subscript) and isinstance(tgt.value, (ast.Name, ast.Attribute)):
                        _add(ln, f"[write] {_compact_unparse(tgt, 40)} = ...")
                    elif isinstance(tgt, ast.Name) and end_ln - ln >= 20:
                        _add(ln, f"[table] {tgt.id} = ... # L{ln}-L{end_ln}")

            for sub in ast.walk(stmt):
                if isinstance(sub, ast.Call):
                    fn_name = ""
                    if isinstance(sub.func, ast.Attribute):
                        fn_name = sub.func.attr
                    elif isinstance(sub.func, ast.Name):
                        fn_name = sub.func.id
                    if fn_name in _WIRING_CALL_NAMES:
                        call_ln = getattr(sub, "lineno", ln)
                        arg0 = _compact_unparse(sub.args[0], 32) if sub.args else ""
                        _add(call_ln, f"[wire] {_compact_unparse(sub.func, 32)}({arg0})")

    _walk_body(stmts, depth=0)
    bones.sort(key=lambda item: item[0])
    return bones[:max_bones]


def outline_python_file(
    path: Path,
    *,
    deep_threshold: int = 80,
    max_bones: int = 24,
    query: str = "",
) -> list[str]:
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [f"=== {path} [READ ERROR: {exc}] ==="]

    source_lines = source.splitlines()
    total = len(source_lines)
    header = f"=== {path.as_posix()} ({total} lines) ==="

    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        return [header, f"  [SyntaxError at L{exc.lineno}: {exc.msg}]"]

    q = query.lower().strip()
    lines_out: list[str] = [header]

    top_script_stmts: list[ast.stmt] = []
    for node in tree.body:
        ln = getattr(node, "lineno", 1)
        end_ln = getattr(node, "end_lineno", ln) or ln
        span = end_ln - ln + 1

        if isinstance(node, ast.ClassDef):
            bases = ", ".join(_compact_unparse(b, 24) for b in node.bases)
            base_str = f"({bases})" if bases else ""
            cls_line = f"  class {node.name}{base_str}  # L{ln}-L{end_ln} ({span}L)"
            method_lines: list[str] = []
            for item in node.body:
                m_ln = getattr(item, "lineno", ln)
                m_end = getattr(item, "end_lineno", m_ln) or m_ln
                m_span = m_end - m_ln + 1
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    decs = [f"@{_compact_unparse(d, 20)}" for d in item.decorator_list[:2]]
                    dec_prefix = (" ".join(decs) + " ") if decs else ""
                    kw = "async def" if isinstance(item, ast.AsyncFunctionDef) else "def"
                    ret = f" -> {_compact_unparse(item.returns, 24)}" if item.returns else ""
                    sig = f"    {dec_prefix}{kw} {item.name}({_format_py_args(item.args)}){ret}  # L{m_ln}-L{m_end}"
                    bones_txt: list[str] = []
                    if m_span >= deep_threshold:
                        for b_ln, b_lbl in _extract_py_bones(
                            item.body, source_lines, m_ln, m_end, max_bones=max_bones
                        ):
                            bones_txt.append(f"      L{b_ln}: {b_lbl}")
                    if not q or q in sig.lower() or q in cls_line.lower() or any(q in b.lower() for b in bones_txt):
                        method_lines.append(sig)
                        method_lines.extend(
                            b for b in bones_txt if (not q or q in b.lower() or q in sig.lower())
                        )
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    fld = f"    field {item.target.id}: {_compact_unparse(item.annotation, 28)}  # L{m_ln}"
                    if not q or q in fld.lower() or q in cls_line.lower():
                        method_lines.append(fld)
            if not q or q in cls_line.lower() or method_lines:
                lines_out.append(cls_line)
                lines_out.extend(method_lines)

        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            decs = [f"@{_compact_unparse(d, 20)}" for d in node.decorator_list[:2]]
            dec_prefix = (" ".join(decs) + " ") if decs else ""
            kw = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            ret = f" -> {_compact_unparse(node.returns, 24)}" if node.returns else ""
            fn_line = f"  {dec_prefix}{kw} {node.name}({_format_py_args(node.args)}){ret}  # L{ln}-L{end_ln} ({span}L)"
            bones_txt = []
            if span >= deep_threshold:
                for b_ln, b_lbl in _extract_py_bones(
                    node.body, source_lines, ln, end_ln, max_bones=max_bones
                ):
                    bones_txt.append(f"    L{b_ln}: {b_lbl}")
            if not q or q in fn_line.lower() or any(q in b.lower() for b in bones_txt):
                lines_out.append(fn_line)
                lines_out.extend(
                    b for b in bones_txt if (not q or q in b.lower() or q in fn_line.lower())
                )

        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for tgt in targets:
                if isinstance(tgt, ast.Name) and (
                    tgt.id.isupper() or tgt.id == "__all__" or tgt.id == "__version__" or not tgt.id.startswith("_")
                ):
                    c_line = f"  const {tgt.id}  # L{ln}-L{end_ln}"
                    if not q or q in c_line.lower():
                        lines_out.append(c_line)
        else:
            if not isinstance(node, (ast.Import, ast.ImportFrom, ast.Expr)):
                top_script_stmts.append(node)

    if top_script_stmts and total >= deep_threshold:
        for b_ln, b_lbl in _extract_py_bones(
            top_script_stmts, source_lines, 1, total, max_bones=max_bones
        ):
            entry = f"  L{b_ln}: {b_lbl}"
            if not q or q in entry.lower():
                lines_out.append(entry)

    if q:
        hits = [
            f"  [hit L{idx}] {raw.strip()[:100]}"
            for idx, raw in enumerate(source_lines, 1)
            if q in raw.lower()
        ]
        if hits:
            lines_out.append(f"  --- query hits ({len(hits)}, showing <=15) ---")
            lines_out.extend(hits[:15])

    return lines_out if (not q or len(lines_out) > 1) else []


def outline_polyglot_file(
    path: Path,
    *,
    deep_threshold: int = 80,
    max_bones: int = 20,
    query: str = "",
) -> list[str]:
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [f"=== {path} [READ ERROR: {exc}] ==="]

    source_lines = source.splitlines()
    total = len(source_lines)
    header = f"=== {path.as_posix()} ({total} lines) ==="
    q = query.lower().strip()
    lines_out: list[str] = [header]

    idx = 0
    while idx < total:
        raw = source_lines[idx]
        m = _POLYGLOT_DECL_RE.match(raw) or _POLYGLOT_ARROW_RE.match(raw)
        if m:
            kind = m.groupdict().get("kind", "const-fn")
            name = m.group("name")
            start_ln = idx + 1
            # Approximate brace block end if '{' appears on or right after declaration
            brace_balance = raw.count("{") - raw.count("}")
            end_ln = start_ln
            if "{" in raw or (idx + 1 < total and "{" in source_lines[idx + 1]):
                j = idx + 1
                if "{" not in raw and j < total:
                    brace_balance += source_lines[j].count("{") - source_lines[j].count("}")
                    j += 1
                while j < total and brace_balance > 0:
                    brace_balance += source_lines[j].count("{") - source_lines[j].count("}")
                    j += 1
                end_ln = max(start_ln, j)
            span = end_ln - start_ln + 1
            decl_line = f"  {kind} {name}  # L{start_ln}-L{end_ln} ({span}L)"
            bones: list[str] = []
            if span >= deep_threshold:
                for b_idx in range(start_ln, min(total, end_ln)):
                    b_raw = source_lines[b_idx]
                    if _POLYGLOT_BONE_RE.search(b_raw) or _SECTION_COMMENT_RE.match(b_raw):
                        bones.append(f"    L{b_idx + 1}: {b_raw.strip()[:88]}")
                        if len(bones) >= max_bones:
                            break
            if not q or q in decl_line.lower() or any(q in b.lower() for b in bones):
                lines_out.append(decl_line)
                lines_out.extend(bones)
        idx += 1

    if q:
        hits = [
            f"  [hit L{ln}] {raw.strip()[:100]}"
            for ln, raw in enumerate(source_lines, 1)
            if q in raw.lower()
        ]
        if hits:
            lines_out.append(f"  --- query hits ({len(hits)}, showing <=15) ---")
            lines_out.extend(hits[:15])

    return lines_out if (not q or len(lines_out) > 1) else []


def iter_target_files(targets: Iterable[str], *, max_files: int = 120) -> list[Path]:
    found: list[Path] = []
    for raw in targets:
        p = Path(raw)
        if p.is_file():
            if p.suffix.lower() not in SKIP_EXTS:
                found.append(p)
        elif p.is_dir():
            stack = [p]
            while stack and len(found) < max_files:
                cur = stack.pop()
                try:
                    entries = sorted(cur.iterdir(), key=lambda item: item.name)
                except OSError:
                    continue
                subdirs: list[Path] = []
                for entry in entries:
                    if entry.is_dir():
                        if entry.name in SKIP_DIRS or entry.name.startswith(".") or entry.name.endswith(".egg-info"):
                            continue
                        subdirs.append(entry)
                    elif entry.is_file() and entry.suffix.lower() in CODE_EXTS:
                        found.append(entry)
                        if len(found) >= max_files:
                            break
                for sub in reversed(subdirs):
                    stack.append(sub)
    return found


def scan_versions_summary(root: Path) -> list[str]:
    max_by_key: dict[tuple[str, str], tuple[int, str]] = {}
    if not root.exists():
        return []
    target_dir = root if root.is_dir() else root.parent
    for vdir in target_dir.rglob("_versions"):
        if not vdir.is_dir():
            continue
        for f in vdir.iterdir():
            if not f.is_file() or f.suffix.lower() in SKIP_EXTS:
                continue
            m = _VERSION_FILE_RE.match(f.name)
            if not m:
                continue
            stem, num, ext = m.group("stem"), int(m.group("num")), m.group("ext")
            key = (stem, ext)
            prev = max_by_key.get(key)
            if prev is None or num > prev[0]:
                max_by_key[key] = (num, vdir.relative_to(target_dir).as_posix())
    if not max_by_key:
        return [f"=== _versions summary under {target_dir.as_posix()}: (none) ==="]
    out = [f"=== _versions max backup index under {target_dir.as_posix()} ==="]
    for (stem, ext), (num, rel_dir) in sorted(max_by_key.items()):
        out.append(f"  {stem}{ext}: max=_v{num} ({rel_dir}) -> next={stem}_v{num + 1}{ext}")
    return out


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="AST & lexical code outline + god-function bone X-ray (zero-dependency)."
    )
    parser.add_argument("paths", nargs="*", help="Target files or directories")
    parser.add_argument("--query", "-q", default="", help="Filter symbols/lines by keyword")
    parser.add_argument(
        "--deep-threshold",
        type=int,
        default=80,
        help="Line span threshold to trigger interior bone X-ray (default: 80)",
    )
    parser.add_argument("--max-bones", type=int, default=48, help="Max interior landmarks per block")
    parser.add_argument("--max-files", type=int, default=80, help="Max files when scanning a directory")
    parser.add_argument(
        "--versions",
        default="",
        help="Scan _versions/ max backup numbers under the given repo directory",
    )
    args = parser.parse_args(argv)

    output_chunks: list[str] = []
    if args.versions:
        output_chunks.extend(scan_versions_summary(Path(args.versions)))

    files = iter_target_files(args.paths, max_files=args.max_files)
    for f in files:
        if f.suffix.lower() in (".py", ".pyw"):
            lines = outline_python_file(
                f,
                deep_threshold=args.deep_threshold,
                max_bones=args.max_bones,
                query=args.query,
            )
        else:
            lines = outline_polyglot_file(
                f,
                deep_threshold=args.deep_threshold,
                max_bones=args.max_bones,
                query=args.query,
            )
        if lines:
            output_chunks.extend(lines)

    if not output_chunks:
        print("(no matching symbols or files)")
        return 0

    print("\n".join(output_chunks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
