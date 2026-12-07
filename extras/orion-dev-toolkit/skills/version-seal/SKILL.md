---
name: version-seal
description: 用户要求封版或外迁旧版本时，使用公开 archive CLI 扫描、确认并校验封存。
---

# Version Seal

1. 在用户授权的项目内执行 `python -m acerola_orion archive scan --json`，核对候选、当前最新版、固定保护项与媒体隔离结果。
2. 呈报具体候选；默认 `confirm` 策略要求确认后才能外迁。失活整项目需额外授权，不能随普通旧版一起处理。
3. 使用 `python -m acerola_orion archive seal --project <项目名> --category versions_dir --confirm --reason "已确认的封版" --json`，执行双向 SHA-256 校验并保留冷库索引。
4. 用 `archive status --json`、`archive jobs --json`、`archive list --json` 核实状态；需要恢复时使用 `archive restore <snapshot_id> --json`。

禁止手工删除历史副本或冷库对象。任何远端同步都需用户明确授权；本技能不自动推送，也不更改系统协议或启动器。
