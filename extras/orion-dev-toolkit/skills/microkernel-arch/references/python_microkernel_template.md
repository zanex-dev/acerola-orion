# Python 零依赖微内核插件挂载参考模板（标准库 `importlib.metadata`）

适用于 Python 3.15+（或当前最新稳定版）命令行 + Tk/桌面面板类工程，无需引入任何第三方插件框架，约 45 行即可打通 `core` 与 `<app>-private`：

## 1. 地基侧插件加载器（`<app>_core/plugins.py`）

```python
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import Any, Protocol
import logging

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CoreContext:
    app_name: str
    config_dir: str
    extra: dict[str, Any] = field(default_factory=dict)


class PluginModule(Protocol):
    name: str
    def register_cli(self, subparsers: Any, ctx: CoreContext) -> None: ...
    def register_tabs(self, notebook: Any, ctx: CoreContext) -> None: ...
    def register_hooks(self, hooks: dict[str, list[Callable[..., Any]]], ctx: CoreContext) -> None: ...


def discover_plugins(group: str) -> list[Any]:
    loaded: list[Any] = []
    for ep in entry_points(group=group):
        try:
            factory = ep.load()
            loaded.append(factory() if callable(factory) else factory)
        except Exception as exc:
            log.warning("Failed to load plugin %r: %s", ep.name, exc)
    return loaded
```

## 2. 私有扩展包侧注册声明（`<app>-private/pyproject.toml`）

私有仓库单向依赖公开地基包，并通过标准 `entry-points` 自动挂载：

```toml
[project]
name = "mytool-private"
version = "0.1.0"
requires-python = ">=3.15"
dependencies = ["mytool-core>=0.1.0"]

[project.entry-points."mytool.plugins"]
arsenal = "mytool_private.plugin:create_plugin"
```

本机开发环境一次执行：
```powershell
py -m pip install -e ./mytool-core -e ./mytool-private
```
即可在本机获得完整体验，卸载或隔离环境下 `mytool-core` 自动退化为纯净白帽标准版。
