"""Run 的终结与持久化策略——成功/失败收尾、run 快照检查点与会话落盘。

从 ``run_lifecycle`` 拆出的**更低一层**策略（单文件 ≤1000 行硬线）：它不依赖生命周期编排
（初始化分叉 / 主循环体 / 自动续跑投递），只依赖 loop 引擎、会话存储与 run 上下文。
``run_lifecycle`` 运行期导入本模块并在自己的模块面 re-export，使
``heagent.agent.run_lifecycle.<name>`` 这一调用面与 patch 面保持不变。

依赖方向：本模块**运行期不得导入** ``heagent.agent.loop`` 与 ``heagent.agent.run_lifecycle``
（后者运行期导入本模块，反向即成环）；``AgentLoop`` / ``AgentState`` / ``_RunInit`` /
``RunContext`` / ``Message`` / ``TokenUsage`` 仅作 TYPE_CHECKING 类型引用 —— 与
``agent/cancel_runtime.py`` 回引 ``AgentState`` 同一形态。
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from heagent.agent.auto_resume import AUTO_RESUME_ERROR_PREFIX, AUTO_RESUME_METADATA_KEY, is_auto_resume
from heagent.engine import RunStatus
from heagent.engine.hooks import SESSION_END
from heagent.engine.vcs_state import VcsState, collect_vcs_state, current_head
from heagent.events.protocol import error_kind_for
from heagent.pub.safe_logging import safe_log
from heagent.pub.types import Role

if TYPE_CHECKING:
    from heagent.agent.loop import AgentLoop
    from heagent.agent.run_lifecycle import AgentState, _RunInit
    from heagent.engine import RunContext
    from heagent.pub.types import Message, TokenUsage

#: 记录器名**刻意**沿用 ``heagent.agent.run_lifecycle``：这几条消息的日志面是运维与判据的一部分
#: （``logs/heagent-*.log`` 上的 ``[heagent.agent.run_lifecycle]`` 前缀、caplog 的
#: ``logger="heagent.agent.run_lifecycle"`` 过滤）。搬家不改名，否则同一类失败消息会分成两个
#: logger，既有的 grep 口径与测试过滤面同时失准。
logger = logging.getLogger("heagent.agent.run_lifecycle")


#: run 起点 HEAD 在 ``RunContext.metadata`` 里的键：收尾采集时用它把 ``commits`` 收窄成
#: 「本 run 内的提交」（``<base>..HEAD``）。刻意住 metadata 而不是新增 loop 属性：``RunContext``
#: 本就会随每次 checkpoint 深拷贝落盘，自动续跑从快照恢复 context 时天然继承同一个起点，
#: 不需要第二份状态；而 ``RunSnapshot`` 的三个事实字段只在收尾写一次（见 ``checkpoint`` 的注释）。
_VCS_BASE_HEAD_KEY = "vcs_base_head"


def _run_workspace_root(run_context: RunContext) -> Path | None:
    """本 run 的工作区根（采集基线的锚点）；空串 / 缺省 ⇒ ``None``（不采集）。"""
    root = run_context.workspace_root
    return Path(root) if root else None


async def _capture_vcs_base(run_context: RunContext) -> None:
    """run 起点记下 HEAD，供收尾时把 ``commits`` 收窄到本 run（best-effort）。

    非 git / 采集失败（``collect_vcs_state`` 内部已打 WARNING）⇒ 不写键，收尾的 ``commits`` 自然
    为空、``base_head`` 退化为「收尾时的 HEAD」——事实缺一角也不许把 run 拖成失败。
    """
    root = _run_workspace_root(run_context)
    if root is None:
        return
    # 只要区间左端 ⇒ 走单命令的 ``current_head``：起点是提交延迟敏感路径，不该为记一个 sha
    # 去跑 ``status``（大仓 / 9p 上可达秒级）。
    head = await asyncio.to_thread(current_head, root)
    if head:
        run_context.metadata[_VCS_BASE_HEAD_KEY] = head


async def _record_vcs_facts(
    loop: AgentLoop, run_context: RunContext, *, structured_output: dict[str, Any] | None = None
) -> None:
    """收尾时采集一次 run 事实（三字段）并把 P2 的 ``structured_output`` 一并补写进快照。

    **只补写这几个字段**：先让 ``checkpoint`` 按既有写只读契约落一次快照，再 load → 赋值 → save。
    为什么不把这些字段加进 ``RunStore.checkpoint`` 的签名：那会让每轮中途 checkpoint 都必须交一份
    「事实值」，而中途根本没有可信的采集点（85.1 的既定口径）。代价是收尾多一次读 + 写。

    ``base_head`` 取 run 起点记下的 HEAD（:func:`_capture_vcs_base`）；缺失时
    ``collect_vcs_state`` 退化为「收尾时的 HEAD + 空 commits」，不猜区间。
    采集失败 / 快照已被删 / 落盘异常一律只 WARNING：事实与输出契约都是**附属**信息，不影响 run 的终态。

    ``structured_output`` 与「事实是否采集到」**互不牵连**：非 git 工作区（采集为空）时它仍要落盘，
    否则开了 ``output_tag`` 的 run 在非 git 项目里永远读不到自己的结构化输出。
    """
    root = _run_workspace_root(run_context)
    facts = VcsState()  # 默认 = 未采集（dirty_files/base_head 为 None、commits 为空）
    if root is not None:
        raw_base = run_context.metadata.get(_VCS_BASE_HEAD_KEY)
        base_head = raw_base if isinstance(raw_base, str) and raw_base else None
        try:
            facts = await asyncio.to_thread(collect_vcs_state, root, base_head=base_head)
        except Exception:  # 采集是附属信息：任何异常都不许改写 run 的终态
            safe_log(logger, logging.WARNING, "Failed to collect run facts for '%s'", run_context.run_id, exc_info=True)
            facts = VcsState()
        if facts.dirty_files is None and not facts.commits and facts.base_head is None:
            facts = VcsState()  # 非 git / 采集失败 ⇒ 保持默认值，不写「假的干净」
    if structured_output is None and facts.dirty_files is None and not facts.commits and facts.base_head is None:
        return  # 既没采到事实、也没有输出契约结果 ⇒ 快照保持 checkpoint 写出的原样
    try:
        snapshot = await loop.engine.run_store.load(run_context.run_id)
        if snapshot is None:
            return
        snapshot.commits = list(facts.commits)
        snapshot.dirty_files = facts.dirty_files
        snapshot.base_head = facts.base_head
        if structured_output is not None:
            snapshot.structured_output = structured_output
        await loop.engine.run_store.save(snapshot)
    except Exception:
        safe_log(logger, logging.WARNING, "Failed to persist run facts for '%s'", run_context.run_id, exc_info=True)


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


def _clear_auto_resume_mark(run_context: RunContext) -> None:
    """终态落盘前摘掉「本次是自动续跑」标记，**保留** ``resumed_from_iteration``。

    为什么必须摘：标记会被 ``checkpoint`` 一路写回盘上快照，而 ``build_resume_state`` 每次
    都原样把快照 ``context`` 交给续跑 —— 不摘的话，自动续跑失败之后**人工**再 ``resume()``
    同一个 run 会被误标成 ``trigger="auto"`` 并吃到 ``auto-resume attempted:`` 前缀（最可能的
    运维动作正好落在窗口里）。``resumed_from_iteration`` 相反：它是「曾经从第 N 轮自动重放过」
    的历史事实，保留。
    """
    metadata = run_context.metadata
    if metadata is not None:
        metadata.pop(AUTO_RESUME_METADATA_KEY, None)
    # 对外口径（``/api/runs`` / GUI 读快照的人最易误读）：快照上出现 ``resumed_from_iteration``
    # 只表示「这条 run 曾从第 N 轮自动重放过」，**不**代表当前这次是自动续跑 —— 判后者只看
    # ``metadata[AUTO_RESUME_METADATA_KEY]``（终态已摘）或 ``run_started.details.trigger``。


# ── 终结（run / run_stream 共享） ──


async def finish_run(
    loop: AgentLoop,
    run_context: RunContext,
    init: _RunInit,
    state: AgentState,
    accumulated: TokenUsage,
    *,
    final_answer: str,
    structured_output: dict[str, Any] | None = None,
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
    # 事实采集排在终态与 run_completed 之后：即使采集慢 / 失败，run 的「已完成」也已经对外可见。
    await _record_vcs_facts(loop, run_context, structured_output=structured_output)


def _session_messages_for_save(state: AgentState) -> list[Message]:
    """收尾落盘的会话内容 = 被注入窗口裁掉的历史前缀 + 本次上下文（SYSTEM 仍居首）。

    没有裁剪（``history_prefix`` 空）时**逐字返回** ``state.messages``——绝大多数路径走这条，
    与历史行为一字不差。裁剪过时必须拼回：否则一次「只为省 prompt」的窗口会让会话文件永久变短
    （``save(base=...)`` 只做并发合并，不认为「我们少写了前缀」是别人的数据）。
    """
    if not state.history_prefix:
        return state.messages
    if state.messages and state.messages[0].role is Role.SYSTEM:
        return [state.messages[0], *state.history_prefix, *state.messages[1:]]
    return [*state.history_prefix, *state.messages]


async def persist_and_cache(
    loop: AgentLoop,
    session_id: str | None,
    state: AgentState,
    accumulated: TokenUsage,
    run_context: RunContext,
) -> None:
    """持久化会话 + 缓存事后产物（finally 块共用）。

    无论成功/失败均调用：落盘会话消息、缓存 ``last_*`` 属性。

    落盘内容经 :func:`_session_messages_for_save` 生成——本 run 若按 ``SESSION_HISTORY_MAX_TOKENS``
    裁过注入历史，被裁前缀在这里拼回去，故「只为省 prompt 的窗口」不会让会话文件变短。
    """
    # 复位暂停态：无论完成/失败/取消（finally 块），均解除协作式暂停，
    # 防止「暂停后被打断」的暂停态泄漏到下一次 run。
    loop._pause_event.set()
    if loop.session and session_id:
        try:
            # ``base`` = 本 run 起步时的磁盘内容：别的写者若在我们之后追加了消息，存盘时会
            # 保守合并（两段都保留）而不是整份覆盖。
            await asyncio.to_thread(
                loop.session.save, session_id, _session_messages_for_save(state), base=state.session_base
            )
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
    # 自动续跑自身失败要能被一眼认出：前缀只在这一处加，手工 run / 手工 resume 的
    # error 逐字不变。判定依据是快照 metadata 上的自动续跑标记（随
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
    """写入初始运行快照（best-effort：失败仅记日志，不阻断主循环）。

    顺手记下 run 起点的 HEAD（:func:`_capture_vcs_base`）：收尾采集 ``commits`` 需要区间左端，
    而这个左端只有起点拿得到。必须排在 ``run_store.start`` **之前**——起点快照一并带上该 metadata，
    自动续跑从快照恢复 context 时才接得上同一个区间。
    """
    await _capture_vcs_base(run_context)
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

    在关键节点（每轮助手回复后、工具执行后、最终完成/失败时、续跑进主循环前）落盘当前消息与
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
