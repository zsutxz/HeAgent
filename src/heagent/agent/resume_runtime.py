"""Resume 策略——从 run_store 快照重建续跑状态（Phase 2 自 loop.py 拆出）。

``AgentLoop.resume`` / ``resume_stream``（façade 公共入口）经 :func:`build_resume_state`
取得 ``(snapshot, _ResumeState | None)``：已完成的 run 返回 ``(snapshot, None)`` 由
façade 直接短路返回缓存答案；未完成则重建「原 prompt + 进度摘要」窗口注入
``run()`` / ``run_stream()`` 续跑。

续跑**不写**会话文件（``session_id`` 被入口屏蔽，见 ``run_lifecycle.mask_session_id_on_resume``）：
续跑内容的落点 = run 快照 + 事件流。
"""

from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from heagent.agent.run_lifecycle import AgentState, _acquire_execution_lock, _ResumeState
from heagent.context.window_reset import WindowReset
from heagent.engine import RunStatus
from heagent.engine.context import RUN_ID_PATTERN
from heagent.pub.exceptions import AgentResumeError

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from heagent.agent.loop import AgentLoop
    from heagent.engine.store import RunSnapshot

logger = logging.getLogger(__name__)


@asynccontextmanager
async def locked_resume_state(
    loop: AgentLoop, run_id: str
) -> AsyncIterator[tuple[RunSnapshot, _ResumeState | None]]:
    """在**执行权锁内**重建 resume 状态（``AgentLoop.resume`` / ``resume_stream`` 的唯一入口）。

    锁的持有期 = 本上下文管理器，调用方必须把整次 ``run()`` / 生成器消费留在 ``async with`` 里：
    生成器被提前放弃又不 ``aclose`` 时锁会一直挂到 GC（``resume_stream`` 内部用 ``aclosing``，
    HTTP / CLI 两个消费点同样如此）。持锁后 ``_ResumeState.execution_lock_held`` 置位，
    ``run_lifecycle.init_or_resume`` 据此**不再二次取锁**——同一进程对同一文件再 flock 一次会
    锁到自己，用户看到的会是「正被另一执行者持有」这种假故障。

    取锁是 fail-closed（``resuming=True``）：拿不到即 ``AgentResumeError``，不等待。
    """
    # 先把 run_id 当**文件名**用的风险挡掉：它在 HTTP / GUI 面是外部输入。
    if re.fullmatch(RUN_ID_PATTERN, run_id) is None:
        raise AgentResumeError(f"No run snapshot found for run_id={run_id!r}")
    lock = await _acquire_execution_lock(loop, run_id, resuming=True)
    if lock is None:  # pragma: no cover - resuming=True 只会抛或返回持有栈，这里纯粹为类型收窄
        # 文案与真正那条失败一致：此处不可达，不该在日志里留下第二种「取不到锁」的说法。
        raise AgentResumeError(
            f"run {run_id} 正被另一执行者持有（前台 run 或另一个进程正在跑它），拒绝并发续跑；等它结束后再试"
        )
    async with lock:
        snapshot, resume = await build_resume_state(loop, run_id)
        if resume is not None:
            resume.execution_lock_held = True
        yield snapshot, resume


async def build_resume_state(loop: AgentLoop, run_id: str) -> tuple[RunSnapshot, _ResumeState | None]:
    """从快照重建恢复状态；已完成的 run 返回 ``(snapshot, None)``。"""
    snapshot = await loop.engine.run_store.load(run_id)
    if snapshot is None:
        raise AgentResumeError(f"No run snapshot found for run_id={run_id!r}")
    if snapshot.context.status == RunStatus.COMPLETED:
        return snapshot, None

    # FAILED 快照仍可恢复：瞬时失败正是 ``resume()`` 存在的理由。
    # ``RunContext.mark_terminal`` 禁止同一 context 二次写终态（fail-loud reducer），
    # 所以这里把 context 重新置为 RUNNING——resume 的语义是「在同一个 run_id 上再起一次尝试」，
    # 而已完成的那次尝试在 checkpoint 链里保留自己的记录。没有这一步，恢复后的首次终态写入
    # 会抛 RuntimeError，随后被 ``on_run_failed`` 掩盖成「第二次写 FAILED」。
    if snapshot.context.status == RunStatus.FAILED:
        snapshot.context.touch(status=RunStatus.RUNNING)
    else:
        # 盘上本就是 RUNNING（崩溃残留）：只推进时钟。``updated_at`` 停在崩溃前的话，另一进程的
        # 陈旧收尾会把「刚被续跑」的 run 当陈旧 run 收走。落盘见 ``run_lifecycle.init_or_resume``。
        snapshot.context.touch()

    progress = snapshot.context.metadata.get("progress_summary")
    if progress:
        messages = WindowReset.build_resume_messages(original_prompt=snapshot.prompt, summary=progress)
    else:
        messages = [m.model_copy(deep=True) for m in snapshot.messages]

    state = AgentState(
        messages=messages,
        max_iterations=loop.max_iterations,
        iteration=snapshot.context.iteration,
    )
    return snapshot, _ResumeState(
        state=state,
        run_context=snapshot.context,
        prompt=snapshot.prompt,
        system=snapshot.system,
    )
