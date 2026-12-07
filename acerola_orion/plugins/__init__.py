# -*- coding: utf-8 -*-
"""
Acerola-Orion 官方可选白帽插件子包 (`acerola_orion/plugins/`).
- 提供独立可插拔的桌面页签与工具扩展（遵循 `OrionPlugin` 协议）
- 所有模块保持纯 stdlib 零外部依赖与严格隐私边界隔离
"""

from __future__ import annotations

import importlib
import importlib.metadata
import logging

from acerola_orion.core.kernel import disabled_plugin_names, plugins_disabled

if not plugins_disabled():
    for _ep in importlib.metadata.entry_points(group="acerola_orion.plugins"):
        if _ep.name.lower() in disabled_plugin_names():
            continue
        try:
            _package = importlib.import_module(_ep.module.split(".", 1)[0])
            for _path in getattr(_package, "ORION_PLUGIN_EXTRA_PATHS", ()):
                if _path not in __path__:
                    __path__.append(_path)
        except Exception:
            logging.getLogger(__name__).warning("Cannot read extra plugin paths for %s", _ep.name, exc_info=True)

__all__: list[str] = []
