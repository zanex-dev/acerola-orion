<p align="center">
  <img src="assets/hero-banner.png" width="100%" alt="Acerola-Orion — Local Quota Observatory · Token Ledger · Conversation Time-Vault · Event-Driven Exit Guard" />
</p>

<h1 align="center">Acerola-Orion (雅赛劳拉莉昂)</h1>

<p align="center">
  <a href="https://github.com/zanex-dev/acerola-orion/actions/workflows/ci.yml"><img src="https://github.com/zanex-dev/acerola-orion/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/version-v2.5.0-be123c" alt="Version v2.5.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-e11d48.svg" alt="License: PolyForm Noncommercial 1.0.0" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.15%2B%20(0%20deps)-3776AB.svg" alt="Python 3.15+" /></a>
</p>

<p align="center">
  <a href="README.md"><strong>English</strong></a> · <a href="README_ZH.md"><strong>简体中文</strong></a> · <a href="https://github.com/zanex-dev/acerola-orion/blob/6b7585fe975e48d99117c563d914b878a13a30e8/README_ZH.md"><strong>📖 阅读原文</strong></a> · <a href="PROTOCOL_ZH.md">协议契约</a> · <a href="AGENTS.md">架构与模块导览</a> · <a href="docs/PLUGIN_ARCHITECTURE.md">插件架构指南</a> · <a href="CHANGELOG_ZH.md">更新日志</a>
</p>

**这周还剩多少额度？** 在 Windows 上用 Google Antigravity 时，你可以用 Acerola-Orion 查一次剩余额度，也可以打开仪表盘，看看哪天、哪个模型用掉的 token 最多。

不小心删掉了一段聊天？先[看看有没有备份](#vault)。如果之前备份过，就有机会找回来。

<a id="quick-start"></a>

## 先查一次剩余额度

在 Windows 上安装 **Python 3.15 或更新版本**，打开 Antigravity 桌面端。可以[下载源码 ZIP](https://github.com/zanex-dev/acerola-orion/archive/refs/heads/main.zip) 并解压，也可以用 Git 克隆。在包含 `pyproject.toml` 的文件夹里打开 PowerShell，运行下面这条命令。无需先安装软件包或开启后台守卫。

```powershell
python -B -m acerola_orion status --no-record
```

先看报告里的「实时高精度配额桶水位」。例如，`gemini-5h` 显示 `75.000%`，表示该组的 5 小时额度还剩四分之三。周额度另看 `gemini-weekly`。实际显示哪些组取决于客户端返回的数据。

- 看到「离线」时，确认 Antigravity 已启动，等本机语言服务就绪后再试。缺少配额数据不等于额度用尽。
- `--no-record` 会跳过本次配额快照。显示备份状态时，程序仍可能在 `~/.gemini/acerola_orion/` 初始化本地索引。
- 想直接看图，在同一窗口运行 `python -m acerola_orion panel`。图形界面需要 Tkinter。打开面板后会更新本地用量记录。

## 接下来想看什么？

下面的命令都可以在源码目录运行。只选需要的一条即可。

| 你想知道 | PowerShell 命令 | 怎么读结果 |
| --- | --- | --- |
| 过去两周的用量集中在哪天、哪个模型？ | `python -m acerola_orion ledger --days 14` | 按天和模型汇总输入、缓存读取和输出量，另列近期会话。 |
| 这段对话有多长？ | `python -m acerola_orion radar` | 查看上下文大小和缓存命中情况。加 `--mode latest` 可跟踪最新会话。 |
| 配额变化和本机记录对得上吗？ | `python -m acerola_orion audit` | 采样并比较相邻记录。匹配到的步骤太少时，估算会缺少依据。 |
| 只想留一个趋势图？ | `python -m acerola_orion panel --zen` | 在精简面板看一个指标和一张图。点关闭按钮会缩到托盘。 |

**如何理解费用估算？** 剩余比例来自客户端，用量来自本机日志，金额由项目按预设价格和倍率估算。雷达在 18 万和 20 万个 token 处提醒你注意长对话成本。界面里的 `2x` 和 250 秒缓存倒计时都是本地参考值，实际扣费和缓存有效期由服务方决定。

<a id="vault"></a>

## 查找、导出或恢复对话

**备份会保留对话正文。** 用量账本记录计数和会话标题等信息。Orion-Vault 另存会话数据库、摘要、注释和部分文本或 SVG 文件。默认目录为 `~/.gemini/acerola_orion/chat_vault/`。备份会跳过单独的图片、音视频和上传目录，仍请把整个备份目录当作私人数据保管。

1. 运行 `python -m acerola_orion vault status`，查看已备份数量和自动备份开关。
2. 运行 `python -m acerola_orion vault list --deleted`，找出客户端里已删除、备份中仍保留的会话。也可用 `python -m acerola_orion vault search "关键词"` 搜索。
3. 在面板的「对话防删保险箱」里选中会话，先导出 Markdown 核对内容。想放回客户端时再选恢复。在终端里，对应的命令是 `python -m acerola_orion vault export ce81582f` 和 `python -m acerola_orion vault restore ce81582f`，请把示例前缀换成自己的会话 ID 前缀。恢复会写回客户端数据，默认遇到同名会话数据库会停下。

**第一次备份**可以运行 `python -m acerola_orion vault sync`。这会主动备份当前可用的会话，即使自动备份已关。只想在开关开启时同步，可追加 `--auto-only`。

自动备份开关默认开启，自动备份还需要[后台守卫](#guard)或[配套的会话结束钩子](#companion)。单看开关无法判断备份是否已经完成。运行 `python -m acerola_orion vault off` 可以暂停自动备份，旧备份会保留。用 `python -m acerola_orion vault on` 重新开启。

<a id="guard"></a>

## 可选的 Windows 后台守卫

如果退出 Antigravity 后仍有语言服务在运行，可以先用 `python -m acerola_orion guard status` 查看守卫状态。守卫跟踪客户端主进程，确认它退出后，可终止已核对用户、安装目录、进程来源和本地连接信息的残留语言服务。最小化到托盘和退出应用是两种状态。

**守卫会在后台采样配额**，并在自动备份开启时保存会话。只想查用量可以跳过这一节。若想长期使用，先按下方说明安装命令行工具。

| 需要的操作 | 安装后的命令 |
| --- | --- |
| 临时启动或停止，不改登录设置 | `orion guard start` 或 `orion guard stop` |
| 启动并注册当前用户登录自启 | `orion guard install` |
| 核对是否运行、是否已注册 | `orion guard status` |
| 停止并移除托管的自启项 | `orion guard uninstall` |

自启使用 Windows 计划任务 `AcerolaOrionGuard` 和数据目录下的 `start_guard_silent.vbs`。守卫独立于面板运行。关闭面板不会停止它。处理记录见 `guillotine.log`。

## 安装、插件与技术说明

<details>
<summary>安装命令行工具，设置面板和工作区插件</summary>

在源码目录使用准备长期保留的 Python 环境，运行 `python -m pip install -e . --no-deps`。安装后，`orion` 和 `acerola-orion` 都可替代 `python -m acerola_orion`。运行时使用 Python 标准库和 Windows 系统接口。安装阶段可能需要下载构建工具。

- `orion panel --minimized` 直接缩到托盘。`orion shortcut` 添加开始菜单快捷方式，`orion shortcut --remove` 移除它。
- `tasks_board` 展示 `.agents/tasks/` 中的任务和交接记录。`eoq_guard` 提示上下文预算，支持按窗口调整。[了解交接流程](docs/EOQ_HANDOFF_GUIDE.md)。
- `version_vault` 单独管理工作区旧版本。先用 `orion archive status --json` 查看状态，再用 `orion archive scan --workspace .` 查看当前项目的候选项。`orion archive seal --workspace . --dry-run` 可以预览。**确认归档后默认会移走源文件**。想保留原件，请把预览命令中的 `--dry-run` 换成 `--confirm --keep-source`。`orion archive push` 可将归档推送至配置的 Git 远端，请先核对内容和目的地。
- 以上三个插件安装后默认可用。环境变量 `ACEROLA_ORION_DISABLED_PLUGINS` 接受逗号分隔的插件名。`ACEROLA_ORION_DISABLE_PLUGINS=1` 可关闭插件发现。[插件接口](docs/PLUGIN_ARCHITECTURE.md)

</details>

<a id="companion"></a>

<details>
<summary>接入 Antigravity 技能与钩子，或只给助手统计数据</summary>

先运行 `orion companion status`。在希望接入的工程目录执行 `orion companion install --workspace .` 会修改用户配置和当前工程，安装配套技能、插件及钩子。安装前可[查看文件清单](acerola_orion/integrations/antigravity/README.md)。

- `--no-hooks` 跳过全局钩子，`--no-global-skills` 跳过全局技能和插件。`--include-rules` 另加工作区工程规则。`--force` 会覆盖已有受管项。
- 在同一目录运行 `orion companion uninstall --workspace . --remove-workspace --remove-global` 可移除受管项。
- 如果只需要统计，`orion pulse --json` 输出本地汇总，`orion mcp --read-only` 提供只读工具。两者都跳过插件发现，账本只统计已写入主数据库的数据。[协议与字段](PROTOCOL_ZH.md)
- `orion vault export-config --output settings.zip --json` 可将指定配置和数据库副本导出到新文件。导出内容也可能敏感。

</details>

<details>
<summary>核对数据来源，运行测试</summary>

- [本机查询](acerola_orion/rpc.py)只连接 `127.0.0.1`，使用本机语言服务的端口和 CSRF 标记请求状态，无需另行提交 Google 登录凭据。[配额监测](acerola_orion/telemetry.py)还会分析日志中的限流和延迟。它不修改 Antigravity 安装包或代理模型请求。
- [用量账本](acerola_orion/ledger.py)按增量处理 `transcript.jsonl`，没有注释标题时回退到会话 ID 前八位。[缓存雷达](acerola_orion/cache_radar.py)从日志估计缓存状态，支持 `smart_guard`、`latest` 和 `pinned` 三种选窗方式。
- [会话备份](acerola_orion/vault.py)与[进程守卫](acerola_orion/guillotine.py)分别管理会话副本和后台进程。项目以源码提供，请使用本仓库的版本。
- 在源码目录运行 `python -B -m unittest discover -s tests -v` 执行核心测试。

</details>

## 按需扩展包

`companion` 不会安装以下三个扩展。各自的说明页列出了所需权限、启用方式和测试方法。

- [命令安全审阅](extras/orion-safety-guard/README.md) 可在执行特定命令前请你确认。
- [开发工具与方法](extras/orion-dev-toolkit/README.md) 提供代码提纲工具、工程组织与版本管理指南。
- [Shinobu 桥接](extras/orion-shinobu-bridge/README.md) 通过本机连接把 Orion 的统计信息交给 Shinobu。

## 独立项目声明

Acerola-Orion 由开发者独立维护，与 Google 无隶属、赞助或官方关联。软件按许可条款原样提供，使用者自行承担风险。第三方登录工具、反向代理、修改版客户端以及共享或转售账号造成的账号限制由使用者自行负责。

## 许可证

除 MIT 白名单及自带声明的第三方材料外，全仓其余文件适用 [PolyForm Noncommercial License 1.0.0](LICENSE)（`PolyForm-Noncommercial-1.0.0`，非商业源码可见许可）。非商业用途按其条款开放；超出 Permitted Purpose 的使用须事先取得 zanex-dev 书面授权。

公开协议规范（`*PROTOCOL*.md`）按纯 [MIT](https://spdx.org/licenses/MIT.html) 条款开放，复制或再分发本协议规范、模板及其实质部分时须保留版权与许可声明。Copyright (c) 2026 zanex-dev。

`Required Notice: Copyright (c) 2026 zanex-dev (https://github.com/zanex-dev) | Source: https://github.com/zanex-dev/acerola-orion. Licensed under PolyForm Noncommercial License 1.0.0. For PolyForm Noncommercial License 1.0.0 materials only, uses outside its Permitted Purpose require prior written authorization from zanex-dev. MIT materials in Dual-License Scope are excluded.`

**外部贡献**：欢迎通过 Issue 交流与反馈；在未事先签署允许 `zanex-dev` 进行商业双许可的书面贡献者授权协议前，本仓库暂不合并外部代码 PR，也不直接采纳通过 Issue、Discussion 或其他渠道提交的外部可版权代码/文档补丁（无书面协议时仅可基于事实性问题反馈独立实现）。
