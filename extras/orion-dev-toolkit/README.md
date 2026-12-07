# Orion Dev Toolkit（按需使用）

独立提供只读源码提纲器 `code_outline.py`、`skills/microkernel-arch/` 架构方法和通用 `skills/version-seal/` 版本封存方法。公开核心与 companion 均不自动安装这些资产。

显式 opt-in：直接执行 `python code_outline.py <授权源码路径>`；需要技能时，由用户将所需技能目录复制到自己管理的 Skills 目录。移除副本即可停用。

权限：提纲器读取用户指定的文本源码并向 stdout 输出结构，目录模式跳过媒体、隐藏目录及历史目录；`--versions` 会显式读取指定目录中的历史版本编号。两个技能本身仅为文档。`version-seal` 调用公开 `archive` CLI，真实封存会在确认后写冷库并移出源文件，默认策略为 `confirm`。远端同步另需用户明确授权。

运行时只用标准库，不访问账户凭据，不自动执行网络请求或部署桌面协议。

独立验证（在本目录执行）：`python -B -m unittest discover -s tests -v`。
