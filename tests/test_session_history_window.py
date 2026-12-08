"""会话历史的注入窗口（T-20261208-1 待定①）：``SESSION_HISTORY_MAX_TOKENS`` 的判据。

四件事分开钉：

1. **纯函数口径**：预算内原样返回、超预算从最新往回保留、``0`` = 不限；
2. **工具事务边界**：窗口首条不得是孤立 ``TOOL``（它的 assistant ``tool_calls`` 已被裁在窗口外，
   这种列表会被 Chat Completions 拒收）——注入反证 = 删掉 ``fit_history_window`` 里剥前导 ``TOOL``
   的那个 while，本文件第 4 例转红；
3. **只裁注入、不裁存储**：run 结束后的会话文件仍含被裁掉的旧轮次（``AgentState.history_prefix``
   在收尾拼回）——注入反证 = 把 ``_session_messages_for_save`` 改回直接返回 ``state.messages``，
   本文件第 5 例的「存储仍完整」断言转红；
4. **关得掉**：``SESSION_HISTORY_MAX_TOKENS=0`` 与旧行为逐字一致（全量注入）；
5. **可观测**：裁过就发一条 ``history_window_trimmed``（`before/after/budget`），没裁一条都不发
   ——判定顺序是 ``run_started`` 在前（JSONL / rollout 的「首条是 run_started」口径不变）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from heagent.agent.loop import AgentLoop
from heagent.config import Settings, resolve_runtime_config
from heagent.context.history_window import fit_history_window
from heagent.context.session import SessionStore
from heagent.context.tokens import count_tokens
from heagent.providers.base import ProviderMetadata
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage, ToolCall


def _answer(text: str) -> ProviderResponse:
    return ProviderResponse(
        content=text,
        usage=TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        model="stub",
        finish_reason="stop",
    )


class _RecordingProvider:
    """记录每次 provider 调用看到的完整消息（量「模型看到了什么」）。"""

    def __init__(self, responses: list[ProviderResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[list[Message]] = []

    async def send(self, messages: list[Message], *, tools: list[Any] | None = None) -> ProviderResponse:
        self.calls.append([message.model_copy(deep=True) for message in messages])
        if self._responses:
            return self._responses.pop(0)
        return _answer("no more responses")

    async def stream(self, messages: list[Message], *, tools: list[Any] | None = None) -> Any:
        yield await self.send(messages, tools=tools)

    def get_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(name="stub", model="stub")


def _loop(provider: Any, store: SessionStore, *, max_tokens: int) -> AgentLoop:
    runtime = resolve_runtime_config(
        Settings(_env_file=None, session_history_max_tokens=max_tokens, context_strategy="compressor")
    )
    return AgentLoop(provider, session=store, max_iterations=4, runtime_config=runtime)


def _rounds(count: int, *, chars: int = 400) -> list[Message]:
    """``count`` 轮「user 问 / assistant 答」，每条正文等长（便于按 token 预算估切点）。"""
    messages: list[Message] = []
    for index in range(1, count + 1):
        messages.append(Message(role=Role.USER, content=f"round-{index}-user-" + "x" * chars))
        messages.append(Message(role=Role.ASSISTANT, content=f"round-{index}-answer-" + "y" * chars))
    return messages


# ── ① 纯函数口径 ──


def test_zero_budget_is_the_off_switch() -> None:
    """``max_tokens <= 0`` = 不限：逐字返回原列表（同一个对象，零拷贝）。"""
    messages = _rounds(3)
    assert fit_history_window(messages, max_tokens=0) is messages
    assert fit_history_window(messages, max_tokens=-1) is messages


def test_history_within_budget_is_returned_verbatim() -> None:
    messages = _rounds(2)
    assert fit_history_window(messages, max_tokens=count_tokens(messages)) == messages


def test_over_budget_keeps_the_newest_messages_in_order() -> None:
    messages = _rounds(6)  # 12 条，每条几百 token
    budget = count_tokens(messages[-2:])
    window = fit_history_window(messages, max_tokens=budget)
    assert 0 < len(window) < len(messages), "预算只够最后两条时不裁就是说谎"
    assert window == messages[-len(window) :], "窗口必须是**后缀**（顺序与内容都不得重排/改写）"
    assert window[-1] == messages[-1]


def test_window_never_starts_with_an_orphan_tool_result() -> None:
    """切点落在 TOOL 上时把它剥掉：孤立工具结果会被 provider 拒收。"""
    messages = [
        Message(role=Role.USER, content="run it"),
        Message(
            role=Role.ASSISTANT,
            content="z" * 4000,  # 够大：只要它进不了预算，切点就一定落在它之后
            tool_calls=[ToolCall(id="call-1", name="shell", arguments={"command": "ls"})],
        ),
        Message(role=Role.TOOL, content="result", tool_call_id="call-1"),
        Message(role=Role.ASSISTANT, content="a2"),
        Message(role=Role.USER, content="u2"),
    ]
    window = fit_history_window(messages, max_tokens=200)
    assert [m.content for m in window] == ["a2", "u2"], "孤立 TOOL（以及更早的消息）必须一起被挡在窗口外"
    assert window[0].role is not Role.TOOL


# ── ② run 级：注入窗口 vs 存储完整 ──


@pytest.mark.asyncio
async def test_loop_injects_the_window_but_keeps_the_whole_session_on_disk(tmp_path: Path) -> None:
    """阈值很小 ⇒ prompt 里只剩最近几轮；**会话文件仍含全部旧轮次**（只裁注入，不裁存储）。"""
    store = SessionStore(base_dir=str(tmp_path / "sessions"))
    store.save("sess1", _rounds(6))
    provider = _RecordingProvider([_answer("final")])
    loop = _loop(provider, store, max_tokens=250)

    await loop.run("next question", session_id="sess1")

    sent = provider.calls[0]
    joined = "\n".join(message.content or "" for message in sent)
    assert "round-6-answer" in joined, "最近一轮必须还在注入里（这正是「上一个回答是什么」的答案）"
    assert "round-1-user" not in joined, "预算 250 token 装不下 12 条历史 ⇒ 最旧的轮次不该被注入"

    stored = store.load("sess1")
    stored_text = "\n".join(message.content or "" for message in stored)
    assert "round-1-user" in stored_text, "被裁的历史只该退出 prompt，不能从会话文件里消失"
    oldest = _rounds(6)[:2]
    start = next(index for index, message in enumerate(stored) if message.content == oldest[0].content)
    assert [m.content for m in stored[start : start + 2]] == [m.content for m in oldest], "旧轮次顺序与内容原样保留"
    assert stored[-1].content == "final" and stored[-2].content == "next question"


@pytest.mark.asyncio
async def test_zero_budget_injects_the_whole_session(tmp_path: Path) -> None:
    """关掉上限（``0``）即旧行为：全量历史进 prompt。"""
    store = SessionStore(base_dir=str(tmp_path / "sessions"))
    store.save("sess1", _rounds(6))
    provider = _RecordingProvider([_answer("final")])
    loop = _loop(provider, store, max_tokens=0)

    await loop.run("next question", session_id="sess1")

    joined = "\n".join(message.content or "" for message in provider.calls[0])
    assert "round-1-user" in joined and "round-6-answer" in joined


# ── ③ 事件面：裁了才发，发了就在 run_started 之后 ──


def _window_events(loop: AgentLoop) -> list[Any]:
    return [e for e in loop.engine.events.recent_events if e.event_type == "history_window_trimmed"]


@pytest.mark.asyncio
async def test_trimming_emits_one_history_window_trimmed_event(tmp_path: Path) -> None:
    """裁过 ⇒ 恰一条事件，details 是 ``before/after/budget``，且排在 ``run_started`` 之后。"""
    store = SessionStore(base_dir=str(tmp_path / "sessions"))
    store.save("sess1", _rounds(6))
    loop = _loop(_RecordingProvider([_answer("final")]), store, max_tokens=250)

    await loop.run("next question", session_id="sess1")

    events = _window_events(loop)
    assert len(events) == 1, "一次 run 只该公告一次裁剪"
    kinds = [e.event_type for e in loop.engine.events.recent_events if e.run_id == events[0].run_id]
    assert kinds[0] == "run_started", "首条仍是 run_started（JSONL / rollout 的首尾口径）"
    assert kinds.index("history_window_trimmed") > kinds.index("run_started")
    details = events[0].details
    assert details["before"] == 12, "before 是**磁盘上**恢复到的历史条数（6 轮 × 2）"
    assert 0 < details["after"] < details["before"], "after 是这次真正注入的条数"
    assert details["budget"] == 250


@pytest.mark.asyncio
async def test_no_window_event_when_nothing_is_trimmed(tmp_path: Path) -> None:
    """没裁（预算内）⇒ 一条都不发：不给每条普通 run 添噪声。"""
    store = SessionStore(base_dir=str(tmp_path / "sessions"))
    store.save("sess1", _rounds(1))
    loop = _loop(_RecordingProvider([_answer("final")]), store, max_tokens=32000)

    await loop.run("next question", session_id="sess1")

    assert _window_events(loop) == []
