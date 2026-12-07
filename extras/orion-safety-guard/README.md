# Orion Safety Guard（按需启用）

独立的标准库命令审阅 Hook，对强制 Git 操作、磁盘破坏指令及根目录递归删除返回 `force_ask`。本包不执行命令、不修改配置、不联网，也不会随 companion 自动部署。

默认 **fail-open**：输入损坏或处理出错时向 stderr 记录错误并返回 `allow`；它是人工审阅辅助，不能替代宿主授权机制。普通 PowerShell `$` 变量及包含危险词的 `git commit -m` 文本不会单独触发确认。

显式 opt-in：将下面的命令加入用户自行管理的官方 `PreToolUse` Hook，使用本机解释器和脚本的实际绝对路径，超时设为 8 秒：

```text
python <repo>/extras/orion-safety-guard/cmd_guard_hook.py
```

stdin 接收 Hook JSON；stdout 返回一条 JSON 决策。支持 `toolCall.args.CommandLine` / `command` 与 `tool_input.command`。删除该 Hook 配置即可停用；本包没有安装器或后台进程。

独立验证（在本目录执行）：`python -B -m unittest discover -s tests -v`。
