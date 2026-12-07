# AGENTS.md — Acerola-Orion 公开架构导览

任何代码、测试或文档改动前，先核对本页边界，并按符号和行段阅读相关调用链。

## 1. 架构不变量

- 运行时仅使用 Python 标准库与 Win32 ctypes，要求 Python >=3.15。不得新增第三方运行依赖。
- `rpc.ConnectRpcClient` 仅连接 `127.0.0.1`。不得读取凭据库、解密账号令牌或发起外部请求。
- 五核心子系统正交：`telemetry.py` 只读遥测；`cache_radar.py` 只读缓存与上下文水位；`ledger.py` 仅保存结构化统计；`vault.py` 增量备份文本/SVG并物理跳过二进制媒体；`guillotine.py` 管理已验证归属的本地进程句柄。
- `panel.py` 与 `ui/tabs/` 为视图薄壳，只呈现状态和转发事件。内置能力留在 `plugins/`，不反向依赖外部扩展。
- 只改任务授权路径。保留既有备份与历史；需要大改时按任务明确授权的留底方式执行。禁止顺手重构、静默吞错、引入单次使用抽象或改弱测试。

## 2. 分层与入口

```text
acerola_orion/
  __main__.py           CLI、通用启动器部署、只读协议路由
  companion.py          公开 Hooks 与方法资产的可逆装配
  protocol.py           OrionPulseV1 与只读 stdio NDJSON MCP
  core/kernel.py        HookBus、HookEvents、插件生命周期
  plugins/
    __init__.py         可选插件额外模块路径
    eoq_guard.py        中立窗口状态与配置文件基础设施
    eoq_hook.py         上下文预算生命周期守卫
    eoq_plugin.py       中立 CLI、UI、启动器及扩展事件
    task_board*.py      只读任务包与实时状态看板
    version_*.py        版本扫描、冷库、CLI与UI
  integrations/         公开 companion 资产
extras/
  orion-safety-guard/   显式启用的命令人工审阅脚本
  orion-dev-toolkit/    提纲器、架构方法与版本封存技能
  orion-shinobu-bridge/ 独立安装的本地回环桥接包
docs/EOQ_HANDOFF_GUIDE.md  纯方法论状态机与交接协议
```

`orion pulse --json [--home DIR]` 与 `orion mcp --read-only [--home DIR]` 不发现插件、不创建数据目录。账本采用只读 immutable 查询，仅包含已检查点的数据。`protocol.py` 输出字段白名单及统计，不输出正文、路径或凭据。

`orion vault export-config [--home DIR] [--output DIR|FILE.zip] --json` 只导出指定 HOME 的白名单配置与 SQLite 热备，清单仅含相对路径与统计，不初始化保险箱。默认冷库策略为 `confirm`。

`deploy_agyrun_launchers` 保留通用部署兼容函数名；`orion install-launchers --launchers-dir DIR` 写指定受控目录，不注册系统协议。`guard install` 只更新带托管标记的 VBS，并保留隔离 HOME；未知旧脚本不覆盖，卸载仅清理托管副本。

## 3. 插件发现与隔离

`importlib.metadata.entry_points(group="acerola_orion.plugins")` 是唯一外部发现入口。`plugins/__init__.py` 在全局开关允许时，只导入各 entry point 的顶层包，读取其可选 `ORION_PLUGIN_EXTRA_PATHS`，按声明顺序去重追加到 `acerola_orion.plugins.__path__`；不提前加载业务入口。未提供该字段的包保持原行为。`OrionKernel` 随后装配插件与 HookBus。

| 环境变量 | 契约 |
|---|---|
| `ACEROLA_ORION_DISABLE_PLUGINS=1/true/yes/on` | 跳过外部发现及额外路径，中立 Hook 在读取配置前短路 |
| `ACEROLA_ORION_DISABLED_PLUGINS` | 按插件或 entry point 名禁用 |
| `ACEROLA_ORION_HOME` | 隔离配置、状态、统计账本与备份根目录 |
| `ORION_GEMINI_CONFIG_DIR` | 显式 companion / EOQ 配置目录 |
| `EOQ_GUARD_CONFIG` / `EOQ_GUARD_STATE` | 显式 EOQ 配置与状态路径 |

## 4. 八个中立 EOQ 事件

宿主通过 `bus.emit(event_name, context)` 传入单个可变字典。监听器返回值列表不用于决策，输入对象引用保持不变。

| HookEvents 常量 / 事件名 | context 初值 | 认领行为 |
|---|---|---|
| `EOQ_CLI_EXTEND` / `eoq_cli_extend` | `{"parser": ArgumentParser, "handled": False}` | 在创建空 eoq parser 后发出，认领后不添加中立参数 |
| `EOQ_CLI_HANDLE` / `eoq_cli_handle` | `{"cmd": str, "args": Namespace, "handled": False, "result": None}` | CLI 分发前发出，认领后返回 result，退出码 0 有效 |
| `EOQ_EXTRA_LAUNCHERS` / `eoq_extra_launchers` | `{"py_exe": str, "pyw_exe": str, "pkg_root": Path或str, "launchers": dict}` | 返回前原地合入启动器，同名覆盖 |
| `EOQ_UI_REGISTER` / `eoq_ui_register` | `{"ui_host": Any, "handled": False}` | 注册中立 UI 前发出，认领后跳过中立 UI |
| `EOQ_UI_SYNC` / `eoq_ui_sync` | `{"state": CacheRadarState或None, "handled": False}` | 雷达 enrich 与按钮同步前发出，认领后跳过同次中立同步 |
| `EOQ_HOOK_PRE_INVOCATION` / `eoq_hook_pre_invocation` | 生命周期字典 | PreInvocation 中立处理前发出 |
| `EOQ_HOOK_PRE_TOOL_USE` / `eoq_hook_pre_tool_use` | 生命周期字典 | PreToolUse 中立处理前发出 |
| `EOQ_HOOK_POST_TOOL_USE` / `eoq_hook_post_tool_use` | 生命周期字典 | PostToolUse 中立处理前发出 |

生命周期字典为 `{"payload": dict, "config": dict, "state": dict, "now_ep": float, "handled": False, "result": None}`。config 保留用户扩展键，中立默认配置不写入扩展模式字段。认领后跳过中立处理且不重复保存状态；`{}` 也是有效结果。监听器如先写入 handled 与拒绝响应再抛异常，HookBus 记录原异常，调用方保留拒绝响应。重复注册和相同 UI host 不应重复挂载。

## 5. 大文件路标

先用 `rg -n` 定位符号，再切片读取，禁止整仓盲搜或整文件通读。

| 文件 | 符号锚点 |
|---|---|
| `__main__.py` | `deploy_agyrun_launchers`、`build_parser`、`main` |
| `core/kernel.py` | `HookEvents`、`HookBus.emit`、`OrionKernel.discover_plugins` |
| `companion.py` | `_workspace_asset_pairs`、`install_companion`、`uninstall_companion` |
| `plugins/eoq_guard.py` | `control_file_lock`、`load_guard_config`、`set_eoq_window_unrestricted` |
| `plugins/eoq_hook.py` | `load_config`、`save_state`、`dispatch` |
| `plugins/eoq_plugin.py` | `register_cli`、`register_hooks`、`register_ui` |
| `ledger.py` | `OrionLedger`、`compute_rate_audit` |
| `vault.py` | `export_config`、`_backup_sqlite`、`OrionVault.restore_conversation` |
| `guillotine.py` | `_build_guard_launcher_vbs`、`write_guard_launcher` |
| `plugins/task_board.py` | `_read_task_live`、`scan_task_board` |
| `plugins/version_scanner.py` | `scan_workspace_versions` |
| `plugins/version_vault.py` | `WorkspaceVersionVault`、`restore_snapshot` |

## 6. 验证映射与交卷

| 测试 | 覆盖 |
|---|---|
| `tests/test_kernel.py`、`test_core_hooks.py` | 裸核、发现、钩子隔离 |
| `tests/test_eoq_events.py` | 八事件认领、异常拒绝、扩展键与额外路径 |
| `tests/test_eoq_hook.py`、`test_plugin_eoq_guard.py` | 中立预算守卫与 UI |
| `tests/test_protocol.py` | Pulse/MCP 零落盘、字段白名单、无插件发现 |
| `tests/test_vault_export_config.py`、`test_guard_launcher.py` | 配置导出与托管 VBS |
| `tests/test_live_rate_audit.py` | 纯区间配额斜率、4N 锚点与漂移 |
| `tests/test_plugin_tasks_board.py`、`test_plugin_version_vault.py` | 看板与冷库 |
| `tests/test_companion_installer.py`、`test_panel_ui_slots.py` | 非破坏装配与视图插槽 |
| `tests/test_daily_log_archive.py`、`test_public_suite.py` | 轮转、综合回归与洁净室 |

日常先运行受影响模块。新增文件、导入或架构文档改动后必跑 `python -B -m unittest discover -s tests -p test_public_suite.py -k clean_room -v`。全量使用 `python -B -m unittest discover -s tests -v`；三个 extras 各在自己的目录运行相同 discover 命令。提交前检查每个提交的补丁与新增行，保留公开上游兼容解析与隐私跳过名单。

交卷必须报告本轮实际命令、退出码和未解决问题，不能凭推演宣称通过。外部 UI 插槽细节按需读 `docs/PLUGIN_ARCHITECTURE.md`；方法论见 `docs/EOQ_HANDOFF_GUIDE.md`。不得在源码子包新增重复架构路标。
