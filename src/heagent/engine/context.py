"""单次运行的运行时上下文与状态模型。

本模块属于 ``engine/`` 运行时治理层，定义
:class:`~heagent.agent.loop.AgentLoop` 每次 ``run()`` 期间随迭代演进的**可变元数据**：

- :class:`RunContext` —— 一次 run 的上下文（run_id / session_id / parent_run_id /
  workspace_root / iteration / status / metadata），由
  :meth:`EngineContainer.create_run_context` 产出；每轮迭代经 :meth:`RunContext.touch`
  推进，:class:`~heagent.engine.store.RunStore` 据此持久化快照。
- :class:`RunStatus` —— run 生命周期状态枚举（running / completed / failed）。

设计要点：``RunContext`` 为 Pydantic ``BaseModel``（项目硬约束：跨模块数据用 Pydantic）。
其中 ``metadata`` 字段是策略层与执行层之间的「运行态授权通道」—— :class:`PolicyEngine`
读取其中的 ``approved_tools`` / ``sandboxed_tools`` / ``sandbox_profiles`` /
``sandbox_active`` 判断审批与沙箱授权是否已授予（见 ``policy.py``）。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def iso_now() -> str:
    """返回当前本地时间的 ISO-8601 字符串（秒精度）。

    统一为各模型的时间戳字段（``started_at`` / ``updated_at`` 等）提供一致格式，
    秒精度足够运行记录与租约过期判断使用。
    """
    return datetime.now().isoformat(timespec="seconds")


class RunStatus(StrEnum):
    """单次 agent run 的生命周期状态。

    ``StrEnum`` 使序列化到 JSON 快照时直接得到字符串值（``"running"`` 等）。
    """

    RUNNING = "running"  # 运行中：AgentLoop 正在迭代
    COMPLETED = "completed"  # 已完成：正常产出最终答案
    FAILED = "failed"  # 已失败：抛出异常或被门控终止


# 终态集合：终态唯一写入口 ``RunContext.mark_terminal`` 的合法目标。
_TERMINAL_STATUSES: frozenset[RunStatus] = frozenset({RunStatus.COMPLETED, RunStatus.FAILED})

#: run_id 的合法形状：首字符字母数字，其后字母数字 / ``_`` / ``-``，最长 128。它会拼进路径（快照文件名、
#: rollout 目录、沙箱目录），必须挡住 ``..`` / 分隔符 / 绝对路径。:class:`RunContext` 的字段校验与
#: ``cli/run_history.py`` 的回读守卫共用这一份，两处不会各改各的。
RUN_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$"


class RunContext(BaseModel):
    """与单次 loop 执行关联的可变元数据。

    每次 :meth:`~heagent.agent.loop.AgentLoop.run` 调用持有一个 ``RunContext``，
    随迭代推进（iteration / updated_at / status），并作为运行态授权与持久化的载体。
    """

    # 本 run 唯一标识（uuid4 十六进制）；亦作 RunStore 快照文件名与 ledger 幂等键组成部分。钉 id 的
    # 调用方（HTTP 入口）传进越界片段 / 分隔符时在字段校验上显性失败，不会落成一个文件名。
    run_id: str = Field(default_factory=lambda: uuid4().hex, pattern=RUN_ID_PATTERN, frozen=True)
    # 会话 id（跨轮对话历史）；交互模式按此自动保存 / 恢复消息。
    session_id: str | None = None
    source: str = "unknown"
    # 父 run 的 run_id；子 Agent 经此挂到父 run 树（build_run_tree 聚合依据）。
    parent_run_id: str | None = Field(default=None, frozen=True)
    # 工作区根目录（绝对路径）；PolicyEngine 路径围栏与 file 工具的基线。
    workspace_root: str = Field(default_factory=lambda: str(Path.cwd().resolve()), pattern=r"\S")
    # 运行产物落盘根（工具审计 / 台账等进程级持久记录的基线）；``None`` ⇒ 回退
    # ``workspace_root``。二者只在「围栏根与产物根必须分离」时不同——Story 在独立
    # git worktree 里跑时围栏钉 worktree（写集审计基线随之），而审计台账须落主工作区，
    # 否则随 worktree 移除一并丢失。
    state_root: str | None = None
    # 创建时间戳（ISO-8601 秒精度）。
    started_at: str = Field(default_factory=iso_now)
    # 最近一次 touch 的时间戳；随每次迭代刷新。
    updated_at: str = Field(default_factory=iso_now)
    # 生命周期状态；初始 RUNNING，结束时置 COMPLETED / FAILED。
    status: RunStatus = RunStatus.RUNNING
    # 当前迭代轮次（0 起，每轮 +1）。
    iteration: int = 0
    # 运行态元数据：策略层读 approved_tools / sandboxed_tools / sandbox_profiles /
    # sandbox_active 判断授权；亦承载子 Agent 角色、cron 等附加信息。
    metadata: dict[str, Any] = Field(default_factory=dict)

    def touch(
        self,
        *,
        iteration: int | None = None,
        status: RunStatus | None = None,
    ) -> None:
        """推进上下文时钟，可选更新迭代号 / 状态。

        每轮迭代末尾由 AgentLoop 调用：把 ``updated_at`` 刷新为当前时间，便于 RunStore
        快照体现最新进度。``iteration`` / ``status`` 为 ``None`` 时保持原值不变。
        """
        if iteration is not None:
            self.iteration = iteration
        if status is not None:
            self.status = status
        self.updated_at = iso_now()

    def mark_terminal(self, status: RunStatus, *, iteration: int | None = None) -> None:
        """终态唯一写入口（Phase 2 C2 reducer）：RUNNING → COMPLETED/FAILED。

        ``touch(status=...)`` 是裸 setter，供迭代期刷新；终态写入必须走本方法，
        保证「每个 run 恰好一次终态、终态不可改写」：

        - 传入非终态（``RUNNING``）→ ``ValueError``（用错方法）；
        - 已处终态再写 → ``RuntimeError``（显性失败，不静默覆盖——双写终态属
          编程错误，掩盖它会破坏 resume/审计对终态的信任）。

        取消路径（``CancelledError``）**不**经本方法：status 保持 ``RUNNING``，
        run 视为未完成、可 ``resume()`` 续跑（与 resume 设计一致）。
        """
        if status not in _TERMINAL_STATUSES:
            raise ValueError(f"mark_terminal requires a terminal status, got {status!r}")
        if self.status in _TERMINAL_STATUSES:
            raise RuntimeError(
                f"run {self.run_id} already terminal ({self.status}); refusing to overwrite with {status}"
            )
        self.touch(status=status, iteration=iteration)
