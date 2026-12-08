"""用户取消的运行栈落点：把「用户已显式取消这条 run」写进 run 快照。

与 :mod:`heagent.agent.resume_runtime` 对称：那个模块把**续跑**的读侧（快照 → 运行状态）收在一处，
本模块只放**取消**的写侧（用户取消意图 → 快照 ``metadata["cancelled"]``）。判据引用见
``docs/frame/agent.md`` 4.2 的「取消面」段。

为什么需要一次显式写盘（A81，2026-12-08 用户裁定）：取消路径**不进**
``run_lifecycle.on_run_failed``（``CancelledError`` 是 ``BaseException``），``finally`` 里的
``persist_and_cache`` 又只存会话、不存 run 快照 ⇒ 用户取消后快照停在 ``RUNNING`` 且**没有任何
取消痕迹**；``RunStore.close_stale_running`` 在 6 小时后把它收尾成 ``FAILED``，自动续跑据此判
它可续 —— 用户明确取消过的 run 会被续起来。标记落盘后 ``auto_resume._rejection`` 直接给
``REASON_CANCELLED``。

**只写用户发起的取消**：调用点先看 ``AgentLoop.user_cancel_requested``（由取消入口在
``task.cancel()`` **之前**置位）。服务关停 / drain / 看门狗超时的取消不置位 ⇒ 不写标记，
那些 run 的续跑兜底仍是 sweep + ``already_resumed`` —— 刻意不做成「任何取消都永不再续」。

依赖方向：``agent → engine.store``（快照）/ ``agent → agent.auto_resume``（常量单源）。本模块
不认识 ``AgentLoop`` 的实现，只依赖它的两个公开成员（``user_cancel_requested`` /
``engine.run_store``），故循环导入在 ``TYPE_CHECKING`` 侧。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from heagent.agent.auto_resume import CANCELLED_METADATA_KEY
from heagent.pub.safe_logging import safe_log

if TYPE_CHECKING:
    from heagent.agent.loop import AgentLoop
    from heagent.agent.run_lifecycle import AgentState
    from heagent.engine import RunContext

logger = logging.getLogger(__name__)


async def record_user_cancel(
    loop: AgentLoop,
    run_context: RunContext,
    *,
    prompt: str,
    system: str | None,
    state: AgentState,
) -> bool:
    """把「用户已显式取消这条 run」写进快照 ``metadata["cancelled"]``，返回是否落盘。

    三个调用点（``run_lifecycle.execute_run`` 与 ``stream_runtime.stream_run`` 的取消分支）
    形状一致：先在 ``except asyncio.CancelledError`` 里调本函数，再 ``raise``。

    写盘用 :meth:`RunStore.checkpoint`：本 run 此刻正持有自己的执行权锁，另取会撞上自己；
    取消状态下再 await 可能立刻收到第二次 ``CancelledError``，故按 best-effort 处理
    （吞掉写盘失败、记 WARNING，取消语义仍由调用方的 ``raise`` 保留）。

    返回 ``True`` = 标记已落盘；``False`` = 不是用户取消（未置位）或写盘失败。
    """
    if not loop.user_cancel_requested:
        return False
    metadata = dict(run_context.metadata or {})
    metadata[CANCELLED_METADATA_KEY] = True
    run_context.metadata = metadata
    try:
        await loop.engine.run_store.checkpoint(
            run_context,
            prompt=prompt,
            system=system,
            messages=state.messages,
            results=state.results,
        )
    except (GeneratorExit, KeyboardInterrupt):
        raise
    except BaseException:  # noqa: BLE001 - 含 CancelledError：写标记失败不得盖住原始取消
        safe_log(
            logger,
            logging.WARNING,
            "Failed to record the user cancellation of run '%s' (it stays resumable)",
            run_context.run_id,
            exc_info=True,
        )
        return False
    return True
