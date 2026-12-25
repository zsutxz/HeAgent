"""Run 生命周期策略——初始化分叉、非流式主循环体，外加自动续跑的后台投递与收尾。

本模块承载 ``run()`` 的**编排**：状态数据类（``AgentState``/``_RunInit``/``_ResumeState``）、
初始化分叉（恢复 vs 全新）、非流式主循环体，以及自动续跑的后台投递 / drain 序。
成功/失败终结与 ``run_store`` 检查点已拆到 ``heagent.agent.run_persist``（单文件 ≤1000 行硬线），
本模块 re-export 其符号以保持调用面不变。``AgentLoop``（façade）保留同名方法委托至此；
策略独立可测（构造最小 loop 替身即可驱动）。

依赖方向：本模块**运行期不得导入** ``heagent.agent.loop``（loop façade 运行期导入
本模块，反向运行期导入即成环）；``AgentLoop`` 仅作 TYPE_CHECKING 类型引用。
``run_persist`` 是更低的一层：本模块运行期导入它，它只以 TYPE_CHECKING 回引本模块的类型。
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from heagent.agent.auto_resume import (
    AUTO_RESUME_TRIGGER,
    AutoResumeScanner,
    _exc_brief,  # 任务级日志也做异常原文有界化
    clone_loop_for_resume,
    effective_mode,
    is_auto_resume,
    workspace_lock_path,
)
from heagent.agent.cancel_runtime import record_init_cancel, record_user_cancel
from heagent.agent.idle_watchdog import IdleWatchdog

# 终结与持久化策略住在更低一层 ``run_persist``（单文件 ≤1000 行硬线）。此处**再导出**而不是改调用点：
# ``heagent.agent.loop`` / ``stream_runtime`` / ``context_runtime`` 与 tests 都按
# ``heagent.agent.run_lifecycle.<name>`` 定位（CLAUDE.md「monkeypatch 缝是搬移红线」）。
from heagent.agent.run_persist import (
    checkpoint,
    finish_run,
    on_run_failed,
    persist_and_cache,
    start_run_record,
)
from heagent.agent.system_prompt import project_span, resume_system_prompt
from heagent.context.history_window import fit_history_window
from heagent.engine.hooks import SESSION_START
from heagent.pub.exceptions import AgentResumeError
from heagent.pub.persist import LockReplacedError, file_lock
from heagent.pub.safe_logging import safe_log
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage, ToolResult

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from heagent.agent.loop import AgentLoop
    from heagent.engine import RunContext

# ``run_persist`` 五个再导出符号的显式清单：mypy ``no_implicit_reexport`` 只认 ``__all__`` /
# 显式 ``as`` 再导出形态；调用面与 patch 面（``run_lifecycle.<name>``）不变。本模块自有符号不进清单。
__all__ = ["checkpoint", "finish_run", "on_run_failed", "persist_and_cache", "start_run_record"]

logger = logging.getLogger(__name__)

#: 后台投递的自动续跑任务引用（容器级持有防 GC；任务结束后自摘）。
_AUTO_RESUME_TASKS: set[asyncio.Task[Any]] = set()


def _reap_background_task(holder: set[asyncio.Task[Any]], label: str, task: asyncio.Task[Any]) -> None:
    """后台任务收尾：摘掉引用；未取回的异常只记一条（后台任务不得静默炸在无人处）。"""
    holder.discard(task)
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.warning("%s failed (%s)", label, _exc_brief(exc))


def _on_auto_resume_done(task: asyncio.Task[Any]) -> None:
    _reap_background_task(_AUTO_RESUME_TASKS, "auto-resume task", task)


def _on_startup_maintenance_done(task: asyncio.Task[Any]) -> None:
    _reap_background_task(_STARTUP_MAINTENANCE_TASKS, "startup maintenance task", task)


def _pending_auto_resume_tasks() -> list[asyncio.Task[Any]]:
    """在途的后台续跑任务；排除调用者自己（嵌套收尾时自身不计）。"""
    current = asyncio.current_task()
    return [task for task in _AUTO_RESUME_TASKS if not task.done() and task is not current]


def _schedule_auto_resume(candidates: Sequence[str], *, mode: str, loop: AgentLoop) -> asyncio.Task[Any] | None:
    """把 sweep 清单后台投递出去；**本函数恒不 await、恒不抛**。

    ``mode == "off"`` 时直接返 ``None``：不构造扫描器、不打日志，
    也不碰 ``loop`` 的任何属性。``report`` 档跑 ``scan_once``（只列不跑），``resume`` 档跑
    ``submit``（单个后台 task 内串行 判定 → 占位 → 续跑）。

    装配或投递失败一律降级为「本批不续跑」：当前这个新 run 的初始化绝不能被上一轮崩溃的
    善后动作拖住或打断（架构「不打断全新 run」）。
    """
    if mode == "off" or not candidates:
        return None
    try:
        scanner = _build_scanner(loop)
        # 档位单真源：分派与日志一律以 ``scanner.mode`` 为准，形参 ``mode`` 只服务上面那次早退
        # （off 档不碰 loop 任何属性）。二者不一致时按配置侧执行，否则调用点写错档位会让 resume
        # 静默不执行，或 ``scan_once`` 打出与档位不符的 ``mode=`` 行。
        task = (
            asyncio.create_task(scanner.scan_once(candidates))
            if scanner.mode == "report"
            else scanner.submit(candidates)
        )
    except Exception as exc:
        logger.warning("auto-resume scheduling failed (%s); skipping", _exc_brief(exc))
        return None
    if task is not None:
        _AUTO_RESUME_TASKS.add(task)
        task.add_done_callback(_on_auto_resume_done)
    return task


def _build_scanner(loop: AgentLoop) -> AutoResumeScanner:
    """装配扫描器，并把 **workspace 根**一并交给它（与 ``_hold_workspace_lock`` 同一把锁）。

    ``context_dir`` 为空时**不传**该关键字而不是传 ``None``：扫描器内部
    （``workspace_lock_path``）与本模块 ``_hold_workspace_lock`` 都按「缺省 = cwd」推导，两侧仍
    算到同一个文件名；同时不改变既有三参构造点（接线替身只认三个位置参数）。
    """

    def factory() -> AgentLoop:
        return clone_loop_for_resume(loop)

    root = getattr(loop, "context_dir", None)

    def requeue(run_ids: list[str]) -> None:
        """闸门忙时把候选灌回挂起清单：挂起清单只在内存里，不回灌 = 永远不续（见扫描器字段注释）。"""
        pending = loop._pending_auto_resume
        pending.extend(r for r in run_ids if r not in pending)

    if root is None:
        return AutoResumeScanner(loop._runtime, loop.engine, factory, requeue=requeue)
    return AutoResumeScanner(loop._runtime, loop.engine, factory, workspace_root=root, requeue=requeue)


def _deliver_pending_auto_resume(loop: AgentLoop) -> None:
    """投递「挂起」的续跑清单 —— **唯一投递点**，在 run 终结侧。

    ``resume`` 档的 sweep 在 ``init_new_run`` 里跑，而那一刻触发它的前台 run 正要开始干活 ——
    当场投递就是「后台续跑与前台 run 抢同一 workspace」。挂起到这里，前台 run 的消息 / 工具 /
    文件改动都已完成，续跑才开始。

    调用点固定为 ``execute_run`` / ``stream_run`` 的 ``finally``，且**必须在释放 workspace 锁之后**：
    批次的第一步就是抢同一把锁，先投递后释放会让它撞上自己人的锁，整批 ``workspace_busy``。

    取空即清（``list`` + ``clear``）：同一批清单只投递一次，重复投递会撞
    ``already_attempted`` / ``cross_process_claimed`` 并留下误导性的 skip 行。

    档位在**投递这一刻**现求：挂起期间档位若被切走 ``resume``，整批按新档位处置 —— 切到 ``off``
    时这批候选**静默丢弃**（日志无痕迹，排障时先看 ``RUN_AUTO_RESUME_MODE`` 当前值）。
    """
    pending = list(loop._pending_auto_resume)
    if not pending:
        return
    loop._pending_auto_resume.clear()
    _schedule_auto_resume(pending, mode=effective_mode(loop._runtime), loop=loop)


_STARTUP_MAINTENANCE_TASKS: set[asyncio.Task[None]] = set()


async def _startup_maintenance(loop: AgentLoop) -> None:
    """维护三步（后台任务本体）：ledger prune → 陈旧收尾（+auto-resume 处置）→ run prune。

    顺序约束（A84）：收尾必须排在 prune_runs_once 之前——完整论证见
    ``EngineContainer.close_stale_runs_once`` docstring 与 ``docs/architecture/engine.md``，不在此复述。
    """
    await loop.engine.prune_ledger_once()  # 全新 run 启动清理一次；resume 不触发（那次 run 启动已清过）
    closed = await loop.engine.close_stale_runs_once()
    if closed:
        # 档位在这里才求值：``off`` 档不碰 ``loop`` 的挂起清单。
        mode = effective_mode(loop._runtime)
        if mode == "resume":
            # **只挂起，不投递**：触发本次维护的正是当前这个前台 run，当场投递就会让后台续跑与
            # 它并发。投递点在 run 终结侧（``_deliver_pending_auto_resume``）。
            loop._pending_auto_resume.extend(c for c in closed if c not in loop._pending_auto_resume)
        else:
            # ``report`` 档仍当场投递（只列不跑、零执行 ⇒ 没有 workspace 锁风险）。
            _schedule_auto_resume(closed, mode=mode, loop=loop)
    await loop.engine.prune_runs_once()


def _schedule_startup_maintenance(loop: AgentLoop) -> None:
    """把维护三步投到后台，**恒不 await、恒不抛**——首响路径不再为它们停留（T-20261130-6 方案 A）。

    与 ``_schedule_auto_resume`` 同形（create_task + 模块级集合持有 + done callback 摘除）。三条口径：

    - **顺序约束在任务内部原样保住**（A84）：close_stale 先于 prune_runs，见
      :func:`_startup_maintenance`。
    - **auto-resume 处置随迁**：``resume`` 档只挂起（投递点仍在 run 终结侧），``report`` 档当场
      ``_schedule_auto_resume``。语义变化只有一处：维护在后台跑 ⇒ ``resume`` 档的挂起清单可能
      在**本 run 终结之后**才挂入 ⇒ 本 run 的终局投递可能不含本批清单，由下一次投递点取走
      ——不会丢，只可能晚；``report`` 档不受影响（当场投递）。
    - **进程退出前未跑完 = 本进程放弃本轮维护**：去重门未置位 ⇒ 下个进程重做；不做关停排空
      （等维护跑完再退会拖住关停 60s+，得不偿失）。

    测试衔接面：:func:`drain_startup_maintenance`。
    """
    task = asyncio.create_task(_startup_maintenance(loop))
    _STARTUP_MAINTENANCE_TASKS.add(task)
    task.add_done_callback(_on_startup_maintenance_done)


async def drain_startup_maintenance() -> None:
    """等在途启动维护任务全部结束（测试与关停衔接面）。

    快照式循环：等期间新投递的维护任务也会被等到（集合空即返）。任务异常已由 done callback
    取回并记 WARNING，这里只等结束、不再取回。
    """
    while _STARTUP_MAINTENANCE_TASKS:
        await asyncio.gather(*list(_STARTUP_MAINTENANCE_TASKS), return_exceptions=True)


async def _hold_workspace_lock(loop: AgentLoop) -> AsyncExitStack | None:
    """``resume`` 档下让前台 run **非阻塞**地持有 workspace 闸门；返 ``None`` = 这次没持锁。

    三条口径：

    - **只有 ``resume`` 档取锁**（``report`` / ``off`` 直接返 ``None``）：闸门服务的唯一场景是
      「后台续跑可能在跑」，其余两档零执行 ⇒ 取锁只会平白在盘上留一个锁文件。
    - **拿不到就照常跑**（``OSError`` ⇒ 一条 debug + ``None``）：前台 run 是用户正等着的那件事，
      绝不排队、绝不失败。代价是同 workspace 上可能有第二个前台 run 并发（既有行为，不是本闸门
      引入的），而续跑批次会因此让行 —— 方向选对即可：宁可少续一次，不拖慢用户。
    - **调用方必须释放**（``AsyncExitStack.aclose()``）：advisory 锁随进程退出自动释放，但同一
      进程内的后续 run 会一直抢不到 ⇒ 泄漏的后果是「本次启动的续跑静默失效」，故释放点写死在
      ``execute_run`` / ``stream_run`` 的 ``finally`` 第一步顺序里。
    """
    if effective_mode(loop._runtime) != "resume":
        return None
    stack = AsyncExitStack()
    try:
        await stack.enter_async_context(file_lock(workspace_lock_path(getattr(loop, "context_dir", None)), timeout=0))
    except OSError as exc:
        # 非阻塞抢锁失败 = 另一前台 run / 续跑批次正占着同一 workspace（``file_lock`` 到点即抛）。
        logger.debug("workspace lock busy; running without it (%s)", exc)
        await stack.aclose()
        return None
    return stack


async def _acquire_execution_lock(loop: AgentLoop, run_id: str, *, resuming: bool) -> AsyncExitStack | None:
    """取「这条 run 的执行权」锁（落点 ``RunStore.execution_lock_path``），**非阻塞**。

    这把锁答的是盘上另外两条信号都答不了的问题：**这条 run 现在有没有人在跑**。
    ``updated_at`` 只在轮边界刷新（工具 / provider 长调用期间不动），心跳 ``.alive`` 只覆盖
    工具在途，二者都判不出「另一个进程正在执行同一个 run_id」——而人工 ``resume()`` 撞上
    这种在途 run 就是**并发双跑同一个 run_id**（两个执行者各自 checkpoint、互相覆写）。
    锁由执行者持有 ⇒ 它本身就是所有权凭证：不需要猜存活、不需要时序巧合。

    两条口径（方向与 workspace 闸门相反，故意的）：

    - ``resuming=True``（``resume()`` 进来的）：拿不到即 ``AgentResumeError`` **fail-closed**。
      续跑的唯一正当理由是「这条 run 已经没人跑了」；拿不到锁正是反证。不加超时等待——被挡下
      的一方等一次完整 ``resume()``（分钟级）没有收益，让用户看到明确失败更好。
    - ``resuming=False``（全新 run）：``run_id`` 是本次新铸的（``create_run_context``），没有
      别的执行者能持有它，拿不到只可能是文件系统问题 ⇒ 记一条 WARNING **照常跑**。
      前台 run 是用户正等着的那件事，绝不因为一把 advisory 锁把它拖下水。

    崩溃语义：advisory 锁随进程退出自动释放 ⇒ 崩溃留下的 run **没有**持有者，人工恢复照旧
    可以做（用 ``updated_at`` 判活会把 6 小时内的手工崩溃恢复一并拒掉，那是另一个坑）。
    """
    stack = AsyncExitStack()
    try:
        await stack.enter_async_context(file_lock(loop.engine.run_store.execution_lock_path(run_id), timeout=0))
    except OSError as exc:
        await stack.aclose()
        if resuming:
            if isinstance(exc, LockReplacedError):
                # 归因必须分开：这不是「有人正在跑」，恰恰相反——没人跑，只是回收方在取锁窗口里
                # 把锁文件换掉了。对用户仍按 fail-closed 拒绝（不赌），但日志要指向真成因。
                logger.warning(
                    "run %s 的执行权锁在取锁期间被回收替换（%s）：按 fail-closed 拒绝本次续跑，重试一次即可",
                    run_id,
                    _exc_brief(exc),
                )
            raise AgentResumeError(
                f"run {run_id} 正被另一执行者持有（前台 run 或另一个进程正在跑它），拒绝并发续跑；等它结束后再试"
            ) from exc
        logger.warning("run execution lock unavailable for %s (%s); continuing unguarded", run_id, _exc_brief(exc))
        return None
    return stack


async def settle_auto_resume_tasks() -> int:
    """等刚投递的后台续跑批次**自然跑完**，返回等到的条数（短命入口专用）。

    与 :func:`drain_auto_resume_tasks` 的差别是「取不取消」，而这条差别决定了跑不跑得成：
    ``drain`` 服务**进程要走了**（批次留着必被硬杀，取消是最好结局 —— 被取消的 run 盘上留有
    重放起点，其自动续跑就此关闭，可接受：下次启动也没有更好的时机）；本函数服务**刚投递完的
    短命入口**（单次 ``heagent run``：任务此刻才起步，走 ``drain`` 等于把这一批原封不动作废）。

    因此**不取消、不设超时**：单次入口是前台、有人值守的，Ctrl+C 由取消链路兜底。只等未完成的
    任务，集合为空时返回 0（``off`` / ``report`` 档在投递时就不产生长任务）。

    每轮 ``asyncio.wait`` 之后重取快照：等待期间派生的新续跑也要等到，否则会被退出路径取消。
    stale 池有限、链必收敛，循环无活锁面。
    """
    waited = 0
    tasks = _pending_auto_resume_tasks()
    while tasks:
        waited += len(tasks)
        # 不传 timeout ⇒ ``asyncio.wait`` 永不取消被等对象；异常已由 done callback 记账，这里不取回。
        await asyncio.wait(tasks)
        _AUTO_RESUME_TASKS.difference_update(tasks)
        tasks = _pending_auto_resume_tasks()
    return waited


def count_pending_auto_resume_tasks() -> int:
    """在途后台续跑任务数（快照口径；退出路径给用户一行提示用）。"""
    return len(_pending_auto_resume_tasks())


async def settle_after_close(
    close: Callable[[], Awaitable[None]], *, announce: Callable[[int], None] | None = None
) -> None:
    """单次入口收尾序：先 ``close`` 入口服务（不再收新提交），再等批次自然跑完。

    close 的 drain 已由调用方关闭（False），后台续跑的收尾责任在本函数：

    - close 抛 ``Exception``：记账后照常 settle（批次收尾优先），settle 成功才上抛 close 的原
      异常；双抛时先落一条 ERROR 再上抛 settle 的（显性失败，不许静默替换）。
    - close 抛裸 ``KeyboardInterrupt`` / ``SystemExit``：进程正在被打断，不陪分钟级 settle——
      兜底有界 drain 后原样上抛。
    - settle 被打断（如二次 Ctrl+C）：批次失去唯一收尾者，兜底走有界 drain 再原样上抛——批次
      不能裸奔到进程退出（那里是无界 teardown）。
    - ``announce``（可选）在 close 之后、settle 之前调用：计数取自 close 之后的真实快照，
      **为 0 时不调用**（无批次不打扰）；announce 自身抛错只记 WARNING，不许拦收尾；UI 文案
      留在入口层。
    """
    close_error: Exception | None = None
    try:
        await close()
    except Exception as exc:
        close_error = exc
    except BaseException:
        await drain_auto_resume_tasks()
        raise
    if announce is not None:
        pending = count_pending_auto_resume_tasks()
        if pending:
            try:
                announce(pending)
            except Exception as exc:
                # 提示只是知会面：stderr 写不出（如管道已关）也必须把批次等完。
                safe_log(logger, logging.WARNING, "exit announce failed (%s: %s)", type(exc).__name__, _exc_brief(exc))
    try:
        await settle_auto_resume_tasks()
    except BaseException:
        if close_error is not None:
            safe_log(
                logger,
                logging.ERROR,
                "earlier close failure (%s: %s)",
                type(close_error).__name__,
                _exc_brief(close_error),
            )
        await drain_auto_resume_tasks()
        raise
    if close_error is not None:
        if sys.exc_info()[1] is not None:
            # 已有异常在途（如 run 自身失败正待传播）：主因归属不动，close 失败只落 ERROR。
            safe_log(
                logger,
                logging.ERROR,
                "close failure during error propagation (%s: %s)",
                type(close_error).__name__,
                _exc_brief(close_error),
            )
        else:
            raise close_error


async def drain_auto_resume_tasks(timeout: float = 5.0) -> int:
    """取消并等待全部在途后台续跑任务收尾，返回未完成数（退出路径专用）。

    这批任务由容器级集合持有、随进程存活：没有这一步，进程正常退出会把任务硬杀在 ``resume()``
    中途（盘上留半截续跑痕迹）。「下个进程会再续一遍同一 run」不成立：sweep 只收 RUNNING 快照，
    留下的标记 / 重放起点会让后续判据落 ``already_resumed``。集合为空时立即返回 0
    （幂等；``off`` 档从不构造任务，零行为变化）。忽略取消的任务至多等 ``timeout`` 秒：超时记
    一条 WARNING，引用留给它自己的 done callback 在真正结束时摘。
    """
    tasks = _pending_auto_resume_tasks()
    if not tasks:
        return 0
    for task in tasks:
        task.cancel()
    done, pending = await asyncio.wait(tasks, timeout=timeout)
    # wait 返回时 done callback 可能还排在事件循环队列里，这里显式摘引用，「集合已空」不依赖调度时机。
    _AUTO_RESUME_TASKS.difference_update(done)
    unfinished = len(pending)
    if unfinished:
        logger.warning(
            "auto-resume drain unfinished=%d timeout=%.2fs: background resume task(s) ignored cancellation",
            unfinished,
            timeout,
        )
    return unfinished


@dataclass
class AgentState:
    """单次循环执行的可变内部状态（dataclass：轻量、可变、无需序列化）。"""

    messages: list[Message] = field(default_factory=list)  # 当前对话消息列表（SYSTEM/USER/ASSISTANT/TOOL）
    iteration: int = 0  # 当前已执行的迭代轮数（每轮 +1）
    max_iterations: int = 50  # 迭代硬上限，超过即抛 IterationLimitError（BudgetExceeded 子类）
    results: list[ToolResult] = field(default_factory=list)  # 本轮累计的工具执行结果
    # 本次 run 起步时**磁盘上**的会话消息（``None`` = 无会话 / 恢复路径）。落盘时作为内容基线
    # 交给 ``SessionStore.save(base=...)``：并发写者新增的消息不再被整份覆盖。
    session_base: list[Message] | None = None
    # 加载期被**注入窗口**裁掉的历史前缀（``session_history_max_tokens``；空 = 没裁，逐字旧行为）。
    # 只用于收尾落盘时拼回完整会话：它不进 provider 调用、不进压缩 / 窗口重置的判定，也不进快照。
    history_prefix: list[Message] = field(default_factory=list)


@dataclass
class _ResumeState:
    """``resume()`` 注入 ``run()`` 的预构建状态（私有，恢复专用）。

    ``resume()`` 从持久化快照重建出一份「上下文 + 进度」，绕过 ``run()`` 正常的
    会话/系统提示词初始化分支，直接带着旧 run_id 继续跑。
    """

    state: AgentState  # 重建后的循环状态（含历史消息与迭代计数）
    run_context: RunContext  # 沿用的原运行上下文（保留原 run_id）
    prompt: str  # 原 prompt（恢复时仍需作为系统提示词注入的依据）
    system: str | None  # 原系统提示词

    execution_lock_held: bool = False


@dataclass(slots=True)
class _RunInit:
    """``run()`` / ``run_stream()`` 共享的初始化产物。

    与 ``_ResumeState`` 互为双生：``init_or_resume`` 输出统一结构，
    循环体据此进入主循环，不再重复分支逻辑。
    """

    state: AgentState
    run_context: RunContext
    system_content: str | None
    accumulated: TokenUsage
    prompt: str  # 原始 prompt（恢复时可能已替换为 _resume.prompt）
    #: 「这条 run 的执行权」锁的持有栈（见 ``_acquire_execution_lock``）；``None`` = 没取到。
    #: 释放责任在循环体的 ``finally``（``execute_run`` / ``stream_run``），且必须在终态落盘之后。
    execution_lock: AsyncExitStack | None = None


def mask_session_id_on_resume(session_id: str | None, resume: _ResumeState | None) -> str | None:
    """续跑时**屏蔽** ``session_id``：续跑**不拥有**会话文件。

    ``resume()`` / ``resume_stream()`` 本就不传 ``session_id``，但 ``_ResumeState`` 是 ``run()`` 的
    公开形参，任何调用方都能把两者**同时**给它 —— 此时 ``persist_and_cache`` 的收尾是
    ``save(base=None)`` **整份覆写**（续跑路径的 ``session_base`` 恒 ``None``，合并基线无从建立），
    同一 session 的既有轮次一条不剩。屏蔽点放在唯一单写入口之前，这种覆盖在结构上不可达。

    不做「让续跑写会话」：那需要「按 run 段追加」的落盘机件，改动落在全 run 共享的持久化主路径上；
    续跑的内容本就有确定落点 —— run 快照 + 事件流（见 ``resume_runtime``）。

    ``resume is None`` 时原样返回；``session_id is None`` 时不出日志。
    """
    if resume is None or session_id is None:
        return session_id
    logger.warning(
        "Ignoring session_id=%r on resume of run %s: 续跑不拥有会话文件（内容见 run 快照与事件流）",
        session_id,
        resume.run_context.run_id,
    )
    return None


_DELEGATION_DETAIL_KEYS = ("kind", "role", "workflow_step", "workflow_story", "goal_id", "goal_kind")


def _delegation_details(run_context: RunContext) -> dict[str, Any]:
    """为 ``run_started`` 日志行返回被委派 run 的身份信息。

    进度横幅（``cli.display._announce_*``）只写 stderr，因此事后无法从日志文件回答
    「哪个 agent/步骤在何时跑过」。这几个键让被委派的 run 可从 ``logs/heagent-*.log``
    还原；顶层 run 不带这类元数据，日志与此前逐字一致。
    """
    metadata = run_context.metadata or {}
    return {key: metadata[key] for key in _DELEGATION_DETAIL_KEYS if metadata.get(key) not in (None, "")}


# ── 初始化（run / run_stream 共享） ──


async def init_or_resume(
    loop: AgentLoop,
    prompt: str,
    system: str | None,
    session_id: str | None,
    _resume: _ResumeState | None,
    *,
    stream: bool,
) -> _RunInit:
    """统一初始化：恢复模式（_resume → 跳过）或全新运行。

    返回 ``_RunInit`` 供 ``run()`` / ``run_stream()`` 直接消费，
    循环体不再重复分支逻辑。
    """
    # 展示态按 run 重置（恢复也是新的一次 run）：交互模式复用同一 loop 跑多轮，
    # 不清会跨轮串味。放在本函数顶部而非 init_new_run——后者在恢复分支被提前
    # 跳过，会导致 resume 后的状态栏/台账残留上一段 run 的值。
    loop.active_tool = ""
    loop.tool_activity = []
    _started = time.perf_counter()
    # run 起点：``run_elapsed_ms`` 的唯一数据源（含 facade 的 _on_run_failed 路径）。
    loop._run_started_perf = _started
    if _resume is not None:
        # 执行权闸门（H1）：**先取锁、再做任何盘上动作**（emit / SessionStart / 检查点）。
        # 对一条正被别的执行者跑着的 run，连写都不该发生 —— 这条 run 已经有主了。
        exec_lock = None
        registered = False
        if not _resume.execution_lock_held:
            exec_lock = await _acquire_execution_lock(loop, _resume.run_context.run_id, resuming=True)
        try:
            loop.engine.register_run_context(
                _resume.run_context, locked_resume=_resume.execution_lock_held or exec_lock is not None
            )
            registered = True
            resume_details: dict[str, Any] = {"resume": True, "stream": stream}
            # 自动续跑：details 加 ``trigger="auto"`` 而**不改事件类型**；手工 ``resume()`` 的快照不带该标记。
            if is_auto_resume(_resume.run_context):
                resume_details["trigger"] = AUTO_RESUME_TRIGGER
            resume_details.update(_delegation_details(_resume.run_context))
            loop._emit("run_started", run_context=_resume.run_context, details=resume_details)
            # SessionStart 与 init_new_run 同口径（emit 之后触发）：resume 是「同 run_id 上的新一次
            # 尝试」，SessionEnd 在收尾恒发——半生命周期会让成对 hook（计时/审计）在恢复路径失真。
            if loop.engine.hooks is not None:
                await loop.engine.hooks.run_session(SESSION_START, _resume.run_context)
            messages = _resume.state.messages
            has_system = bool(messages and messages[0].role == Role.SYSTEM)
            current = messages[0].content if has_system else None
            summary = current if _resume.run_context.metadata.get("progress_summary") else None
            restored = await asyncio.to_thread(
                resume_system_prompt,
                _resume.system,
                current,
                summary,
                _resume.run_context.workspace_root,
                loop._runtime,
                _resume.run_context.metadata.get("project_context_span"),
            )
            if restored is not None:
                messages[: int(has_system)] = [Message(role=Role.SYSTEM, content=restored)] if restored else []
            # 进主循环前先落一次检查点：下一次落盘要等首个 provider 响应之后，这段窗口内另一进程的
            # 自动续跑判据（锁内二次确认 / 陈旧收尾）只能读盘面——盘上是 RUNNING 且 updated_at 新鲜，
            # 才落 not_closed 且不会被陈旧收尾收走（「有没有人在跑」由执行权锁答，见上面那次取锁）。
            await checkpoint(
                loop, _resume.run_context, prompt=_resume.prompt, system=_resume.system, state=_resume.state
            )
            return _RunInit(
                state=_resume.state,
                run_context=_resume.run_context,
                system_content=_resume.system,
                accumulated=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
                prompt=_resume.prompt,
                execution_lock=exec_lock,
            )
        except BaseException as exc:
            if registered:
                loop.engine.unregister_run_context(_resume.run_context)
            # 取锁之后、交给循环体之前的失败（hook / 检查点写盘 / 取消）：锁不能跟着泄漏到进程退出
            # ——泄漏的后果是这条 run 到进程死前都续不了。用户打断 ⇒ 关锁前先把标记落进盘上旧快照。
            await record_init_cancel(loop, _resume.run_context.run_id, exc)
            if exec_lock is not None:
                await exec_lock.aclose()
            raise
    return await init_new_run(loop, prompt, system, session_id, stream=stream)


async def init_new_run(
    loop: AgentLoop,
    prompt: str,
    system: str | None,
    session_id: str | None,
    *,
    stream: bool,
) -> _RunInit:
    """全新运行的初始化（``run``/``run_stream`` 的「分支①-B」共用）。

    建空白状态与运行上下文 → **取执行权锁** → 恢复会话历史（剔除旧 SYSTEM）→ 拼系统提示词 →
    落 SYSTEM+USER 首条消息 → 写初始运行快照 → 发 run_started 事件。
    返回 ``_RunInit``（与恢复分支同一个产物类型，循环体只认它）。

    ``stream`` 仅决定 run_started 事件 details 的载荷（流式带 ``stream`` 标记，
    非流式带 ``session_id``），与两个入口重构前的行为逐字段一致。
    """
    # 维护三步整体挪出首响路径（T-20261130-6 方案 A）：顺序约束与 auto-resume 处置随迁到
    # _schedule_startup_maintenance（resume 档挂起清单最坏晚一个投递点取走，不丢）。
    state = AgentState(max_iterations=loop.max_iterations)
    accumulated = TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    # 历史注入窗口的裁剪摘要（None = 没裁）；事件在 run_started **之后**发，故先攒在这里。
    trimmed: dict[str, int] | None = None
    run_context = loop._ensure_run_context(session_id=session_id)
    try:
        _schedule_startup_maintenance(loop)
        # 首次写盘前取锁，此阶段中断时还没有本次运行的快照。
        exec_lock = await _acquire_execution_lock(loop, run_context.run_id, resuming=False)
    except BaseException:
        loop.engine.unregister_run_context(run_context)
        raise
    try:
        # 拼装系统提示词（注入 soul/context/skills/facts/profile），先落 SYSTEM——
        # 严格模板（如 Ollama）要求 SYSTEM 必须是消息数组的第一条。本 run 的
        # shell 沙箱工作目录（真正生效时）也在此告知模型。
        system_content = await asyncio.to_thread(
            loop._build_system,
            system,
            prompt=prompt,
            sandbox_workspace=loop._bound_sandbox_workspace(run_context),
            container_workdir=loop._bound_container_workdir(run_context),
        )
        if (span := project_span()) is not None:
            run_context.metadata["project_context_span"] = span
        if system_content:
            state.messages.append(Message(role=Role.SYSTEM, content=system_content))

        # 若指定会话，恢复历史消息（剔除旧 SYSTEM，避免与新系统提示词重复），
        # 置于 SYSTEM 之后、新 USER 提示词之前。
        if loop.session and session_id:
            prior = await asyncio.to_thread(loop.session.load, session_id)
            # 内容基线：**无论 prior 是否为空都要记**——空也表达「我读到的是空」，否则并发写者
            # 在这之后追加的内容会被本次收尾的整份覆盖（这正是台账那条静默丢数据的形状）。
            state.session_base = list(prior)
            history = [m for m in prior if m.role != Role.SYSTEM]
            if history:
                # 注入窗口（``session_history_max_tokens``，0=不限）：只裁**这次**送进 prompt 的历史，
                # 被裁前缀记进 ``history_prefix``，收尾时原样拼回落盘（存储不因预算变短）。
                window = fit_history_window(
                    history,
                    max_tokens=loop._runtime.session_history_max_tokens,
                    model=loop.last_model,
                )
                dropped = len(history) - len(window)
                if dropped:
                    state.history_prefix = history[:dropped]
                    trimmed = {
                        "before": len(history),
                        "after": len(window),
                        "budget": loop._runtime.session_history_max_tokens,
                    }
                    logger.info(
                        "Session '%s': injecting the last %d of %d restored messages "
                        "(%d earlier message(s) kept on disk only; SESSION_HISTORY_MAX_TOKENS=%d)",
                        session_id,
                        len(window),
                        len(history),
                        dropped,
                        loop._runtime.session_history_max_tokens,
                    )
                state.messages.extend(window)
                logger.debug("Restored %d messages from session '%s'", len(window), session_id)

        state.messages.append(Message(role=Role.USER, content=prompt))

        await start_run_record(loop, run_context, prompt=prompt, system=system_content)
        # 流式与非流式**都带** ``session_id``：缺省径（WS / ``POST /api/runs`` 不带 id）现在续的是
        # 「启动工作区最近会话」（T-20261208-1 A1），不记进 ``run_started`` 就没法从日志 / rollout
        # 判某条 run 落在哪条会话。恢复分支的键集不动（``tests/test_auto_resume_contract.py`` 钉着）。
        details: dict[str, Any] = {"session_id": session_id or ""}
        if stream:
            details = {"stream": True, **details}
        details.update(_delegation_details(run_context))
        # 展示态已由 init_or_resume 统一重置（新 run 与恢复路径共用）。
        loop._emit("run_started", run_context=run_context, details=details)
        if trimmed is not None:
            # 上下文事件族（与 ``context_compressed`` 同族）：可机器判读「这次 run 的历史被裁了多少」，
            # 不必去翻 INFO 日志。未裁剪时**一条都不发**，免得每条 run 都多一行噪声。
            loop._emit("history_window_trimmed", run_context=run_context, details=trimmed)
        if loop.engine.hooks is not None:
            await loop.engine.hooks.run_session(SESSION_START, run_context)
        return _RunInit(
            state=state,
            run_context=run_context,
            system_content=system_content,
            accumulated=accumulated,
            prompt=prompt,
            execution_lock=exec_lock,
        )
    except BaseException as exc:
        loop.engine.unregister_run_context(run_context)
        # 初始化中途失败（系统提示词装配 / 会话读盘 / 快照写盘 / 取消）：锁不得泄漏到进程退出。
        # 快照已写出后才被打断的用户取消，趁还持着执行权锁先把标记落盘。
        await record_init_cancel(loop, run_context.run_id, exc)
        if exec_lock is not None:
            await exec_lock.aclose()
        raise


# ── 非流式主循环体 ──


#: P3 完成标记命中后写进 ``RunContext.metadata`` 的键（值 = marker 本身）。
COMPLETION_SIGNAL_METADATA_KEY = "completion_signal"

#: P2 纠正提示的固定抬头：模型只需要知道「格式不对、错在哪、按什么形状重答」。
_OUTPUT_CONTRACT_HINT = (
    "你的上一条回答没有满足输出契约：{problems}。"
    "请重新回答，并把最终结果放进 <{tag}>…</{tag}> 里的**一个 JSON 对象**，形状为 "
    '{{"tag": "<结果名>", "payload": {{ … }}}}。不要输出别的标签块。'
)


async def enforce_output_contract(
    loop: AgentLoop,
    init: _RunInit,
    state: AgentState,
    run_context: RunContext,
    accumulated: TokenUsage,
    response: ProviderResponse | None,
) -> tuple[ProviderResponse | None, TokenUsage, dict[str, Any] | None]:
    """P2 输出契约（E86 R2/R3）：``output_tag`` 为空 ⇒ 原样返回（零额外调用 / 零追加消息）。

    开着时在**同一个 run 内**校验最后一条 assistant 文本：不合规则追加一条 user 纠正消息（带逐条
    问题）重问，预算 ``output_max_retries``；成功 ⇒ 返回解析出的 payload；耗尽 ⇒ ``None`` + WARNING，
    run 仍按 COMPLETED 正常收尾（「模型没按格式答」不是 run 的失败）。

    重问用的是普通 `_call_provider`（哪怕外层是流式入口）：纠正轮不面向用户展示，不必再走流式管道。
    """
    from heagent.agent.output_contract import extract_tagged_json, validate_payload
    from heagent.config import get_settings

    settings = get_settings()
    tag = settings.output_tag
    if not tag:
        return response, accumulated, None
    retries = max(int(settings.output_max_retries), 0)
    problems: list[str] = []
    for attempt in range(retries + 1):
        text = response.content if response is not None else ""
        payload = extract_tagged_json(text, tag)
        problems = [f"缺少可解析的 <{tag}> JSON 块"] if payload is None else validate_payload(payload)
        if not problems:
            return response, accumulated, payload
        if attempt == retries:
            break
        logger.warning("output contract unmet (attempt %d/%d): %s", attempt + 1, retries + 1, "; ".join(problems))
        state.messages.append(
            Message(role=Role.USER, content=_OUTPUT_CONTRACT_HINT.format(problems="; ".join(problems), tag=tag))
        )
        response = await loop._call_provider(state, run_context=run_context)
        if response.usage:
            accumulated = loop._add_usage(accumulated, response.usage)
        loop._append_assistant_message(state, response)
        await checkpoint(loop, run_context, prompt=init.prompt, system=init.system_content, state=state)
    logger.warning("output contract unmet after %d retries (tag=%s): %s", retries, tag, "; ".join(problems))
    return response, accumulated, None


def marker_short_circuits(run_context: RunContext, response: ProviderResponse | None) -> bool:
    """P3 完成标记（E86 R4）：``completion_signal`` 为空 ⇒ ``False``（零扫描）。

    非空时只看**最后一条 assistant 文本的结尾 200 字符**（中段的同名提及不算，见 ``detect_marker``）；
    命中即写 ``metadata["completion_signal"]`` 并返回 ``True``，调用方据此短路后续迭代、直接走既有
    ``finish_run``。**能力储备**：默认空 ⇒ 一次都不扫描，用户开了才生效。
    """
    from heagent.config import get_settings

    marker = get_settings().completion_signal
    if not marker or response is None:
        return False

    from heagent.agent.output_contract import detect_marker

    hit = detect_marker(response.content or "", marker)
    if hit is None:
        return False
    run_context.metadata[COMPLETION_SIGNAL_METADATA_KEY] = hit
    logger.info("completion_signal hit; short-circuiting remaining iterations")
    return True


def record_skipped_tool_calls(loop: AgentLoop, state: AgentState, response: ProviderResponse | None) -> None:
    """命中完成标记后，本轮请求的工具**一律不执行**；补一条显式「未执行」结果占位。

    不补的话转录里就留下无配对的 ``tool_call``：provider 下一轮（同一会话的后续 run）会拒收这段历史，
    且 ``agent/auto_resume.py`` 的 ``_in_flight_tool_id`` 会把它当「在途工具」误判。占位文本写明原因，
    模型下一轮看得到「它没跑」，而不是看到假成功。
    """
    if response is None:
        return
    for call in response.tool_calls:
        loop._append_tool_result(
            state,
            ToolResult(
                tool_call_id=call.id,
                content="not executed: completion signal observed",
                is_error=False,
            ),
        )


async def execute_run(
    loop: AgentLoop,
    prompt: str,
    *,
    system: str | None = None,
    session_id: str | None = None,
    _resume: _ResumeState | None = None,
) -> str:
    """``AgentLoop.run`` 的循环体（行为与拆分前逐行等价）。

    流程分两段：① ``init_or_resume`` → ② 双层主循环（外层 follow-up + 内层
    steering/tool 执行）。``raise`` 留在 except 末尾（显性失败），``finally`` 统一持久化。
    """
    init = await init_or_resume(loop, prompt, system, session_id, _resume, stream=False)
    state = init.state
    run_context = init.run_context
    system_content = init.system_content
    accumulated = init.accumulated

    response: ProviderResponse | None = None
    # workspace 闸门：``resume`` 档下非阻塞持有，拿不到照常跑（见 ``_hold_workspace_lock``）。
    # 取锁必须**在 try 之内**：取消恰好落在这个 await 上时，若在 try 之外就会连 ``finally`` 的三步
    # 一起跳过 —— 会话不落盘、终态不写（快照留 RUNNING）、挂起清单不投递。它只可能抛
    # ``CancelledError``（``OSError`` 已被收成 ``None``），放进 try 不会把「闸门忙」误判成 run 失败。
    lock: AsyncExitStack | None = None
    # P4 无进展看门狗：构造不建任务，``start()`` 在阈值 ``> 0`` 时才真起（默认关 ⇒ 零开销）。
    # 起在 try 之内：取锁若抛在 try 之外，任务会没人收（``finally`` 的 ``stop()`` 也就跑不到）。
    watchdog = IdleWatchdog(run_context)
    try:
        lock = await _hold_workspace_lock(loop)
        watchdog.start()
        with loop._runtime_scope(run_context):
            shortcut = False  # P3 完成标记是否在某一轮命中（命中后不再注入 follow-up）
            # ── 外层循环：follow-up 接续 ──
            while True:
                # ── 内层循环：steering + 工具执行 ──
                while True:
                    # 暂停检查点（协作式）：pause() 后挂在此处，unpause() 继续。
                    # 暂停是**用户行为**——等待期间不计静默，否则 P4 会把「用户按了暂停」判成挂死。
                    with watchdog.hold():
                        await loop._wait_if_paused(run_context)

                    # steering 注入的消息作为用户指令进入下一轮上下文
                    await loop._inject_steering(state)

                    loop._begin_iteration(state, run_context)
                    watchdog.touch()  # P4 进展点：每轮 LLM 调用前
                    response = await loop._call_provider(state, run_context=run_context)
                    if response.usage:
                        accumulated = loop._add_usage(accumulated, response.usage)

                    from heagent.agent.context_runtime import maybe_compress, maybe_window_reset

                    await maybe_compress(loop, state, run_context, response.usage)
                    loop._append_assistant_message(state, response)
                    await checkpoint(loop, run_context, prompt=init.prompt, system=system_content, state=state)

                    if marker_short_circuits(run_context, response):
                        shortcut = True  # P3：命中完成标记 ⇒ 短路后续迭代（工具与 follow-up 都不再跑）
                        record_skipped_tool_calls(loop, state, response)
                        break
                    if not response.tool_calls:
                        break  # 退出内层，进入 follow-up 检查

                    watchdog.touch()  # P4 进展点：工具调用开始
                    # 在途区间不计静默：``shell`` 等工具的合法耗时可远超阈值（挂死工具归 ledger
                    # 120s 租约与 ``run_stale_idle_hours`` 管，见 ``agent/idle_watchdog.py``）。
                    with watchdog.hold():
                        tool_results = await loop._execute_tools(response.tool_calls, state, run_context=run_context)
                    watchdog.touch()  # P4 进展点：工具结果
                    for tool_result in tool_results:
                        loop._append_tool_result(state, tool_result)
                    await checkpoint(loop, run_context, prompt=init.prompt, system=system_content, state=state)
                    await maybe_window_reset(
                        loop, state, run_context, init.prompt, system_content, usage=response.usage
                    )

                # ── follow-up 检查 ──
                if shortcut:
                    break  # P3 已短路
                # 等用户输入（stdin / 回调）期间同样不计静默：那不是「模型卡住」。
                with watchdog.hold():
                    has_follow_up = await loop._inject_follow_up(state)
                if not has_follow_up:
                    break  # 无 follow-up，外层退出
                # 有 follow-up → 继续外层循环，启动新一轮 LLM 调用

            # P2 输出契约（关闭档零开销）：不合规会在同一 run 内重问，结果随收尾写进快照。
            response, accumulated, structured_output = await enforce_output_contract(
                loop, init, state, run_context, accumulated, response
            )
            final_answer = response.content if response is not None else ""
            await finish_run(
                loop,
                run_context,
                init,
                state,
                accumulated,
                final_answer=final_answer,
                structured_output=structured_output,
            )
            return final_answer
    except asyncio.CancelledError:
        # P4 看门狗取消 ≠ 用户取消：走**既有** ``on_run_failed`` 收尾成 FAILED（错误文本由
        # ``IdleTimeoutError`` 给），并把失败**抛出去**——调用方看到的是一次失败，不是 Ctrl+C。
        timeout_exc = watchdog.timeout_error()  # 只认**本次** run 的击杀（盘上残留标记不算）
        if timeout_exc is not None:
            await on_run_failed(loop, run_context, init.prompt, system_content, state, timeout_exc)
            raise timeout_exc from None
        # 用户显式取消（双 Esc / Ctrl+C / HTTP DELETE / GUI 停止）⇒ 落 ``metadata["cancelled"]``，
        # 让这条 run 从此不被自动续跑（A81）；关停 / drain / 看门狗取消不置位 ⇒ 不写。
        await record_user_cancel(loop, run_context, prompt=init.prompt, system=system_content, state=state)
        raise
    except KeyboardInterrupt:
        # 同步直冒的 Ctrl+C（如二次 Ctrl+C 或非 asyncio.Runner 宿主）：只可能是用户动作，
        # 先补置意图再落标记（单次入口首次 Ctrl+C 经 await_in_foreground 走上面的 CancelledError 分支）。
        loop.mark_user_cancelled()
        await record_user_cancel(loop, run_context, prompt=init.prompt, system=system_content, state=state)
        raise
    except Exception as exc:
        await on_run_failed(
            loop,
            run_context,
            init.prompt,
            system_content,
            state,
            exc,
        )
        raise
    finally:
        # 三步**固定顺序**，换序就是功能性破坏：
        # ① 落盘与事后产物 → ② 释放 workspace 锁 → ③ 投递挂起的续跑清单。
        # ②③ 不能互换：投递只建 task，而批次第一步就是抢同一把锁 —— 先投递后释放会让它撞上
        # 自己人、整批 ``workspace_busy``（判据 ``test_resume_starts_only_after_the_triggering_run_finishes``）。
        # P4：先停看门狗再落盘——收尾那段（会话存盘 / 事实采集）比阈值慢时不该被自己判成「无进展」。
        await watchdog.stop()
        try:
            await persist_and_cache(loop, session_id, state, accumulated, run_context)
        finally:
            # 执行权锁：**终态（含 FAILED）落盘之后**才放，续跑的一方因此不可能早于盘面看到终态。
            if init.execution_lock is not None:
                await init.execution_lock.aclose()
            if lock is not None:
                await lock.aclose()
            _deliver_pending_auto_resume(loop)
