"""P4 无进展看门狗（E86-S06 / R5）。

四类判据 + 两例单元级补充：

- **挂死档**：provider 永不返回 ⇒ 阈值内 FAILED，错误文本具名，执行权锁已释放；
- **长工具不误杀**：工具耗时数倍阈值 ⇒ run 仍 COMPLETED（在途区间不计静默）；
- **默认 0 零任务**：阈值 0 ⇒ 不建任务、零 ``idle watchdog`` 日志；
- **6h 判据不变**：``run_stale_idle_hours`` 与 P4 是两套判据，前者不被 P4 改写。

单元级两例（:class:`IdleWatchdog` 直接驱动，不起 run）：静默期每分钟一条 WARNING（注入更短节拍）、
``hold()`` 期间不判超时。另有一例确认**流式入口**也接了同一看门狗（chunk 进展点）。

为什么这些用例必须把 ``loop.run`` 放进独立 task：看门狗命中时 ``cancel()`` 的是**当前任务**——
直接 ``await loop.run(...)`` 会把跑测试的那个任务取消掉，判据就测不到「run 被收尾成 FAILED」。
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from typing import Any

import pytest

from heagent.agent.idle_watchdog import IDLE_TIMEOUT_METADATA_KEY, IdleTimeoutError, IdleWatchdog
from heagent.agent.loop import AgentLoop
from heagent.config import get_settings, reset_settings
from heagent.engine import EngineContainer, RunStatus
from heagent.engine.store import RunStore
from heagent.pub.persist import file_lock
from heagent.pub.types import Message, ProviderResponse, ToolCall, ToolSchema, TokenUsage
from heagent.tools.registry import ToolRegistry


class _ScriptedProvider:
    """按脚本回复的 provider。

    ``hang=True`` ⇒ ``send`` **永不返回**（挂死的 LLM 调用）；``hang_stream=True`` ⇒ ``stream`` 一个
    chunk 都不产；``slow_chunks=N`` ⇒ ``stream`` 分 N 段慢速下推（每段间隔 ``chunk_gap`` 秒）。
    """

    def __init__(
        self,
        replies: list[str] | None = None,
        *,
        hang: bool = False,
        hang_stream: bool = False,
        slow_chunks: int = 0,
        chunk_gap: float = 0.0,
    ) -> None:
        self._replies = list(replies or [])
        self._hang = hang
        self._hang_stream = hang_stream
        self._slow_chunks = slow_chunks
        self._chunk_gap = chunk_gap
        self.calls = 0

    async def send(self, messages: Any, *, tools: Any = None) -> ProviderResponse:
        self.calls += 1
        if self._hang:
            await asyncio.sleep(60)
        text = self._replies.pop(0) if self._replies else "done"
        calls: list[ToolCall] = []
        if text.startswith("tool:"):
            _, name, arg = text.split(":", 2)
            calls = [ToolCall(id=f"call-{self.calls}", name=name, arguments={"path": arg})]
        return ProviderResponse(
            content="" if calls else text,
            tool_calls=calls,
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="tool_calls" if calls else "stop",
        )

    async def stream(self, messages: Any, *, tools: Any = None) -> Any:
        if self._hang_stream:
            await asyncio.sleep(60)  # 一个 chunk 都不产：流式面「provider 挂死」的形状
        if self._slow_chunks:
            # 每段间隔都短于阈值、但总时长远超阈值：只有「每个 chunk 都算进展」才不会被误杀。
            # 流式 chunk 的载体就是**部分** ``ProviderResponse``（见 ``BaseProvider.stream`` 的签名）。
            parts = _split_text(self._replies.pop(0) if self._replies else "slow stream", self._slow_chunks)
            for part in parts:
                await asyncio.sleep(self._chunk_gap)
                yield ProviderResponse(
                    content=part,
                    usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
                    model="stub",
                    finish_reason="",
                )
            return
        yield await self.send(messages, tools=tools)

    def get_metadata(self) -> Any:
        from heagent.providers.base import ProviderMetadata

        return ProviderMetadata(name="stub", model="stub")


def _split_text(text: str, parts: int) -> list[str]:
    """把文本均分成若干段（流式 chunk 的替身，保证最终拼接结果一字不差）。"""
    size = max(len(text) // max(parts, 1), 1)
    return [text[index : index + size] for index in range(0, len(text), size)] or [text]


def _loop(tmp_path: Any, provider: Any, *, registry: ToolRegistry | None = None, max_iterations: int = 3) -> AgentLoop:
    store = RunStore(base_dir=str(tmp_path / "runs"))
    engine = EngineContainer(run_store=store, workspace_root=str(tmp_path))
    return AgentLoop(
        provider,
        engine=engine,
        context_dir=str(tmp_path),
        max_iterations=max_iterations,
        registry=registry,
    )


def _enable(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    monkeypatch.setenv("RUN_IDLE_TIMEOUT_SECONDS", str(seconds))
    reset_settings()


def _disable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RUN_IDLE_TIMEOUT_SECONDS", raising=False)
    reset_settings()


@pytest.mark.asyncio
async def test_hung_provider_fails_with_idle_timeout(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """挂死档：阈值 0.5s ⇒ 3s 内 FAILED + 错误文本具名 + 执行权锁已释放。"""
    _enable(monkeypatch, 0.5)
    loop = _loop(tmp_path, _ScriptedProvider(hang=True))
    try:
        task = asyncio.create_task(loop.run("挂死"))
        started = time.monotonic()
        with pytest.raises(IdleTimeoutError) as captured:
            await asyncio.wait_for(task, timeout=3)
        elapsed = time.monotonic() - started
    finally:
        reset_settings()

    assert elapsed < 3, f"看门狗没在阈值内收手（{elapsed:.2f}s）"
    assert str(captured.value) == "idle timeout after 0.5s (no progress)"

    run_context = loop.last_run_context
    snapshot = await loop.engine.run_store.load(run_context.run_id)
    assert snapshot is not None
    assert snapshot.context.status is RunStatus.FAILED
    assert "idle timeout after 0.5s (no progress)" in (snapshot.error or "")
    # 审计面：判据本身留在 metadata 里（值 = 阈值），事后能回答「是哪条判据停的这条 run」。
    assert snapshot.context.metadata.get(IDLE_TIMEOUT_METADATA_KEY) == 0.5
    # 锁已释放：能非阻塞拿到执行权锁 = 没有残留持有者（同进程内泄漏会让后续 resume 静默失效）。
    lock_path = loop.engine.run_store.execution_lock_path(run_context.run_id)
    async with file_lock(lock_path, timeout=1.0):
        pass


@pytest.mark.asyncio
async def test_long_tool_is_not_killed(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """长工具不误杀：工具耗时 3× 阈值（1.5s vs 0.5s）⇒ run 照常 COMPLETED。"""
    _enable(monkeypatch, 0.5)
    executed: list[float] = []

    async def slow(path: str = "") -> str:
        started = time.monotonic()
        await asyncio.sleep(1.5)
        executed.append(time.monotonic() - started)
        return f"slow ok: {path}"

    registry = ToolRegistry()
    registry.register(
        ToolSchema(
            name="slow", description="slow", parameters={"type": "object", "properties": {"path": {"type": "string"}}}
        ),
        slow,
    )
    provider = _ScriptedProvider(["tool:slow:/tmp/x", "全部做完"])
    loop = _loop(tmp_path, provider, registry=registry)
    try:
        answer = await asyncio.wait_for(asyncio.create_task(loop.run("跑个长工具")), timeout=20)
    finally:
        reset_settings()

    assert answer == "全部做完"
    assert len(executed) == 1, "长工具在途被看成无进展"
    snapshot = await loop.engine.run_store.load(loop.last_run_context.run_id)
    assert snapshot is not None and snapshot.context.status is RunStatus.COMPLETED
    assert IDLE_TIMEOUT_METADATA_KEY not in snapshot.context.metadata


@pytest.mark.asyncio
async def test_default_off_spawns_no_task_and_logs_nothing(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch, caplog: Any
) -> None:
    """默认 0 = 关：run 期间不建监控任务、零 ``idle watchdog`` 日志行。"""
    _disable(monkeypatch)
    loop = _loop(tmp_path, _ScriptedProvider(["好的"]))
    try:
        with caplog.at_level(logging.DEBUG, logger="heagent.agent.run_lifecycle"):
            await asyncio.wait_for(asyncio.create_task(loop.run("关着跑")), timeout=20)
    finally:
        reset_settings()

    assert not any("idle watchdog" in record.getMessage() for record in caplog.records)
    snapshot = await loop.engine.run_store.load(loop.last_run_context.run_id)
    assert snapshot is not None and snapshot.context.status is RunStatus.COMPLETED

    # 直接判「零任务」：阈值 0 的看门狗 start() 后没有任务，也不在 asyncio 的任务集里。
    watchdog = IdleWatchdog(loop.last_run_context, timeout=0.0)
    watchdog.start()
    assert watchdog.task is None
    assert not any(task.get_name().startswith("idle-watchdog:") for task in asyncio.all_tasks())


@pytest.mark.asyncio
async def test_warning_cadence_during_silence(caplog: Any) -> None:
    """静默期告警：注入短节拍的看门狗在无进展时打 WARNING（生产节拍 60s，见常量）。"""
    watchdog = IdleWatchdog(_FakeContext("run-warn"), timeout=5.0, warning_interval=0.05)
    with caplog.at_level(logging.WARNING, logger="heagent.agent.run_lifecycle"):
        watchdog.start()
        try:
            await asyncio.sleep(0.2)
        finally:
            await watchdog.stop()

    warnings = [record for record in caplog.records if "made no progress" in record.getMessage()]
    assert warnings, "静默期没有任何 WARNING"


@pytest.mark.asyncio
async def test_hold_suspends_the_clock(caplog: Any) -> None:
    """``hold()`` 期间不判超时：在途 0.5s 而阈值 0.2s，退出后重置起点 ⇒ 不触发。"""
    context = _FakeContext("run-hold")
    watchdog = IdleWatchdog(context, timeout=0.2, warning_interval=600.0)
    with caplog.at_level(logging.WARNING, logger="heagent.agent.run_lifecycle"):
        watchdog.start()
        try:
            with watchdog.hold():
                await asyncio.sleep(0.5)
        finally:
            await watchdog.stop()

    assert IDLE_TIMEOUT_METADATA_KEY not in context.metadata
    assert not any("failing the run" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_stream_entry_also_enforces_the_timeout(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """流式入口同一条看门狗：``stream`` 一个 chunk 都不产（挂死）⇒ 阈值内 FAILED。"""
    _enable(monkeypatch, 0.5)
    loop = _loop(tmp_path, _ScriptedProvider(hang_stream=True))

    async def consume() -> None:
        async for _ in loop.run_stream("流式挂死"):
            pass

    try:
        with pytest.raises(IdleTimeoutError):
            await asyncio.wait_for(asyncio.create_task(consume()), timeout=3)
    finally:
        reset_settings()

    snapshot = await loop.engine.run_store.load(loop.last_run_context.run_id)
    assert snapshot is not None
    assert snapshot.context.status is RunStatus.FAILED
    assert "idle timeout after 0.5s (no progress)" in (snapshot.error or "")


@pytest.mark.asyncio
async def test_streaming_chunks_count_as_progress(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """流式 chunk 是进展点：总时长 3× 阈值但每段间隔都短于阈值 ⇒ 不误杀。"""
    _enable(monkeypatch, 0.5)
    provider = _ScriptedProvider(["十二个字符的输出结果"], slow_chunks=9, chunk_gap=0.2)
    loop = _loop(tmp_path, provider)

    async def consume() -> str:
        answer = ""
        async for event in loop.run_stream("慢速流"):
            if event.type == "text":
                answer += event.text or ""
        return answer

    try:
        answer = await asyncio.wait_for(asyncio.create_task(consume()), timeout=20)
    finally:
        reset_settings()

    assert answer == "十二个字符的输出结果"
    snapshot = await loop.engine.run_store.load(loop.last_run_context.run_id)
    assert snapshot is not None and snapshot.context.status is RunStatus.COMPLETED
    assert IDLE_TIMEOUT_METADATA_KEY not in snapshot.context.metadata


@pytest.mark.asyncio
async def test_paused_run_is_not_killed(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """暂停是**用户行为**：挂起 3× 阈值也不判无进展（否则 P4 会把暂停当挂死）。"""
    _enable(monkeypatch, 0.5)
    loop = _loop(tmp_path, _ScriptedProvider(["好的"]))
    loop.pause()
    try:
        task = asyncio.create_task(loop.run("暂停一会儿"))
        await asyncio.sleep(1.5)  # 3× 阈值，全程处于暂停态
        assert not task.done(), "暂停期间 run 不该结束"
        loop.unpause()
        answer = await asyncio.wait_for(task, timeout=20)
    finally:
        reset_settings()

    assert answer == "好的"
    snapshot = await loop.engine.run_store.load(loop.last_run_context.run_id)
    assert snapshot is not None and snapshot.context.status is RunStatus.COMPLETED
    assert IDLE_TIMEOUT_METADATA_KEY not in snapshot.context.metadata


@pytest.mark.asyncio
async def test_stream_paused_run_is_not_killed(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """流式入口的暂停同样不计静默（GUI / HTTP 走的就是这条路径）。"""
    _enable(monkeypatch, 0.5)
    loop = _loop(tmp_path, _ScriptedProvider(["好的"]))
    loop.pause()

    async def consume() -> None:
        async for _ in loop.run_stream("暂停一会儿"):
            pass

    try:
        task = asyncio.create_task(consume())
        await asyncio.sleep(1.5)  # 3× 阈值，全程处于暂停态
        assert not task.done(), "暂停期间流式 run 不该结束"
        loop.unpause()
        await asyncio.wait_for(task, timeout=20)
    finally:
        reset_settings()

    snapshot = await loop.engine.run_store.load(loop.last_run_context.run_id)
    assert snapshot is not None and snapshot.context.status is RunStatus.COMPLETED
    assert IDLE_TIMEOUT_METADATA_KEY not in snapshot.context.metadata


@pytest.mark.asyncio
async def test_waiting_for_follow_up_is_not_idle(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """等用户输入（follow-up 回调）期间不计静默：回调慢 3× 阈值仍 COMPLETED 且真的续了下一轮。"""
    _enable(monkeypatch, 0.5)
    injected = 0

    async def slow_follow_up() -> list[Message]:
        nonlocal injected
        if injected:
            return []
        injected += 1
        await asyncio.sleep(1.5)  # 用户在终端里想了 1.5s
        return [Message(role="user", content="补充一句")]

    provider = _ScriptedProvider(["第一轮", "第二轮结束"])
    loop = _loop(tmp_path, provider)
    loop.follow_up_callback = slow_follow_up
    try:
        answer = await asyncio.wait_for(asyncio.create_task(loop.run("等我说完")), timeout=20)
    finally:
        reset_settings()

    assert answer == "第二轮结束"
    assert provider.calls == 2, "慢速 follow-up 之后的第二轮没跑到"
    snapshot = await loop.engine.run_store.load(loop.last_run_context.run_id)
    assert snapshot is not None and snapshot.context.status is RunStatus.COMPLETED
    assert IDLE_TIMEOUT_METADATA_KEY not in snapshot.context.metadata


@pytest.mark.asyncio
async def test_stale_marker_from_a_previous_attempt_is_not_reused() -> None:
    """续跑一条曾被看门狗击杀的 run：盘上残留的 ``idle_timeout_seconds`` 不得让**本次**判据为真。

    否则用户在续跑里按 Ctrl+C 会被误记成 idle timeout 失败（`metadata["cancelled"]` 丢失 ⇒ 自动续跑会续它）。
    """
    context = _FakeContext("run-stale")
    context.metadata[IDLE_TIMEOUT_METADATA_KEY] = 0.5  # 上一次尝试留下的
    watchdog = IdleWatchdog(context, timeout=0.0)  # 本次关着
    watchdog.start()

    assert IDLE_TIMEOUT_METADATA_KEY not in context.metadata, "残留标记没被清掉"
    assert watchdog.fired is False
    assert watchdog.timeout_error() is None, "上次的标记被当成了这次的超时"

    # 判据必须是**内存态的 fired**，不是 metadata 上的键：start 之后哪怕又有人写进这个键
    # （盘上恢复 / 别的组件写），只要本实例没亲手判过超时，就不得把它当成本次的击杀。
    context.metadata[IDLE_TIMEOUT_METADATA_KEY] = 0.7
    assert watchdog.timeout_error() is None


@pytest.mark.asyncio
async def test_timeout_error_only_after_this_watchdog_fires() -> None:
    """``timeout_error()`` 只在本实例真的判过超时后返回异常，文本即票面那句。"""
    context = _FakeContext("run-fired")
    watchdog = IdleWatchdog(context, timeout=0.2, warning_interval=600.0)
    watchdog.start()
    # 看门狗 cancel 的是「它启动时所在的任务」= 跑本测试的任务；换成哑任务，别把测试自己取消掉。
    dummy = asyncio.create_task(asyncio.sleep(30))
    watchdog._run_task = dummy
    try:
        await asyncio.sleep(0.5)
        assert watchdog.fired is True
        assert dummy.cancelled() or dummy.done()
        error = watchdog.timeout_error()
        assert error is not None
        assert str(error) == "idle timeout after 0.2s (no progress)"
        assert context.metadata[IDLE_TIMEOUT_METADATA_KEY] == 0.2
    finally:
        dummy.cancel()
        await watchdog.stop()


def test_stale_idle_hours_judgement_is_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    """6h 判据不变：P4 是**新增**判据，不取代也不改写 ``run_stale_idle_hours``。"""
    _disable(monkeypatch)
    try:
        assert get_settings().run_idle_timeout_seconds == 0.0
        assert get_settings().run_stale_idle_hours == 6.0
    finally:
        reset_settings()

    # 陈旧收尾的判据里不许出现 P4 的任何字样（两套阈值互相独立，改一个不该动另一个）。
    source = inspect.getsource(RunStore.close_stale_running)
    assert "idle_timeout" not in source
    assert "run_idle_timeout_seconds" not in source


class _FakeContext:
    """``RunContext`` 的最小替身：看门狗只读写 ``run_id`` 与 ``metadata`` 两处。"""

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self.metadata: dict[str, Any] = {}


def test_messages_are_still_plain_types() -> None:
    """防误用：本文件的夹具消息仍是 ``pub.types`` 的模型（跨模块数据禁原始 dict）。"""
    message = Message(role="user", content="x")
    assert isinstance(message.content, str)
