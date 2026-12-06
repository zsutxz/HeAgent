"""用户画像 — 分节管理的 USER.md 用户信息存储。

存储路径：``<data_root>/user/USER.md``
使用 Markdown 二级标题（## Section）作为分节标记。
支持更新单个节而不影响其他节。

接入路径：``cli.py`` 实例化 → ``AgentLoop`` 持有 → 经 ``system_prompt`` 注入 SYSTEM；
LLM 可经 ``profile_update`` 内置工具（``tools/builtins/memory.py``）写入。
"""

from __future__ import annotations

import logging
from pathlib import Path

from heagent.pub.persist import atomic_update_text, atomic_write_text
from heagent.pub.workspace import WorkspacePaths

logger = logging.getLogger(__name__)


class ProfileStore:
    """用户画像存储管理器，支持分节更新。"""

    def __init__(self, path: str | None = None) -> None:
        self._path = Path(path) if path is not None else WorkspacePaths.from_root(Path.cwd()).profile_file

    def load(self) -> str:
        """加载完整的用户画像内容。

        文件被非 UTF-8 编辑器（如 GBK）保存或读取失败（OSError）时跳过本次加载并打一条
        WARNING，而不是抛出：本方法在 run 初始化链上，抛出会把整个 run 带崩，而画像是
        非关键资产（facts.py Z-D12 同款 fail-soft 口径）。文件本体一字不动——以 UTF-8
        重存后画像即恢复。
        """
        if not self._path.exists():
            return ""
        try:
            return self._path.read_text(encoding="utf-8").strip()
        except UnicodeDecodeError as exc:
            logger.warning(
                "USER.md is not valid UTF-8 (%s); skipping profile injection until it is re-saved as UTF-8",
                exc,
            )
            return ""
        except OSError as exc:
            logger.warning(
                "Cannot read %s (%s: %s); skipping profile injection for this run",
                self._path,
                type(exc).__name__,
                exc,
            )
            return ""

    def save(self, content: str) -> None:
        """覆盖保存完整的用户画像（原子写）。"""
        atomic_write_text(self._path, content)

    def update_section(self, section: str, value: str) -> None:
        """更新或追加指定节的值。

        逻辑：
          1. 扫描现有内容，查找 ## {section} 标题
          2. 找到 → 替换该节内容（直到下一个 ## 标题或文件末尾）
          3. 未找到 → 在文件末尾追加新节
        """

        def update(raw: str) -> tuple[str, None]:
            return self._replace_section(raw.strip(), section, value), None

        atomic_update_text(self._path, update)

    @staticmethod
    def _replace_section(current: str, section: str, value: str) -> str:
        # value 里若含 "## X" 行，会成为幽灵节边界：下次对 X 的更新会在错误位置整段替换，
        # 静默破坏画像。显性拒绝（ValueError），不做静默清洗——多行内容应改为列表条目形式。
        if any(line.strip().startswith("## ") for line in value.splitlines()):
            raise ValueError(
                f"section value must not contain '## ' lines (would create a ghost section boundary): {section}"
            )
        header = f"## {section}"
        lines = current.splitlines() if current else []
        new_lines: list[str] = []
        replaced = False
        i = 0
        while i < len(lines):
            if lines[i].strip() == header:
                # 找到目标节：写入新值，跳过旧内容
                new_lines.append(header)
                new_lines.append(value)
                replaced = True
                i += 1
                # 跳过该节下的所有行（直到下一个 ## 标题）
                while i < len(lines) and not lines[i].startswith("## "):
                    i += 1
            else:
                new_lines.append(lines[i])
                i += 1
        # 未找到目标节 → 追加到末尾
        if not replaced:
            if new_lines:
                new_lines.append("")
            new_lines.extend([header, value])
        return "\n".join(new_lines) + "\n"

    def clear(self) -> None:
        """清除用户画像（删除文件）。"""
        if self._path.exists():
            self._path.unlink()
