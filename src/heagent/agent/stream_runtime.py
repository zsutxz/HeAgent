"""Stream 策略——流式主循环体（Phase 2 自 loop.py 拆出）。

``AgentLoop.run_stream``（façade）委托至 :func:`stream_run`：每轮 LLM 调用走
``provider.stream`` 逐 chunk 消费，文本片段实时下推为 ``StreamEvent``；工具调用
与最终完成同样以事件产出，支持 steering/follow-up 双层循环。

末尾的 ``noqa: C901`` 是**实测必要**：抽出 ``_inject_*`` / ``_append_*`` / ``finish_run``
后仍为 17 > 15，剩余复杂度全部来自流式分块消费与三处事件 ``yield``——再拆就得让
消费块回传终值（holder 参数或内部事件），那是绕路而非简化。
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from heagent.agent.cancel_runtime import record_user_cancel
from heagent.agent.idle_watchdog import IdleWatchdog
from heagent.agent.run_lifecycle import (
    _deliver_pending_auto_resume,
    _hold_workspace_lock,
    _ResumeState,
    checkpoint,
    enforce_output_contract,
    finish_run,
    init_or_resume,
    marker_short_circuits,
    on_run_failed,
    persist_and_cache,
    record_skipped_tool_calls,
)
from heagent.providers.retry import stream_with_connect_retry
from heagent.pub.exceptions import ProviderError
from heagent.pub.types import ProviderResponse, StreamEvent, TokenUsage
from heagent.tools.call_summary import summarize_tool_call

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator

    from heagent.agent.loop import AgentLoop
    from heagent.pub.types import Message, ToolCall, ToolSchema

logger = logging.getLogger(__name__)


def _metadata_model(provider: object) -> str:
    """流式 chunk 全程未带模型名时的兜底：取 provider 元数据里的模型名。

    只在中转端点连 usage 哨兵块都不回 ``model`` 时才走到这里（provider 自身的
    ``stream`` 已经先做过一次 ``self._model`` 回落）。路由池的元数据是
    ``fast:…, mid:…`` 这种多模型列举，单次调用无法归因到其中之一，宁可留空
    （统计侧落 *unknown* 桶）也不编造档位归属。
    """
    try:
        model = provider.get_metadata().model  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001 — 归因失败不得中断主循环，原因进日志
        logger.debug("provider metadata unavailable for model attribution: %s", exc)
        return ""
    return "" if "," in model else model


async def stream_run(  # noqa: C901
    loop: AgentLoop,
    prompt: str,
    *,
    system: str | None = None,
    session_id: str | None = None,
    _resume: _ResumeState | None = None,
) -> AsyncGenerator[StreamEvent, None]:
    """``AgentLoop.run_stream`` 的循环体（行为与拆分前逐行等价）。"""
    init = await init_or_resume(loop, prompt, system, session_id, _resume, stream=True)
    state = init.state
    run_context = init.run_context
    system_content = init.system_content
    accumulated = init.accumulated

    response: ProviderResponse | None = None
    # workspace 闸门与 finally 三步顺序与 `run_lifecycle.execute_run` **逐字同口径**（E81-S07 形态 B）：
    # 取锁在 try 之内（取消落在抢锁那一刻时 `finally` 三步仍要执行），释放先于投递。
    lock = None
    # P4 无进展看门狗（与非流式入口同一条）：阈值 ``<= 0`` 时构造后 ``start()`` 直接返回 ⇒ 零任务。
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

                    tools = loop._get_tools()
                    full_content = ""
                    tool_calls: list[ToolCall] = []
                    chunk_usage = TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
                    usage_is_estimated = False
                    model = ""
                    finish_reason = ""
                    reasoning_content = ""
                    from heagent.context.tokens import count_tokens

                    stream_estimated = count_tokens(state.messages)
                    stream_started = time.perf_counter()
                    loop._emit(
                        "provider_call_started",
                        run_context=run_context,
                        details={"message_count": len(state.messages), "estimated_tokens": stream_estimated},
                    )

                    def _open_stream(
                        messages: list[Message] = state.messages,
                        tool_schemas: list[ToolSchema] | None = tools or None,
                    ) -> AsyncIterator[ProviderResponse]:
                        return loop.provider.stream(messages, tools=tool_schemas)

                    async for chunk in stream_with_connect_retry(
                        _open_stream,
                        delay=loop._runtime.provider_connect_retry_delay_seconds,
                    ):
                        watchdog.touch()  # P4 进展点：流式 chunk（provider 挂死时这里最先停止刷新）
                        if chunk.content:
                            full_content += chunk.content
                            yield StreamEvent(type="text", text=chunk.content)
                        if chunk.tool_calls:
                            tool_calls.extend(chunk.tool_calls)
                        if chunk.usage and chunk.usage.total_tokens > 0:
                            # 跨 chunk 的 usage 用累加而非覆盖
                            # （非 OpenAI 提供者可能分多个 chunk 分发 usage）
                            chunk_usage = loop._add_usage(chunk_usage, chunk.usage)
                        if chunk.model:
                            model = chunk.model
                        if chunk.finish_reason:
                            finish_reason = chunk.finish_reason
                        if chunk.reasoning_content:
                            reasoning_content += chunk.reasoning_content

                    if not model:
                        model = _metadata_model(loop.provider)

                    # 部分 Provider（DeepSeek 等）流式 API 不支持 usage-bearing chunk，
                    # chunk_usage 始终为零 → 用量显示、压缩、窗口重置全部失效。
                    # 此时用本地 token 估算兜底（与 _call_provider / _maybe_window_reset 一致）。
                    if chunk_usage.total_tokens == 0:
                        from heagent.context.tokens import count_tokens, estimate_completion_tokens

                        # 用实际模型名查校准系数（读侧闭环）；usage_is_estimated 已挡住样本污染
                        estimated_prompt = count_tokens(state.messages, model=model)
                        estimated_completion = estimate_completion_tokens(full_content, tool_calls)
                        chunk_usage = TokenUsage(
                            prompt_tokens=estimated_prompt,
                            completion_tokens=estimated_completion,
                            total_tokens=estimated_prompt + estimated_completion,
                        )
                        # 本地估算兜底出的 usage 不得进校准器：estimated 与 stream_estimated 同源恒等，
                        # 会注入 ratio=1.0 假样本，把 EMA 系数系统性拉平（坏样本比没有样本更糟）。
                        usage_is_estimated = True

                    response = ProviderResponse(
                        content=full_content,
                        tool_calls=tool_calls,
                        usage=chunk_usage,
                        model=model,
                        finish_reason=finish_reason or "stop",
                        reasoning_content=reasoning_content or None,
                    )

                    if response.usage and response.usage.total_tokens > 0 and not usage_is_estimated:
                        from heagent.context.tokens import note_actual_usage

                        note_actual_usage(
                            response.model,
                            estimated=stream_estimated,
                            actual=response.usage.prompt_tokens,
                        )
                    from heagent.agent.context_runtime import maybe_compress, maybe_window_reset

                    # 回退前保留原始历史，避免空消息进入压缩、会话或下一次请求。
                    if not tool_calls and (finish_reason == "tool_calls" or not full_content.strip()):
                        if finish_reason not in ("", "stop", "tool_calls"):
                            raise ProviderError(f"模型未返回正文或工具调用（结束原因 {finish_reason}）")
                        logger.warning(
                            "Incomplete stream run=%s model=%s finish_reason=%s estimated_usage=%s; retrying via send",
                            run_context.run_id,
                            model,
                            finish_reason,
                            usage_is_estimated,
                        )
                        watchdog.touch()
                        # 被丢弃的流式尝试不发 provider_call_completed：重试那次由
                        # loop._call_provider 统一发，事件流不对同一轮记两笔 token。
                        response = await loop._call_provider(state, run_context=run_context)
                        if not response.tool_calls and not response.content.strip():
                            raise ProviderError("模型重试后仍未返回正文或工具调用，请稍后重试。")
                        if response.content and not full_content.strip():
                            yield StreamEvent(type="text", text=response.content)
                    else:
                        loop._emit(
                            "provider_call_completed",
                            run_context=run_context,
                            details={
                                "model": response.model,
                                "finish_reason": response.finish_reason,
                                "usage_is_estimated": usage_is_estimated,
                                "actual_tokens": response.usage.total_tokens,
                                "prompt_tokens": response.usage.prompt_tokens,
                                "completion_tokens": response.usage.completion_tokens,
                                "duration_ms": max(int((time.perf_counter() - stream_started) * 1000), 0),
                            },
                        )

                    await maybe_compress(loop, state, run_context, response.usage)
                    loop._append_assistant_message(state, response)
                    accumulated = loop._add_usage(accumulated, response.usage)

                    await checkpoint(loop, run_context, prompt=init.prompt, system=system_content, state=state)

                    if marker_short_circuits(run_context, response):
                        shortcut = True  # P3：命中完成标记 ⇒ 短路后续迭代（工具与 follow-up 都不再跑）
                        record_skipped_tool_calls(loop, state, response)
                        break
                    if not response.tool_calls:
                        break  # 退出内层，进入 follow-up 检查

                    # 先逐个公告「调用什么、作用在哪个对象上」，再执行：
                    # 工具可能耗时数十秒（shell / 联网 / 子 Agent），展示层需要在
                    # 它真正跑起来之前就看到目标；结果事件在执行后补发。
                    for tool_call in response.tool_calls:
                        yield StreamEvent(
                            type="tool_call",
                            tool_name=tool_call.name,
                            tool_target=summarize_tool_call(tool_call.name, tool_call.arguments),
                        )
                    watchdog.touch()  # P4 进展点：工具调用开始
                    # 在途区间不计静默（理由见 ``agent/idle_watchdog.py``：长工具合法、挂死工具归
                    # ledger 120s 租约与 6h 陈旧兜底）。
                    with watchdog.hold():
                        tool_results = await loop._execute_tools(response.tool_calls, state, run_context=run_context)
                    watchdog.touch()  # P4 进展点：工具结果
                    for tool_call, tool_result in zip(response.tool_calls, tool_results, strict=True):
                        # 批次内并发执行，结果按调用顺序返回——带上工具名与成败标志，
                        # 展示层才能把「失败」归因到具体调用（成功不必逐条提示）。
                        yield StreamEvent(
                            type="tool_result",
                            tool_name=tool_call.name,
                            tool_result_content=tool_result.content,
                            tool_error=tool_result.is_error,
                        )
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
                # 有 follow-up → 继续外层循环

            # 真正完成：外层退出后统一收尾（P2 输出契约与非流式入口同一条收口）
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
            yield StreamEvent(type="done", final_answer=final_answer)
    except asyncio.CancelledError:
        # P4 看门狗取消 ≠ 用户取消：走**既有** ``on_run_failed`` 收尾成 FAILED 并把失败抛出去
        # （与非流式入口逐字同口径）。
        timeout_exc = watchdog.timeout_error()  # 只认**本次** run 的击杀（盘上残留标记不算）
        if timeout_exc is not None:
            await on_run_failed(loop, run_context, init.prompt, system_content, state, timeout_exc)
            raise timeout_exc from None
        # 用户显式取消 ⇒ 落 ``metadata["cancelled"]``（A81）；关停 / drain / 看门狗取消不置位 ⇒ 不写。
        await record_user_cancel(loop, run_context, prompt=init.prompt, system=system_content, state=state)
        raise
    except KeyboardInterrupt:
        # 同步直冒的 ``Ctrl+C``（如二次 Ctrl+C 或非 ``asyncio.Runner`` 宿主）：只可能是用户动作 ⇒ 补置意图后落标记（A81）。
        loop.mark_user_cancelled()
        await record_user_cancel(loop, run_context, prompt=init.prompt, system=system_content, state=state)
        raise
    except GeneratorExit:
        # 消费者提前关闭生成器（``aclosing`` / 提前 ``break``）：不是取消，不写取消标记。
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
        # ① 落盘与事后产物 → ② 释放 workspace 锁 → ③ 投递挂起的续跑清单（顺序不可换；
        # 理由见 `run_lifecycle.execute_run` 的同段注释）。执行权锁在终态落盘之后、workspace
        # 锁之前放开（与 execute_run 逐字同口径）。P4：先停看门狗再落盘。
        await watchdog.stop()
        try:
            await persist_and_cache(loop, session_id, state, accumulated, run_context)
        finally:
            if init.execution_lock is not None:
                await init.execution_lock.aclose()
            if lock is not None:
                await lock.aclose()
            _deliver_pending_auto_resume(loop)
