# Acerola-Orion 协议与集成契约

<p align="center">
  <a href="PROTOCOL.md">English</a> · <strong>简体中文</strong> · <a href="README_ZH.md">README</a> · <a href="AGENTS.md">架构与模块导览</a> · <a href="CHANGELOG_ZH.md">更新日志</a> · <a href="LICENSE">许可证</a>
</p>

> **契约基线**：`acerola-orion` **`v2.5.0`** · **作者**：[`琢玹 (zanex-dev)`](https://github.com/zanex-dev) · **源仓**：[`zanex-dev/acerola-orion`](https://github.com/zanex-dev/acerola-orion) · **运行环境**：Python `>=3.15`（`dependencies = []`，标准库 + Win32 `ctypes`） · **CLI**：`acerola-orion` / `orion`
> **双许可边界**：本仓公开协议规范文档（`*PROTOCOL*.md`）按纯 [MIT](https://spdx.org/licenses/MIT.html) 条款开放，复制或再分发本协议规范、模板及其实质部分时须保留版权与许可声明。除上述白名单及自带声明的第三方材料外，其余全部文件均受 **`PolyForm-Noncommercial-1.0.0`** 非商业源码可见许可（[`LICENSE`](LICENSE)）约束；超出 Permitted Purpose 的使用须事先取得 zanex-dev 书面授权。
> **MIT 署名**：Copyright (c) 2026 zanex-dev。再分发时须保留版权与许可声明。

本文档描述已实现的本地统计协议、只读 MCP 接口与可选 Shinobu 集成。源码锚点为 `acerola_orion/protocol.py`、`acerola_orion/bridges/shinobu.py`、`acerola_orion/plugins/shinobu_bridge.py` 与 `acerola_orion/__main__.py`。

---

## 1. 职责边界与单向依赖方向

### 1.1 职责与数据边界

五大底座子系统保持正交：遥测采集本地观测，缓存雷达评估缓存/上下文状态，账本保存结构化统计，保险箱备份文本/SVG 并跳过二进制媒体，守卫管理 Windows 进程生命周期。协议只导出白名单统计，不接管这些职责。

`collect_pulse(home=None, *, radar_state=None)` 返回冻结的 `OrionPulseV1` 数据类，`to_dict()` 添加 `schema="orion.pulse.v1"`。`collect_eoq_status(home=None)` 返回普通 EOQ 状态字典。两者均不创建数据目录、不落盘快照。Pulse 复用雷达目标选择与纯评估逻辑，不运行采样插件钩子。

输出不含对话正文、标题、标识符、本地路径或凭证；账本只读取表行数。独立 UI 桥接会读取 Shinobu 正式发布的端点授权用于回环请求，但授权绝不进入 pulse、工具结果、事件摘要或气泡文本。

### 1.2 依赖方向与可选宿主

```text
CLI pulse / stdio MCP --> 协议采集器 --> 本地统计来源
Shinobu kernel --> OrionPlugin --> 协议采集器
Orion UI host --> ShinobuBridgePlugin --> Shinobu 正式回环 API
```

底座不要求安装 Shinobu。`OrionPlugin` 仅在 `register_tools()` 内延迟导入宿主 `ToolSpec`。UI 桥接使用既有 UI 插槽与后台观测，不改写 Shinobu 配置、对话历史或冻结的 L0 前缀；传感器事件与工具结果沿宿主既有运行期通道传递。

`ACEROLA_ORION_DISABLE_PLUGINS=1|true|yes|on` 跳过 Orion 插件发现。`ACEROLA_ORION_DISABLED_PLUGINS` 支持逗号分隔、不区分大小写的入口点名/插件名/类名，包括 `shinobu_bridge` 和 `ShinobuBridgePlugin`。桥接在注册 UI 与执行网络动作前也检查这些开关。直接运行 `pulse`、`mcp` 时，无论这些开关如何设置，均绕过插件发现。

## 2. 适用边界（Non-Goals）、已知长尾与二代扩展预留接入位

### 2.1 适用边界

V1 提供本地观测与显式控制，不提供远程托管、模型路由、自动审批、自动取消或凭证导出。只读 MCP 没有写工具。可选 UI 桥接仅允许第 3.4 节列出的动作，其中自动雷达气泡是范围明确的例外。

### 2.2 已知限制

| 限制 | 当前行为 |
|---|---|
| 账本时效 | SQLite URI `mode=ro&immutable=1` 仅读已检查点数据库，刻意排除尚未检查点的 WAL 增量；不发起检查点或旁文件写入。 |
| 心跳时效 | `OrionPlugin.sensor()` 仅返回内存快照；注册与调用 `orion_pulse_status` 时刷新，心跳本身不刷新。请查看 `captured_at`。 |
| 守卫平台范围 | 进程与互斥体观测仅在 Windows 可用，其他平台报告 `unsupported` 与空值。 |
| 最小 MCP 传输 | stdio 每行一个 JSON 对象，不支持批量传输、HTTP 端点、资源或提示词接口。初始化返回固定协议版本，不进行版本协商，也不强制握手顺序。 |
| 气泡送达 | 静音/冷却期间的转换记为已见并丢弃，不排队补发；失败发送不消耗成功发送的冷却时间；没有持久重试队列。 |
| 观察器恢复 | 普通观察错误在后台重试；授权错误停止该观察器。恢复端点访问后需重建桥接/宿主以重新启动。 |

### 2.3 二代 `Filter / Denoiser` 扩展边界

本仓尚未实现二代过滤/降噪接口或协商。下游可在核外解释现有统计，但后续处理必须保留无正文输出、只读采集、回环限制与 L0 不可变边界。五章体例本身不代表新增运行期钩子或交付承诺。

## 3. 核心数据、事件、状态机与 L0 / 版本契约

### 3.1 `orion.pulse.v1` 字段契约

| 字段 | 已实现取值 / 含义 |
|---|---|
| `schema` | 固定为 `orion.pulse.v1`，与包版本、MCP 协议版本分别标识。 |
| `captured_at` | 采集开始时的 Unix 纪元秒。 |
| `cache` | `phase` 为 `empty`、`active`、`hot`、`warning`、`cold` 或 `unknown`；`remaining_sec` 非负；`hit_rate` 限定在 `[0, 1]`。 |
| `context` | 非负整数 `tokens`；`limit=200000`；`>=180000` 时 `near_limit=true`；`>=200000` 时 `over_limit=true`。 |
| `eoq` | 下述 `collect_eoq_status()` 对象。 |
| `guard` | Windows 上 `status=ok`，含布尔 `running` 与整数 `language_servers` / `orphans`；其他平台 `status=unsupported`，后三项均为空值。 |
| `ledger` | `status=checkpointed` 与 `sessions`、`steps`、`quota_snapshots` 表行数；缺表按零计数。数据库缺失时 `status=missing`、全部计数为零；SQLite 错误时 `status=unavailable`、全部计数为空值。 |

EOQ 采集成功返回 `status=ok`、`mode=on|skills-only|off`、`guard_enabled`、`plugin_enabled`、`unlocked_windows` 与 `unattended={enabled, expired, expires_at}`。任务接力插件与守卫均开启时为 `on`，仅接力插件开启时为 `skills-only`，否则为 `off`。免限窗口只统计状态条目中 `unrestricted=true` 的数量，不导出会话键。无人值守设置到期后报告 `enabled=false`，不改写文件。读取/解析失败仅返回 `status=unavailable`、`mode=unknown` 和 `unattended={enabled: null}`。

Home 依次使用显式 `home` / CLI `--home`、`ACEROLA_ORION_HOME`、`~/.gemini/acerola_orion`。显式/环境 home 将雷达输入隔离至 `<home>/brain`，EOQ 文件隔离至该 home；未隔离时使用已有雷达与 EOQ 路径解析器。隔离 EOQ 读取 `eoq_guard_config.json`、`.eoq_guard_state.json`、`.eoq_unattended_mode.json`、`.agents/plugins/eoq-task-relay/plugin.json` 及 `config.json` 插件覆盖项。内嵌无人值守设置优先于独立无人值守文件；缺失 JSON 文件按空对象处理。

### 3.2 CLI 与只读 MCP

| 入口 | 契约 |
|---|---|
| `acerola-orion pulse [--json] [--home DIR]` | 打印 pulse JSON；`--json` 使用紧凑输出，否则缩进输出；成功返回 `0`。 |
| `acerola-orion mcp --read-only [--home DIR]` | 在 stdin/stdout 上运行 `serve_mcp()` 至 EOF；`--read-only` 为必需参数；每个响应按单行 NDJSON 立即刷新。 |
| `python -B -m acerola_orion ...` / `orion ...` | 等价命令路由；`-B` 禁止 Python 字节码写入。 |

MCP 使用 JSON-RPC `2.0`。`initialize` 返回 `protocolVersion="2024-11-05"`、`capabilities={"tools": {}}`、`serverInfo={"name": "orion-read-only", "version": "1.0"}`。接受 `notifications/initialized` 与 `ping`；无 `id` 的通知不返回响应。`tools/list` 仅暴露：

| 工具 | 结果 |
|---|---|
| `orion_pulse` | 新采集的 `collect_pulse(home).to_dict()`。 |
| `orion_eoq_status` | 新采集的 `collect_eoq_status(home)`。 |

两者输入 schema 均为空对象且 `additionalProperties=false`。`tools/call` 允许省略 `arguments` 或传 `{}`，拒绝非空参数。结果以 JSON 字符串放入 `result.content[0]={"type": "text", "text": "..."}`；JSON 输出禁止非有限数。

错误码：JSON 解析失败为 `-32700`，非法请求为 `-32600`，非法参数/未知工具为 `-32602`，未知方法为 `-32601`，采集 `ValueError` 为 `-32603`。采集器特定处理范围之外的文件系统错误仍可向上传播；服务不会把所有异常都伪装成成功的空快照。

### 3.3 Shinobu 侧 `OrionPlugin`

`shinobu.plugins` 入口点 `orion` 指向 `acerola_orion.bridges.shinobu:OrionPlugin`（`name="orion"`）。`register_sensors(kernel)` 采集一次并注册 `orion_pulse`。每次心跳返回 `[{"kind": "orion_pulse", "payload": snapshot}]`，注册前返回 `[]`；传感器回调内没有文件系统操作、进程枚举或联网。

`register_tools(kernel)` 以宿主 `ToolSpec` 注册 `orion_pulse_status` 与 `orion_eoq_status`，参数均为空对象。Pulse 工具刷新传感器快照，EOQ 工具只读取 EOQ；处理函数返回 JSON 字符串。MCP 的 pulse 工具名为 `orion_pulse`，Shinobu 工具名为 `orion_pulse_status`。注册与调用均不修改 L0；工具通过宿主注册表挂载，不插入冻结前缀。

### 3.4 Orion 侧 `ShinobuBridgePlugin`

`acerola_orion.plugins` 入口点 `shinobu_bridge` 指向 `acerola_orion.plugins.shinobu_bridge:ShinobuBridgePlugin`。端点优先使用显式 `endpoint_path`；否则读取 `<base>/runtime/endpoint.json`，base 依次取显式 `home`、`SHINOBU_HOME`、`SHINOBU_SUITE_HOME/shinobu`、`~/.shinobu`。

端点 JSON 必须含 `host`、`1..65535` 范围的整数 `port`、不含换行的非空 `token`。主机仅接受 `127.0.0.1`、不区分大小写的 `localhost` 与 `::1`；`localhost` 直接以数字地址连接 `127.0.0.1`，不做 DNS 解析。可选 `url` 必须与主机/端口一致，使用 `http`，且无用户信息、查询串、片段或非根路径。授权仅通过该回环连接的 Bearer 请求头发送。

| 请求 | 触发方式 / 保留数据 |
|---|---|
| `GET /state` | 后台轮询，保留 `idle`、`donut`、`sleepy`、`thinking`、`speaking` 或 `unknown`。 |
| `GET /api/approvals` | 后台轮询，仅保留待审字符串 ID 供显式选择。 |
| `GET /events` | 有界 SSE 观察 `bubble`、`state_changed`、`cancelled`、`done`、`error`。 |
| `POST /api/bubble` | 仅自动通知雷达状态转换，受连接、静音、冷却与在途检查约束。 |
| `POST /api/approvals/{id}/decide` | 显式批准/拒绝操作，载荷 `{"approved": bool, "actor": "acerola_orion"}`；ID 必须属于待审列表、非空且不含 `/`。 |
| `POST /api/chat/cancel` | 显式取消操作，载荷 `{}`；轮询、心跳和雷达变化均不触发取消。 |

SSE 接受有限数字纪元秒或 ISO-8601 字符串 `ts`，无时区日期时间按 UTC 解释。非法时间戳、未知事件类型、非对象载荷，以及 `payload.label="acerola_orion"` **或** `payload.source="acerola_orion"` 的事件均被忽略。`last_event` 仅保留 `{kind, ts}`；合法状态变化会更新状态。收到气泡时最多显示固定本地提示 `Shinobu: bubble`，不显示原正文。

雷达转换以 `(phase, pricing_tier)` 为键。发出文本固定为 `Orion radar: {白名单阶段}; context {非负 token 数}`，附带 `source="external"`、`label="acerola_orion"`、`respect_quiet=true`，不转发标题或详情。有 UI 宿主时通过后台守护线程发送，不弹出前台动作对话框；无宿主的直接调用同步发送。UI 气泡最多一个请求在途；成功发送后开始 **60 秒单调时钟冷却**。静音仅在本地抑制发出气泡与收到气泡的提示，不修改 Shinobu 设置；观察与显式控制仍可使用。

## 4. 嵌合挂载点与异常降级矩阵

UI 桥接通过 `ui/plugin_host.py` 注册头部徽标、延迟 Shinobu 页签、托盘静音开关、雷达事件年龄标记与雷达状态监听器。注册即启动观察但不构建页签控件，首次选中页签才构建控件。窗口销毁调用 `close()`，发出停止信号并在有界等待内回收观察/气泡线程。

| 故障 / 条件 | 已实现降级 |
|---|---|
| Home / 账本缺失 | 不创建数据目录，缺失账本计数为零。 |
| EOQ 文件格式错误 / 不可读 | EOQ 报告 `unavailable`，不修复或写配置。 |
| SQLite 数据无效 | 账本报告 `unavailable`，原数据库与 WAL 不被修改。 |
| 端点缺失 / 离线 / 无效 | 观察器标记断连，异常类变化时记录日志，等待一秒后重试；徽标显示 `offline`，事件年龄标记消失。 |
| HTTP `401` / `403` | 观察器记录 `PermissionError` 并停止，不绕过授权或替换端点。 |
| SSE 安静无数据 | `0.25s` 连接超时与 `0.5s` 读取预算限制观察；安静超时仅结束本次读取。JSON 响应限制为 1 MiB，SSE 帧限制为 64 KiB。 |
| 雷达气泡发送失败 | 标记断连，记录 debug 日志，释放在途状态，保留上次成功发送的冷却时间。 |
| 插件关闭 | 不注册 UI 插槽，不执行桥接网络动作；独立 pulse/MCP 仍可用。 |

观察/控制失败与采集状态分别报告。连接实态以离线徽标为准；此前保留的状态或待审 ID 不代表 Shinobu 当前可达。手动 UI 操作沿宿主显式动作通道执行，不走观察器的自动重试通道。

## 5. 最小可跑拼装范例与排障速查

### 5.1 CLI 与 NDJSON

在仓库根目录运行，也可改用已安装的 `acerola-orion` 命令。MCP 范例在请求后提供 EOF，可退出而不等待交互输入：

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

这些命令不会创建 `.orion-read-only`。输入缺失时返回空/默认观测，不虚构活跃状态；两个命令均不启动 UI 桥接。

### 5.2 无宿主 Python 采集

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

### 5.3 排障与验证锚点

1. **MCP 在参数解析阶段退出**：补上 `--read-only`；工具数据需对 `content[].text` 再做 JSON 解析，不直接位于 `result` 顶层。
2. **传感器时间戳或账本计数陈旧**：调用 `orion_pulse_status` 刷新传感器；账本仍只反映已检查点数据库，采集器不会强制检查点。
3. **Shinobu 徽标持续离线**：在本地核对端点优先级、回环字段和正式端点授权。授权失败时恢复访问后重建桥接，不将端点授权复制进日志或报告。
4. **解除静音后没有气泡**：静音/冷却期间已消费的转换不会补发；等待冷却外的新转换，并检查插件关闭开关与连接状态。
5. **契约验证**：`tests/test_shinobu_bridge.py` 覆盖零落盘采集、MCP、回环校验、SSE 时间戳/防回声、静音/冷却、显式操作与 L0 不变；`tests/test_public_suite.py` 将两份协议文档纳入 clean-room 审计。
