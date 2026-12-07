"""Opt-in local command review hook. Errors fail open and are logged to stderr."""
from __future__ import annotations

import json
import ntpath
import re
import shlex
import sys

def check_command(cmd: str):
    if not cmd or not isinstance(cmd, str):
        return None

    lexer = shlex.shlex(cmd, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    try:
        tokens = list(lexer)
    except ValueError:
        return "无法安全解析命令引号，请人工确认。"
    if not tokens:
        return None
    shell = ntpath.basename(tokens[0]).lower().removesuffix(".exe")
    if shell in {"powershell", "pwsh", "cmd", "bash", "sh"}:
        for index, token in enumerate(tokens[1:], 1):
            if token.lower() in {"-command", "-c", "/c", "/k", "-encodedcommand", "-enc"}:
                nested = " ".join(tokens[index + 1:])
                if token.lower() in {"-encodedcommand", "-enc"} or not nested or re.search(r'%|`|\$\(', nested):
                    return "嵌套 shell 执行内容无法安全解析，请人工确认。"
                return check_command(nested)
    without_literals = re.sub(r"'[^']*'", "''", cmd)
    unquoted = re.sub(r'"[^"]*"', '""', without_literals)
    chained = any(token and set(token) <= set(";&|") for token in tokens) or "\n" in unquoted or "\r" in unquoted
    substituted = "$(" in without_literals or "`" in without_literals
    if len(tokens) >= 2 and [token.lower() for token in tokens[:2]] == ["git", "commit"]:
        if chained or substituted:
            return "Git 提交参数包含 shell 执行结构，请人工确认。"
        return None
    # Match argument values after parsing quotes, preserving safe force variants.
    cmd = " ".join(tokens)

    # 1. git push --force / -f / +ref（放行安全的 --force-with-lease 与 --force-if-includes）
    if re.search(r'\bgit\b', cmd, re.IGNORECASE) and re.search(r'\bpush\b', cmd, re.IGNORECASE):
        cleaned = re.sub(r'--force-with-lease(?:=\S*)?', '', cmd, flags=re.IGNORECASE)
        cleaned = re.sub(r'--force-if-includes', '', cleaned, flags=re.IGNORECASE)
        if re.search(r'(?:^|\s)(?:--force(?:=[^\s;|&]+)?|-f|\+[a-zA-Z0-9_./:-]+)(?=\s|[;|&]|$)', cleaned, re.IGNORECASE):
            return "检测到高风险 Git 强制推送指令 (git push --force / -f)，请人工确认后执行。"

    # 2. git reset --hard
    if re.search(r'\bgit\b[^\r\n;|&]*\breset\b[^\r\n;|&]*--hard\b', cmd, re.IGNORECASE):
        return "检测到高风险 Git 硬重置指令 (git reset --hard)，可能导致未提交更改丢失，请人工确认。"

    # 3. git clean -f / -fd / -fx / --force
    if re.search(r'\bgit\b[^\r\n;|&]*\bclean\b[^\r\n;|&]*(?:--force|-[a-zA-Z]*f[a-zA-Z]*)\b', cmd, re.IGNORECASE):
        return "检测到高风险 Git 强制清理指令 (git clean -f)，可能永久删除未跟踪文件，请人工确认。"

    # 4. SQL 毁灭性删库/清表：DROP DATABASE / DROP SCHEMA / TRUNCATE TABLE
    if re.search(r'\bDROP\s+(?:DATABASE|SCHEMA)\b', cmd, re.IGNORECASE):
        return "检测到高危数据库销毁指令 (DROP DATABASE / SCHEMA)，请人工确认。"
    if re.search(r'\bTRUNCATE\s+TABLE\b', cmd, re.IGNORECASE):
        return "检测到高危数据表清空指令 (TRUNCATE TABLE)，请人工确认。"

    # 5. Windows 磁盘格式化 / 分区 / 引导区擦除指令
    if re.search(r'\b(?:Format-Volume|Clear-Disk|diskpart|bcdedit)\b', cmd, re.IGNORECASE):
        return "检测到高危磁盘或系统引导操作指令 (Format-Volume / Clear-Disk / diskpart / bcdedit)，请人工确认。"
    if re.search(r'\bcipher(?:\.exe)?\s+/w\b', cmd, re.IGNORECASE):
        return "检测到磁盘擦除指令 (cipher /w)，请人工确认。"

    # 6. 针对盘符根目录或用户主目录的 rm -rf / Remove-Item -Recurse -Force / rd /s /q
    has_rm_rf = bool(
        re.search(
            r'\brm\b(?=[^\r\n;|&]*(?:-[a-zA-Z]*r[a-zA-Z]*|--recursive))(?=[^\r\n;|&]*(?:-[a-zA-Z]*f[a-zA-Z]*|--force))',
            cmd,
            re.IGNORECASE,
        )
    )
    has_remove_item_rf = bool(
        re.search(
            r'\b(?:Remove-Item|ri|del|erase|rd|rmdir)\b(?=[^\r\n;|&]*-Recurse\b)(?=[^\r\n;|&]*-Force\b)',
            cmd,
            re.IGNORECASE,
        )
        or re.search(r'\b(?:rd|rmdir)\b(?=[^\r\n;|&]*\s/s\b)(?=[^\r\n;|&]*\s/q\b)', cmd, re.IGNORECASE)
    )

    if has_rm_rf or has_remove_item_rf:
        target_patterns = [
            r'(?:^|\s|["\'])/(?:\*|\s|["\']|$)',
            r'(?:^|\s|["\'])~(?:/\*|/\s|/|\\\*|\\\s|\\|\s|["\']|$)',
            r'(?:^|\s|["\'])[a-zA-Z]:[/\\](?:\*|\s|["\']|$)',
            r'\$env:USERPROFILE(?![/\\]\w)',
            r'\$HOME(?![/\\]\w)',
            r'%USERPROFILE%(?![/\\]\w)',
            r'[/\\]Users[/\\][^/\\\s"\']+[/\\]?(?:\*|\s|["\']|$)',
            r'[/\\]home[/\\][^/\\\s"\']+[/\\]?(?:\*|\s|["\']|$)',
        ]
        for pat in target_patterns:
            if re.search(pat, cmd, re.IGNORECASE):
                return "检测到针对根目录或用户主目录的强制递归删除指令，请人工确认。"

    return None


def evaluate_command(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Hook input must be a JSON object")
    call = payload.get("toolCall", {})
    args = call.get("args", {}) if isinstance(call, dict) else {}
    if not args:
        args = payload.get("tool_input", {})
    if not isinstance(args, dict):
        raise ValueError("Tool arguments must be an object")
    command = args.get("CommandLine") or args.get("command") or ""
    reason = check_command(command)
    return {"decision": "force_ask", "reason": reason} if reason else {"decision": "allow"}


def main() -> int:
    try:
        result = evaluate_command(json.load(sys.stdin))
    except (OSError, ValueError, TypeError) as exc:
        print(f"Command safety hook failed open: {exc}", file=sys.stderr)
        result = {"decision": "allow"}
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
