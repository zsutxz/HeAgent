"""P3 完成标记短路（E86-S05 / R4）。

四例钉住语义：**命中即停**、**中段提及不触发**、**关闭时不扫描**、**关闭档逐迭代行为与旧基线一致**。

夹具用「假 follow-up」制造多轮：``loop._inject_follow_up`` 被替换成「前 N 次返回 True」的桩——这是唯一
能确定性地把「第一次回答之后还会不会继续下一轮」变成可判事实的缝（真实 follow-up 来自 stdin / 回调，
在测试里无法自然地造第二轮）。
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

from heagent.agent.loop import AgentLoop
from heagent.agent.run_lifecycle import COMPLETION_SIGNAL_METADATA_KEY
from heagent.config import reset_settings
from heagent.engine import EngineContainer
from heagent.engine.store import RunStore
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage, ToolCall
from heagent.pub.types import ToolSchema
from heagent.tools.registry import ToolRegistry


class _ScriptedProvider:
    def __init__(self, replies: list[str], tool_calls: list[list[ToolCall]] | None = None) -> None:
        self._replies = list(replies)
        self._tool_calls = [list(calls) for calls in (tool_calls or [[] for _ in replies])]
        self.calls: list[list[Message]] = []

    async def send(self, messages: Any, *, tools: Any = None) -> ProviderResponse:
        self.calls.append([message.model_copy(deep=True) for message in messages])
        index = len(self.calls) - 1
        text = self._replies[index] if index < len(self._replies) else "no more replies"
        calls = self._tool_calls[index] if index < len(self._tool_calls) else []
        return ProviderResponse(
            content=text,
            tool_calls=calls,
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="tool_calls" if calls else "stop",
        )

    async def stream(self, messages: Any, *, tools: Any = None) -> Any:
        yield await self.send(messages, tools=tools)

    def get_metadata(self) -> Any:
        from heagent.providers.base import ProviderMetadata

        return ProviderMetadata(name="stub", model="stub")


class _FollowUpGate:
    """``_inject_follow_up`` 的替身：前 ``times`` 次返回 True（= 有 follow-up），之后 False；记录调用次数。"""

    def __init__(self, times: int) -> None:
        self._remaining = times
        self.calls = 0

    async def __call__(self, state: Any) -> bool:
        self.calls += 1
        if self._remaining > 0:
            self._remaining -= 1
            return True
        return False


async def _run(
    tmp_path: Any,
    provider: _ScriptedProvider,
    follow_up: _FollowUpGate,
    registry: ToolRegistry | None = None,
) -> Any:
    store = RunStore(base_dir=str(tmp_path / "runs"))
    engine = EngineContainer(run_store=store, workspace_root=str(tmp_path))
    loop = AgentLoop(provider, engine=engine, context_dir=str(tmp_path), max_iterations=5, registry=registry)
    loop._inject_follow_up = follow_up  # type: ignore[method-assign]  # 见模块 docstring：制造确定性的多轮
    await loop.run("做点事")
    snapshot = await store.load(loop.last_run_context.run_id)
    assert snapshot is not None
    return snapshot, loop


async def test_marker_at_the_tail_short_circuits(tmp_path: Any, monkeypatch: Any) -> None:
    """命中：第一轮没标记 ⇒ 注入 follow-up；第二轮结尾带标记 ⇒ 短路，不再问第三轮、不再注入 follow-up。"""
    monkeypatch.setenv("COMPLETION_SIGNAL", "DONE")
    reset_settings()
    try:
        provider = _ScriptedProvider(["先汇报一下进度", "全部完成。\nDONE"])
        follow_up = _FollowUpGate(times=2)  # 若没短路，会再跑第三轮
        snapshot, _ = await _run(tmp_path, provider, follow_up)
    finally:
        reset_settings()

    assert len(provider.calls) == 2, "命中标记后仍继续了迭代"
    assert follow_up.calls == 1, "命中后不该再问 follow-up"
    assert snapshot.context.metadata.get(COMPLETION_SIGNAL_METADATA_KEY) == "DONE"


async def test_marker_in_the_middle_does_not_trigger(tmp_path: Any, monkeypatch: Any) -> None:
    """中段提及不触发：结尾 200 字符里没有标记 ⇒ 照常进入下一轮。"""
    monkeypatch.setenv("COMPLETION_SIGNAL", "DONE")
    reset_settings()
    try:
        buried = "等拿到 DONE 之后再继续。" + "…" * 200 + "这一轮还没结束。"
        provider = _ScriptedProvider([buried, "第二轮结束"])
        follow_up = _FollowUpGate(times=1)
        snapshot, _ = await _run(tmp_path, provider, follow_up)
    finally:
        reset_settings()

    assert len(provider.calls) == 2, "中段提及被误判成完成"
    assert follow_up.calls == 2
    assert COMPLETION_SIGNAL_METADATA_KEY not in snapshot.context.metadata


async def test_disabled_scans_nothing(tmp_path: Any, caplog: Any, monkeypatch: Any) -> None:
    """关闭档（`completion_signal` 空）：零日志行、不写 metadata。"""
    monkeypatch.delenv("COMPLETION_SIGNAL", raising=False)
    reset_settings()
    try:
        with caplog.at_level(logging.INFO, logger="heagent.agent.run_lifecycle"):
            provider = _ScriptedProvider(["全部完成。\nDONE"])
            snapshot, _ = await _run(tmp_path, provider, _FollowUpGate(times=1))
    finally:
        reset_settings()

    assert COMPLETION_SIGNAL_METADATA_KEY not in snapshot.context.metadata
    assert not any("completion_signal" in record.getMessage() for record in caplog.records)


async def test_disabled_keeps_every_iteration(tmp_path: Any, monkeypatch: Any) -> None:
    """关闭档逐迭代行为与旧基线一致：follow-up 说还有两轮 ⇒ 两轮都真的跑。"""
    monkeypatch.delenv("COMPLETION_SIGNAL", raising=False)
    reset_settings()
    try:
        provider = _ScriptedProvider(["第一轮", "第二轮", "第三轮"])
        snapshot, _ = await _run(tmp_path, provider, _FollowUpGate(times=2))
    finally:
        reset_settings()

    assert len(provider.calls) == 3
    assert COMPLETION_SIGNAL_METADATA_KEY not in snapshot.context.metadata


@pytest.mark.parametrize("marker", ["", "   "])
def test_blank_marker_is_treated_as_disabled(marker: str, monkeypatch: Any) -> None:
    """空白 marker（含全空格）与空串同义：关闭档（不因为「配了空格」就开始扫描）。"""
    monkeypatch.setenv("COMPLETION_SIGNAL", marker)
    reset_settings()
    try:
        from heagent.agent.output_contract import detect_marker

        assert detect_marker("全部完成 DONE", marker) is None
    finally:
        reset_settings()


async def test_marker_hit_skips_requested_tool_calls(tmp_path: Any, monkeypatch: Any) -> None:
    """命中标记那轮**同时也请求了工具**：工具不执行，但转录要补「未执行」结果，别留无配对 tool_call。"""
    monkeypatch.setenv("COMPLETION_SIGNAL", "DONE")
    reset_settings()
    executed: list[str] = []

    async def probe() -> str:
        executed.append("probe")
        return "不该跑到这里"

    registry = ToolRegistry()
    registry.register(
        ToolSchema(name="probe", description="probe", parameters={"type": "object", "properties": {}}),
        probe,
    )
    try:
        calls = [ToolCall(id="call-1", name="probe", arguments={})]
        provider = _ScriptedProvider(["收尾前还想跑个工具。\nDONE"], tool_calls=[calls])
        snapshot, _ = await _run(tmp_path, provider, _FollowUpGate(times=1), registry=registry)
    finally:
        reset_settings()

    assert executed == [], "命中完成标记后仍执行了工具"
    assert len(provider.calls) == 1
    assert snapshot.context.metadata.get(COMPLETION_SIGNAL_METADATA_KEY) == "DONE"
    tool_messages = [message for message in snapshot.messages if message.role is Role.TOOL]
    assert [message.tool_call_id for message in tool_messages] == ["call-1"]
    assert "not executed" in (tool_messages[0].content or "")


async def _run_stream(
    tmp_path: Any, provider: _ScriptedProvider, follow_up: _FollowUpGate, registry: Any = None
) -> Any:
    """流式入口跑一次 run（``run_stream`` 是 GUI / HTTP / 交互 CLI 的真实路径）。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    engine = EngineContainer(run_store=store, workspace_root=str(tmp_path))
    loop = AgentLoop(provider, engine=engine, context_dir=str(tmp_path), max_iterations=5, registry=registry)
    loop._inject_follow_up = follow_up  # type: ignore[method-assign]

    async def consume() -> None:
        async for _ in loop.run_stream("做点事"):
            pass

    await consume()
    snapshot = await store.load(loop.last_run_context.run_id)
    assert snapshot is not None
    return snapshot, loop


async def test_stream_entry_short_circuits_on_marker(tmp_path: Any, monkeypatch: Any) -> None:
    """流式入口同样短路：命中后不再问 follow-up（否则 GUI / HTTP / 交互 CLI 面上 P3 等于没接）。"""
    monkeypatch.setenv("COMPLETION_SIGNAL", "DONE")
    reset_settings()
    try:
        provider = _ScriptedProvider(["先汇报一下进度", "全部完成。\nDONE"])
        follow_up = _FollowUpGate(times=2)  # 若没短路，会再跑第三轮
        snapshot, _ = await _run_stream(tmp_path, provider, follow_up)
    finally:
        reset_settings()

    assert len(provider.calls) == 2, "流式入口命中标记后仍继续了迭代"
    assert follow_up.calls == 1, "流式入口命中后不该再问 follow-up"
    assert snapshot.context.metadata.get(COMPLETION_SIGNAL_METADATA_KEY) == "DONE"


async def test_stream_entry_skips_requested_tool_calls(tmp_path: Any, monkeypatch: Any) -> None:
    """流式入口命中那轮请求的工具同样不执行，并补「未执行」占位（与逐字非流式同口径）。"""
    monkeypatch.setenv("COMPLETION_SIGNAL", "DONE")
    reset_settings()
    executed: list[str] = []

    async def probe() -> str:
        executed.append("probe")
        return "不该跑到这里"

    registry = ToolRegistry()
    registry.register(
        ToolSchema(name="probe", description="probe", parameters={"type": "object", "properties": {}}),
        probe,
    )
    try:
        calls = [ToolCall(id="call-9", name="probe", arguments={})]
        provider = _ScriptedProvider(["收尾前还想跑个工具。\nDONE"], tool_calls=[calls])
        snapshot, _ = await _run_stream(tmp_path, provider, _FollowUpGate(times=1), registry=registry)
    finally:
        reset_settings()

    assert executed == [], "流式入口命中完成标记后仍执行了工具"
    tool_messages = [message for message in snapshot.messages if message.role is Role.TOOL]
    assert [message.tool_call_id for message in tool_messages] == ["call-9"]
    assert "not executed" in (tool_messages[0].content or "")
