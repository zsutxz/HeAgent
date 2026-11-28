"""人格加载器 — 从全局和项目两级 SOUL.md 加载 Agent 人格定义。

两级结构：
  - 全局：~/.heagent/SOUL.md（用户默认人格）
  - 项目：.heagent/SOUL.md（项目特定人格，覆盖全局）

合并策略：项目级存在时使用项目级，否则回退到全局级。不做合并。
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


class SoulStore:
    """SOUL.md 人格加载器，支持全局/项目两级。"""

    def __init__(
        self,
        global_path: str = "~/.heagent/SOUL.md",
        project_path: str = ".heagent/SOUL.md",
    ) -> None:
        self._global = Path(global_path).expanduser()
        self._project = Path(project_path)

    def load(self) -> str | None:
        """加载人格内容。项目级 SOUL.md 覆盖全局级。

        非关键资产（run 初始化链上）读取失败按 fail-soft 降级：WARNING 后当作缺失
        （项目级读失败回退全局级），不抛出——facts.py Z-D12 同款口径（审计 B1）。
        """
        for path in (self._project, self._global):
            if not path.is_file():
                continue
            try:
                content = path.read_text(encoding="utf-8").strip()
            except UnicodeDecodeError as exc:
                logger.warning(
                    "%s is not valid UTF-8 (%s); skipping until it is re-saved as UTF-8",
                    path,
                    exc,
                )
                continue
            except OSError as exc:
                logger.warning("Cannot read %s (%s: %s); skipping for this run", path, type(exc).__name__, exc)
                continue
            return content or None
        return None
