# Orion Shinobu Bridge（按需安装）

将 Orion 的只读统计快照提供给 Shinobu，并在 Orion 面板显示本地 Shinobu 状态、待审项目和事件。公开核心不包含或注册本包；安装后才通过两个 entry point 启用：

```powershell
python -m pip install ./extras/orion-shinobu-bridge
```

运行时仅使用标准库，要求已安装 Acerola-Orion。工具注册时才从 Shinobu 宿主加载 `ToolSpec`。卸载本包或设置 `ACEROLA_ORION_DISABLED_PLUGINS=shinobu_bridge` 可关闭 Orion 侧桥接；全局禁用开关同样生效。

权限与副作用：读取指定端点 JSON 和本地统计；仅允许 `127.0.0.1`、`localhost`、`::1` 回环连接。端点依次来自显式参数、`SHINOBU_HOME`、`SHINOBU_SUITE_HOME/shinobu`、默认 `.shinobu`。除了 GET/SSE 观测，本包有且只有三个 POST 动作：

| 动作 | 路径 | 触发方式 |
|---|---|---|
| 审批决定 | `/api/approvals/{id}/decide` | 用户点击批准或拒绝 |
| 取消生成 | `/api/chat/cancel` | 用户点击取消 |
| 气泡推送 | `/api/bubble` | 雷达状态变化，限频且可静音 |

气泡尊重接收端静音，并携带来源标记防止回声。心跳只返回内存快照；显式状态工具刷新快照并提供采样时间，不改写对话或宿主提示。

独立验证（在本目录执行）：`python -B -m unittest discover -s tests -v`。
