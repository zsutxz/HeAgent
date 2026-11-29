"""Run 生命周期策略——初始化、主循环体、终结与持久化（Phase 2 自 loop.py 拆出）。

本模块承载 ``run()`` 的完整生命周期：状态数据类（``AgentState``/``_RunInit``/
``_ResumeState``）、初始化分叉（恢复 vs 全新）、非流式主循环体、成功/失败终结与
``run_store`` 检查点。``AgentLoop``（façade）保留同名方法委托至此；策略独立可测
（构造最小 loop 替身即可驱动）。

依赖方向：本模块**运行期不得导入** ``heagent.agent.loop``（loop façade 运行期导入
本模块，反向运行期导入即成环）；``AgentLoop`` 仅作 TYPE_CHECKING 类型引用。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from heagent.agent.auto_resume import (
    AUTO_RESUME_ERROR_PREFIX,
    AUTO_RESUME_METADATA_KEY,
    AUTO_RESUME_TRIGGER,
    AutoResumeScanner,
    clone_loop_for_resume,
    effective_mode,
    is_auto_resume,
)
from heagent.engine import RunContext, RunStatus
from heagent.engine.hooks import SESSION_END, SESSION_START
from heagent.events.protocol import error_kind_for
from heagent.pub.safe_logging import safe_log
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage, ToolResult

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heagent.agent.loop import AgentLoop

logger = logging.getLogger(__name__)

#: 后台投递的自动续跑任务引用（容器级持有防 GC；任务结束后自摘）。
_AUTO_RESUME_TASKS: set[asyncio.Task[Any]] = set()


def _on_auto_resume_done(task: asyncio.Task[Any]) -> None:
    """后台任务收尾：摘掉引用；未取回的异常只记一条（后台任务不得静默炸在无人处）。"""
    _AUTO_RESUME_TASKS.discard(task)
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.warning("auto-resume task failed (%s: %s)", type(exc).__name__, exc)


def _schedule_auto_resume(candidates: Sequence[str], *, mode: str, loop: AgentLoop) -> asyncio.Task[Any] | None:
    """把 sweep 清单后台投递出去（AD-80-3）；**本函数恒不 await、恒不抛**。

    ``mode == "off"`` 时直接返 ``None``：不构造扫描器、不打日志（INV-1 关档逐字等价），
    也不碰 ``loop`` 的任何属性。``report`` 档跑 ``scan_once``（只列不跑），``resume`` 档跑
    ``submit``（单个后台 task 内串行 判定 → 占位 → 续跑）。

    装配或投递失败一律降级为「本批不续跑」：当前这个新 run 的初始化绝不能被上一轮崩溃的
    善后动作拖住或打断（架构「不打断全新 run」）。
    """
    if mode == "off" or not candidates:
        return None
    try:
        scanner = AutoResumeScanner(loop._runtime, loop.engine, lambda: clone_loop_for_resume(loop))
        # 档位单真源（E80 三审镜头二 F1）：分派与日志一律以 ``scanner.mode`` 为准，形参 ``mode``
        # 只服务上面那次「off 档不碰 loop 任何属性」的早退（INV-1 的判据正是「不读 loop」）。
        # 二者不一致时按配置侧执行 —— 否则调用点写错档位会让 resume 静默不执行（``submit`` 返
        # ``None`` ⇒ 零日志零动作），而 ``scan_once`` 又可能打出与档位不符的 ``mode=`` 行。
        task = (
            asyncio.create_task(scanner.scan_once(candidates))
            if scanner.mode == "report"
            else scanner.submit(candidates)
        )
    except Exception as exc:
        logger.warning("auto-resume scheduling failed (%s: %s); skipping", type(exc).__name__, exc)
        return None
    if task is not None:
        _AUTO_RESUME_TASKS.add(task)
        task.add_done_callback(_on_auto_resume_done)
    return task


async def drain_auto_resume_tasks(timeout: float = 5.0) -> int:
    """取消并等待全部在途后台续跑任务收尾；返回**未完成数**（A82② / R4 的退出面）。

    为什么需要：``_schedule_auto_resume`` 投递的任务是「容器级持有、随进程退出」的后台 task，此前
    没有任何 shutdown 钩子 —— 进程正常退出时它被硬杀在 ``resume()`` 中途，而下一个进程的 sweep
    看到快照仍是 FAILED 会**再续一遍**同一 run。退出前显式 cancel + 有界 await 把「退出中途」收成
    一个确定点：盘上要么是 S03 清理后的「没续过」，要么是 ``resume()`` 自己写下的终态。

    幂等：集合为空（含 ``off`` 档，从未构造过任务）时**立即返回 0**，不建协程、不 await、不打日志
    —— ``off`` 档因此零行为变化，重复调用也恒返 0。

    有界：``asyncio.wait(..., timeout=timeout)`` 只保证「至多等 ``timeout`` 秒」。忽略取消的任务
    留在集合里，由它自己的 done callback（``_on_auto_resume_done``）在真的结束时摘引用；未完成数
    > 0 时记一条 WARNING（含未完成数与 timeout）—— 关停路径上静默丢任务正是 A82② 要消除的形状。

    为什么要先物化清单：``_on_auto_resume_done`` 会在任务结束的瞬间改写集合，边遍历边 cancel 会
    ``RuntimeError: Set changed size during iteration``。跳过的两类：已 ``done()`` 的（无需取消）与
    ``asyncio.current_task()``（取消自己只会让调用方立刻吃 ``CancelledError``，而调用方正是负责
    收尾的那个人）。
    """
    tasks = [task for task in _AUTO_RESUME_TASKS if not task.done() and task is not asyncio.current_task()]
    if not tasks:
        return 0
    for task in tasks:
        task.cancel()
    done, pending = await asyncio.wait(tasks, timeout=timeout)
    # 已收尾的那批在此显式摘引用，不依赖 callback 的调度时机：``asyncio.wait`` 返回时 done callback
    # 可能还排在事件循环队列里，而调用方紧接着就要断言「集合已空」（退出路径没有第二次机会）。
    # 这是 ``_on_auto_resume_done`` 的幂等补位（同为 ``discard`` 语义），不是第二条所有权路径。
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
    # 交给 ``SessionStore.save(base=...)``：并发写者新增的消息不再被整份覆盖（台账同名条目）。
    session_base: list[Message] | None = None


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


def mask_session_id_on_resume(session_id: str | None, resume: _ResumeState | None) -> str | None:
    """续跑时**屏蔽** ``session_id``：裁定「续跑不拥有会话文件」（E81-S08 / A80 / R3 形态②）。

    为什么在**入口**屏蔽，而不是只靠 ``resume()`` 自己不传：``resume()`` / ``resume_stream()``
    今天确实不传 ``session_id``，所以默认路径本就不写会话（实测 ``SessionStore.save`` 零调用）；
    但 ``_ResumeState`` 是 ``run()`` 的公开形参，任何调用方都能把两者**同时**给它，此时
    ``persist_and_cache`` 的收尾就是 ``save(base=None)`` **整份覆写** —— 磁盘上同一 session 的
    既有轮次一条不剩（``_ResumeState.state.session_base`` 在续跑路径恒 ``None``，因为
    ``init_or_resume`` 的恢复分支不读会话，合并基线无从建立）。屏蔽点放在唯一单写入口之前，
    覆盖风险就从「靠调用方自觉」变成「结构上不可达」：``persist_and_cache`` 在续跑路径永远
    拿不到 ``session_id``。

    为什么不做「让续跑写会话」：那需要一套「按 run 段追加」的落盘机件，改动落在**全 run 共享**
    的持久化主路径上，风险与收益不匹配；续跑的内容本就有确定落点 —— run 快照（``/api/runs/<id>``）
    + 事件流，见 ``resume_runtime`` 的模块 docstring。

    默认路径零行为变化：``resume is None`` 时原样返回（手工 run 与非续跑调用逐字不受影响），
    ``session_id is None`` 时也不会走到日志（既不判别也不出声，``off`` 档与既有稳态无新日志）。
    """
    if resume is None or session_id is None:
        return session_id
    logger.warning(
        "Ignoring session_id=%r on resume of run %s: 续跑不拥有会话文件（内容见 run 快照与事件流）",
        session_id,
        resume.run_context.run_id,
    )
    return None


def run_elapsed_ms(loop: AgentLoop) -> int:
    """本次 run 从起点到现在的整数毫秒（**唯一**计算式）。

    起点由 :func:`init_or_resume` 写在 ``loop._run_started_perf``——放在 loop 上而非
    ``_RunInit`` 里，是为了让 ``AgentLoop._on_run_failed`` 这类**拿不到 init 的
    façade 路径**也能算出真实耗时（此前那条路径恒报 ``duration_ms=0``）。
    未开始过 run（起点为 0）时返回 0。
    """
    started = loop._run_started_perf
    if not started:
        return 0
    return max(int((time.perf_counter() - started) * 1000), 0)


_DELEGATION_DETAIL_KEYS = ("kind", "role", "workflow_step", "workflow_story", "goal_id", "goal_kind")


def _clear_auto_resume_mark(run_context: RunContext) -> None:
    """终态落盘前摘掉「本次是自动续跑」标记，**保留** ``resumed_from_iteration``。

    为什么必须摘：标记会被 ``checkpoint`` 一路写回盘上快照，而 ``build_resume_state`` 每次
    都原样把快照 ``context`` 交给续跑 —— 不摘的话，自动续跑失败之后**人工**再 ``resume()``
    同一个 run 会被误标成 ``trigger="auto"`` 并吃到 ``auto-resume attempted:`` 前缀（最可能的
    运维动作正好落在窗口里）。``resumed_from_iteration`` 相反：它是「曾经从第 N 轮自动重放过」
    的历史事实，R4 的证据，留着。
    """
    metadata = run_context.metadata
    if metadata is not None:
        metadata.pop(AUTO_RESUME_METADATA_KEY, None)
    # 对外口径（``/api/runs`` / GUI 读快照的人最易误读）：快照上出现 ``resumed_from_iteration``
    # 只表示「这条 run 曾从第 N 轮自动重放过」，**不**代表当前这次是自动续跑 —— 判后者只看
    # ``metadata[AUTO_RESUME_METADATA_KEY]``（终态已摘）或 ``run_started.details.trigger``。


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
        resume_details: dict[str, Any] = {"resume": True, "stream": stream}
        # 自动续跑（E80）：details 加 ``trigger="auto"`` 而**不改事件类型**（AD-80-7）。
        # 手工 ``resume()`` 的快照没有该 metadata 标记 ⇒ 不带此键，两者在事件流与日志里可区分。
        if is_auto_resume(_resume.run_context):
            resume_details["trigger"] = AUTO_RESUME_TRIGGER
        resume_details.update(_delegation_details(_resume.run_context))
        loop._emit("run_started", run_context=_resume.run_context, details=resume_details)
        # SessionStart 与 init_new_run 同口径（emit 之后触发）：resume 是「同 run_id 上的新一次
        # 尝试」，SessionEnd 在收尾恒发——半生命周期会让成对 hook（计时/审计）在恢复路径失真。
        if loop.engine.hooks is not None:
            await loop.engine.hooks.run_session(SESSION_START, _resume.run_context)
        return _RunInit(
            state=_resume.state,
            run_context=_resume.run_context,
            system_content=_resume.system,
            accumulated=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            prompt=_resume.prompt,
        )
    fresh = await init_new_run(loop, prompt, system, session_id, stream=stream)
    return _RunInit(
        state=fresh[0],
        run_context=fresh[1],
        system_content=fresh[2],
        accumulated=fresh[3],
        prompt=prompt,
    )


async def init_new_run(
    loop: AgentLoop,
    prompt: str,
    system: str | None,
    session_id: str | None,
    *,
    stream: bool,
) -> tuple[AgentState, RunContext, str | None, TokenUsage]:
    """全新运行的初始化（``run``/``run_stream`` 的「分支①-B」共用）。

    建空白状态与运行上下文 → 恢复会话历史（剔除旧 SYSTEM）→ 拼系统提示词 →
    落 SYSTEM+USER 首条消息 → 写初始运行快照 → 发 run_started 事件。
    返回 ``(state, run_context, system_content, accumulated)``。

    ``stream`` 仅决定 run_started 事件 details 的载荷（流式带 ``stream`` 标记，
    非流式带 ``session_id``），与两个入口重构前的行为逐字段一致。
    """
    await loop.engine.prune_ledger_once()  # 全新 run 启动清理一次；resume 不触发（那次 run 启动已清过）
    # 同上去重：崩溃进程遗留的陈旧 running 快照收尾为 FAILED。清单是自动续跑的**唯一**来源
    # （AD-80-1：收尾当场已写 FAILED 并删心跳，事后重判必假）⇒ 交给后台投递、绝不 await，
    # 也不得阻塞或吞掉下面的 run_started。
    # 收尾必须排在 prune_runs_once 之前（A84）：prune 只按文件 mtime 判过期，一条既陈旧
    # （idle > run_stale_idle_hours）又超保留期（mtime 早于 run_retention_days）的 running 快照
    # 若先被 prune，就既拿不到 FAILED 也进不了续跑清单；反过来的话收尾写 FAILED 会刷新 mtime，
    # 本次 prune 自然跳过它，下次 prune 才回收。
    closed = await loop.engine.close_stale_runs_once()
    if closed:
        _schedule_auto_resume(closed, mode=effective_mode(loop._runtime), loop=loop)
    await loop.engine.prune_runs_once()  # 与 ledger 清理同去重门：run 快照/锁/产物目录按 run_retention_days 回收
    state = AgentState(max_iterations=loop.max_iterations)
    accumulated = TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    run_context = loop._ensure_run_context(session_id=session_id)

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
    if system_content:
        state.messages.append(Message(role=Role.SYSTEM, content=system_content))

    # 若指定会话，恢复历史消息（剔除旧 SYSTEM，避免与新系统提示词重复），
    # 置于 SYSTEM 之后、新 USER 提示词之前。
    if loop.session and session_id:
        prior = await asyncio.to_thread(loop.session.load, session_id)
        # 内容基线：**无论 prior 是否为空都要记**——空也表达「我读到的是空」，否则并发写者
        # 在这之后追加的内容会被本次收尾的整份覆盖（这正是台账那条静默丢数据的形状）。
        state.session_base = list(prior)
        if prior:
            state.messages.extend(m for m in prior if m.role != Role.SYSTEM)
            logger.debug("Restored %d messages from session '%s'", len(prior), session_id)

    state.messages.append(Message(role=Role.USER, content=prompt))

    await start_run_record(loop, run_context, prompt=prompt, system=system_content)
    details: dict[str, Any] = {"stream": True} if stream else {"session_id": session_id or ""}
    details.update(_delegation_details(run_context))
    # 展示态已由 init_or_resume 统一重置（新 run 与恢复路径共用）。
    loop._emit("run_started", run_context=run_context, details=details)
    if loop.engine.hooks is not None:
        await loop.engine.hooks.run_session(SESSION_START, run_context)
    return state, run_context, system_content, accumulated


# ── 非流式主循环体 ──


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
    try:
        with loop._runtime_scope(run_context):
            # ── 外层循环：follow-up 接续 ──
            while True:
                # ── 内层循环：steering + 工具执行 ──
                while True:
                    # 暂停检查点（协作式）：pause() 后挂在此处，unpause() 继续。
                    await loop._wait_if_paused(run_context)

                    # steering 注入的消息作为用户指令进入下一轮上下文
                    await loop._inject_steering(state)

                    loop._begin_iteration(state, run_context)
                    response = await loop._call_provider(state, run_context=run_context)
                    if response.usage:
                        accumulated = loop._add_usage(accumulated, response.usage)

                    from heagent.agent.context_runtime import maybe_compress, maybe_window_reset

                    await maybe_compress(loop, state, run_context, response.usage)
                    loop._append_assistant_message(state, response)
                    await checkpoint(loop, run_context, prompt=init.prompt, system=system_content, state=state)

                    if not response.tool_calls:
                        break  # 退出内层，进入 follow-up 检查

                    tool_results = await loop._execute_tools(response.tool_calls, state, run_context=run_context)
                    for tool_result in tool_results:
                        loop._append_tool_result(state, tool_result)
                    await checkpoint(loop, run_context, prompt=init.prompt, system=system_content, state=state)
                    await maybe_window_reset(
                        loop, state, run_context, init.prompt, system_content, usage=response.usage
                    )

                # ── follow-up 检查 ──
                if not await loop._inject_follow_up(state):
                    break  # 无 follow-up，外层退出
                # 有 follow-up → 继续外层循环，启动新一轮 LLM 调用

            final_answer = response.content if response is not None else ""
            await finish_run(loop, run_context, init, state, accumulated, final_answer=final_answer)
            return final_answer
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
        await persist_and_cache(loop, session_id, state, accumulated, run_context)


# ── 终结（run / run_stream 共享） ──


async def finish_run(
    loop: AgentLoop,
    run_context: RunContext,
    init: _RunInit,
    state: AgentState,
    accumulated: TokenUsage,
    *,
    final_answer: str,
) -> None:
    """正常完成的统一收尾（``run``/``run_stream`` 共用）。

    置 COMPLETED → 落最终检查点 → 发 ``run_completed`` 事件 → 更新 ``last_*`` 缓存。
    两条循环此前各持一份逐字副本（连 ``answer_length`` 都有两种等价写法，此处统一）；
    调用方随后的动作仍各自保留：``run`` 返回答案、``run_stream`` yield ``done`` 事件。
    """
    run_context.mark_terminal(RunStatus.COMPLETED, iteration=state.iteration)
    _clear_auto_resume_mark(run_context)  # 见函数 docstring：标记只在本次尝试在途期间存在
    await checkpoint(
        loop,
        run_context,
        prompt=init.prompt,
        system=init.system_content,
        state=state,
        final_answer=final_answer,
    )
    loop._emit(
        "run_completed",
        run_context=run_context,
        details={
            "answer_length": len(final_answer),
            "duration_ms": run_elapsed_ms(loop),
        },
    )
    loop.last_usage = accumulated
    loop.cumulative_tokens += accumulated.total_tokens
    loop.last_iteration = state.iteration


async def persist_and_cache(
    loop: AgentLoop,
    session_id: str | None,
    state: AgentState,
    accumulated: TokenUsage,
    run_context: RunContext,
) -> None:
    """持久化会话 + 缓存事后产物（finally 块共用）。

    无论成功/失败均调用：落盘会话消息、缓存 ``last_*`` 属性。
    """
    # 复位暂停态：无论完成/失败/取消（finally 块），均解除协作式暂停，
    # 防止「暂停后被打断」的暂停态泄漏到下一次 run。
    loop._pause_event.set()
    if loop.session and session_id:
        try:
            # ``base`` = 本 run 起步时的磁盘内容：别的写者若在我们之后追加了消息，存盘时会
            # 保守合并（两段都保留）而不是整份覆盖（台账同名条目）。
            await asyncio.to_thread(loop.session.save, session_id, state.messages, base=state.session_base)
            logger.debug("Saved %d messages to session '%s'", len(state.messages), session_id)
        except RuntimeError as exc:
            # 中断时事件循环可能已关闭：to_thread() 两种 RuntimeError 文案都会出现
            # （"no running event loop" / "Event loop is closed"）。会话未保存但不阻断
            # 清理流程——必须留 WARNING，静默丢会话无法追查。
            msg = str(exc)
            if "no running event loop" not in msg and "Event loop is closed" not in msg:
                raise
            logger.warning("Session '%s' not saved (event loop shutting down): %s", session_id, exc)
    loop.last_usage = accumulated
    loop.last_iteration = state.iteration
    loop.last_run_context = run_context
    # 当前上下文占用：以「下一轮将发送的消息」估算 token 数（区别于 last_usage 的累计值）。
    from heagent.context.tokens import count_tokens

    # 校准读侧：按本 run 实际模型（写键 = note_actual_usage 的 response.model）查系数
    loop.last_context_tokens = count_tokens(state.messages, model=loop.last_model)
    # DEBUG_MODE：run 收尾探一次 provider 栈的元数据缓存命中率（一次 run 一条，非每轮迭代）。
    from heagent.config import get_settings
    from heagent.providers.cache_report import log_metadata_cache_stats

    log_metadata_cache_stats(loop.provider, debug_mode=get_settings().debug_mode)
    if loop.engine.hooks is not None:
        await loop.engine.hooks.run_session(SESSION_END, run_context)
    await loop.engine.close_run(run_context)


async def on_run_failed(
    loop: AgentLoop,
    run_context: RunContext,
    prompt: str,
    system_content: str | None,
    state: AgentState,
    exc: Exception,
    *,
    duration_ms: int | None = None,
) -> None:
    """异常收尾：置 FAILED、记错误快照、发布 run_failed 事件（不含 re-raise）。

    ``run``/``run_stream`` 的 except 块共用；``raise`` 留在各自 except 末尾
    （显性失败，异常原样向上抛）。``duration_ms`` 缺省 ``None`` = 由
    :func:`run_elapsed_ms` 现算（facade 路径因此不再恒报 0）；``error_kind`` 由
    ``exc`` 推导。
    """
    if duration_ms is None:
        duration_ms = run_elapsed_ms(loop)
    error = str(exc)
    # 自动续跑自身失败要能被一眼认出（R6）：前缀只在这一处加，手工 run / 手工 resume 的
    # error 逐字不变（默认关档 INV-1）。判定依据是快照 metadata 上的自动续跑标记（随
    # ``_ResumeState`` 从盘上进来），不看此刻的配置档位 —— 续跑与配置可能在时间上错开。
    if is_auto_resume(run_context):
        error = f"{AUTO_RESUME_ERROR_PREFIX} {error}"
    run_context.mark_terminal(RunStatus.FAILED, iteration=state.iteration)
    _clear_auto_resume_mark(run_context)  # 判完前缀即摘：失败后的人工 resume 不得再被标成自动
    await checkpoint(
        loop,
        run_context,
        prompt=prompt,
        system=system_content,
        state=state,
        error=error,
    )
    loop._emit(
        "run_failed",
        run_context=run_context,
        details={"error": error, "error_kind": error_kind_for(exc), "duration_ms": duration_ms},
    )


# ── run_store 持久化（best-effort：失败仅记日志，不阻断主循环） ──


async def start_run_record(loop: AgentLoop, run_context: RunContext, *, prompt: str, system: str | None) -> None:
    """写入初始运行快照（best-effort：失败仅记日志，不阻断主循环）。"""
    try:
        await loop.engine.run_store.start(run_context, prompt=prompt, system=system)
    except Exception:
        safe_log(
            logger,
            logging.ERROR,
            "Failed to start run record for '%s'",
            run_context.run_id,
            exc_info=True,
        )


async def checkpoint(
    loop: AgentLoop,
    run_context: RunContext,
    *,
    prompt: str,
    system: str | None,
    state: AgentState,
    final_answer: str | None = None,
    error: str | None = None,
) -> None:
    """持久化运行进度（best-effort：失败仅记日志，不阻断主循环）。

    在关键节点（每轮助手回复后、工具执行后、最终完成/失败时）落盘当前消息与
    结果，供 ``resume()`` 续跑或事后审计使用。
    """
    try:
        await loop.engine.run_store.checkpoint(
            run_context,
            prompt=prompt,
            system=system,
            messages=state.messages,
            results=state.results,
            final_answer=final_answer,
            error=error,
        )
    except (GeneratorExit, asyncio.CancelledError):
        # 取消/中断时静默传播，不记录
        raise
    except Exception:
        safe_log(logger, logging.ERROR, "Failed to checkpoint run '%s'", run_context.run_id, exc_info=True)
