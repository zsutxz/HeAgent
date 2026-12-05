"""由单一显式 HeAgent 工作区根派生的规范路径。

路径双根模型（2026-12-05 裁定）：
- ``root/.heagent`` = **项目声明区**（skills / commands / agents / CONTEXT.md 等），用户编辑、随项目走；
- ``data_root`` = ``~/.heagent/projects/<slug>/`` = **运行态数据区**（runs / sessions / memory /
  backups / audit / console 等），项目树零残留，参照 Claude Code 的 ``~/.claude/projects/`` 布局。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator


#: 用户级 HeAgent 家目录锚点（唯一推导点；``config.GLOBAL_CONFIG_DIR`` 也从这里取）。
def heagent_home() -> Path:
    """用户级 HeAgent 家目录 ``~/.heagent``；env ``HEAGENT_HOME`` 可重定向（测试与便携安装用）。"""
    override = os.environ.get("HEAGENT_HOME")
    return Path(override).expanduser() if override else Path.home() / ".heagent"


def project_slug(root: str | Path) -> str:
    """项目路径 slug：resolve 后非 ``[A-Za-z0-9._-]`` 字符替换为 ``-``（``E:\\AI\\HeAgent`` → ``E--AI-HeAgent``）。

    ``resolve()`` 在 Windows 返回真实盘符大小写 ⇒ 同一项目的两个进程无论 cwd 与大小写写法如何，
    都算出同一 slug——这是 runs / 审计 / tasks 投影跨进程同根的**新真源**，改规则 = 状态分叉。
    """
    resolved = Path(root).expanduser().resolve()
    return re.sub(r"[^A-Za-z0-9._-]", "-", str(resolved))


class WorkspacePaths(BaseModel):
    """一个项目的全部持久运行时路径，由 ``root`` 派生。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    root: Path

    #: 用户级数据家根覆盖；``None`` = 缺省 ``heagent_home()``（测试注入 tmp 家根用）。
    data_home: Path | None = None

    @field_validator("data_home", mode="before")
    @classmethod
    def _resolve_data_home(cls, value: str | Path | None) -> Path | None:
        return Path(value).expanduser().resolve() if value is not None else None

    @field_validator("root", mode="before")
    @classmethod
    def _resolve_root(cls, value: str | Path) -> Path:
        return Path(value).expanduser().resolve()

    @classmethod
    def from_root(cls, root: str | Path, *, data_home: str | Path | None = None) -> WorkspacePaths:
        """由工作区根构造路径对象；只做字符串拼接，不建目录、不做 IO。"""
        return cls(root=Path(root), data_home=Path(data_home) if data_home is not None else None)

    @property
    def data_root(self) -> Path:
        """运行态数据根 ``~/.heagent/projects/<slug>/``：runs / sessions / memory 等产物的真实落点。

        ``data_home`` 覆盖缺省家根（测试注入 tmp 家根）；``data_home=None`` 时每次调用求
        ``heagent_home()``——env 重定向即时生效，不用重建对象。
        """
        home = self.data_home if self.data_home is not None else heagent_home()
        return home / "projects" / project_slug(self.root)

    @property
    def state_dir(self) -> Path:
        """项目声明区 `<root>/.heagent`（skills/commands/agents/CONTEXT.md 等用户编辑物，随项目走）。"""
        return self.root / ".heagent"

    @property
    def sessions(self) -> Path:
        """会话 JSON 目录（每个会话一个文件）。"""
        return self.data_root / "sessions"

    @property
    def skills(self) -> Path:
        """项目级技能根；全局根 `~/.heagent/skills` 同名时优先于这里。"""
        return self.state_dir / "skills"

    @property
    def memory_file(self) -> Path:
        """长期记忆 `MEMORY.md` 的位置。"""
        return self.data_root / "memory/MEMORY.md"

    @property
    def profile_file(self) -> Path:
        """用户画像 `USER.md` 的位置。"""
        return self.data_root / "user/USER.md"

    @property
    def cron_file(self) -> Path:
        """cron 作业定义 `jobs.json` 的位置。"""
        return self.data_root / "cron/jobs.json"

    @property
    def runs(self) -> Path:
        """run 快照目录（每个 run 一个 JSON，runtime_stats 的数据源之一）。"""
        return self.data_root / "runs"

    @property
    def ledger(self) -> Path:
        """幂等账本目录（键的 sha1 作文件名，防同一工作被执行两次）。"""
        return self.data_root / "ledger"

    @property
    def checkpoints(self) -> Path:
        """工作流检查点目录（步骤级断点续跑用）。"""
        return self.data_root / "checkpoints"

    @property
    def sandboxes(self) -> Path:
        """沙箱会话状态目录（容器名/句柄等跨调用状态）。"""
        return self.data_root / "sandboxes"

    @property
    def edit_snapshots(self) -> Path:
        """编辑快照目录（写文件前的留底，误改后悔药）。"""
        return self.data_root / "tmp/edit-snapshots"

    @property
    def console_dir(self) -> Path:
        """网页控制台状态目录（审计、项目登记、配置备份索引都在其下）。"""
        return self.data_root / "console"

    @property
    def env_file(self) -> Path:
        """项目级 ``.env`` —— 配置写入通道**唯一**的目的地（I4：全局 ``~/.heagent/.env`` 永久只读）。"""
        return self.root / ".env"

    @property
    def config_backups(self) -> Path:
        """配置写入前的备份目录（时间戳 + 指纹前缀）。"""
        return self.data_root / "backups"

    @property
    def projects_file(self) -> Path:
        """网页控制台的项目登记表 `projects.json`。"""
        return self.data_root / "console/projects.json"
