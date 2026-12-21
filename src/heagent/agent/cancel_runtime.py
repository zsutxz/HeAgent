"""用户取消的运行栈落点：把「用户已显式取消这条 run」写进 run 快照。

与 :mod:`heagent.agent.resume_runtime` 对称：那个模块把**续跑**的读侧（快照 → 运行状态）收在一处，
本模块只放**取消**的写侧（用户取消意图 → 快照 ``metadata["cancelled"]``）。判据引用见
``docs/architecture/agent.md`` 4.2 的「取消面」段。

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

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING, TypeVar

from heagent.agent.auto_resume import CANCELLED_METADATA_KEY
from heagent.pub.safe_logging import safe_log

if TYPE_CHECKING:
    from collections.abc import Awaitable

    from heagent.agent.loop import AgentLoop
    from heagent.agent.run_lifecycle import AgentState
    from heagent.engine import RunContext

logger = logging.getLogger(__name__)
_ResultT = TypeVar("_ResultT")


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


async def record_init_cancel(loop: AgentLoop, run_id: str, exc: BaseException) -> None:
    """初始化段（主循环的 ``try`` 之前）被用户打断：盘上已有快照的 run 同样带上 ``metadata["cancelled"]``。

    ``init_or_resume`` 先于主循环的 ``try`` 执行，:func:`record_user_cancel` 的取消分支够不着这里；而全新
    运行的 RUNNING 快照在 init 内部就已写出。取消若落在其后的 await（``SessionStart`` hook / 检查点写盘）
    上，没有这一步就留下一份无主、无锁、零痕迹的 RUNNING 快照 —— 下次进程启动的崩溃恢复扫描（或 6 小时后
    的陈旧收尾 + 自动续跑）会把它续起来。

    调用点在仍持有执行权锁时（关锁之前）。口径与主循环的两个分支一致：``KeyboardInterrupt`` 只可能是
    用户动作 ⇒ 先补置意图；``CancelledError`` 只在意图已置位时写（关停 / drain 的取消不置位 ⇒ 不写）；
    其余异常原样放行。只改盘上**已有**的快照——快照还没写出时不凭空造一份。写盘 best-effort
    （理由同 :func:`record_user_cancel`）。
    """
    if isinstance(exc, KeyboardInterrupt):
        loop.mark_user_cancelled()
    elif not isinstance(exc, asyncio.CancelledError) or not loop.user_cancel_requested:
        return
    try:
        snapshot = await loop.engine.run_store.load(run_id)
        if snapshot is not None:
            metadata = dict(snapshot.context.metadata or {})
            metadata[CANCELLED_METADATA_KEY] = True
            snapshot.context.metadata = metadata
            await loop.engine.run_store.save(snapshot)
    except (GeneratorExit, KeyboardInterrupt):
        raise
    except BaseException:  # noqa: BLE001 - 含 CancelledError：写标记失败不得盖住原始中断
        safe_log(
            logger,
            logging.WARNING,
            "Failed to record the user cancellation of run '%s' during init (it stays resumable)",
            run_id,
            exc_info=True,
        )


async def await_in_foreground(loop: AgentLoop, awaitable: Awaitable[_ResultT]) -> _ResultT:
    """在「只有用户 Ctrl+C 会取消外层任务」的前台入口里等一次 run，保证先置意图再取消。

    ``asyncio.Runner`` 的 SIGINT 处理器把首次 Ctrl+C 转成对主任务的 ``CancelledError``。若直接
    ``await loop.run(...)``，取消会沿协程栈直达最内层的 await —— 运行栈的 ``except CancelledError``
    先于外层任何处理跑完，读到的 ``user_cancel_requested`` 还是 ``False``，快照落不下
    ``metadata["cancelled"]``（A81）。

    把被等协程放进子任务并经 ``asyncio.shield`` 等待：外层被取消时 ``shield`` 只打断等待本身、
    不连带取消子任务；外层得以先调 ``loop.mark_user_cancelled()``，再显式取消并回收子任务，最后把
    原始中断原样上抛（不吞退出信号）。若子任务在此之前已自行结束（含自取消），不置用户意图。

    **仅限前台用户入口**（如 ``heagent run``）：凡关停 / drain / 看门狗也会取消外层任务的地方
    （HTTP / WS / cron / dream / auto-resume）**不得**调用，否则非用户取消会被错记成用户取消。
    """
    run_task = asyncio.ensure_future(awaitable)
    try:
        return await asyncio.shield(run_task)
    except (asyncio.CancelledError, KeyboardInterrupt):
        if not run_task.done():
            loop.mark_user_cancelled()
            run_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await run_task
        raise
