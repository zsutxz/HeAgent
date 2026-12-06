"""取消路径：``asyncio.shield`` 摘标记 + 取消批次补发汇总（E81-S03 / R4 + 台账 A82①）。

三条判据各钉一件事：

1. 取消落在 ``resume()`` 在途时 ⇒ 盘上 ``auto_resume`` 标记被摘、终态仍是 sweep 写的 FAILED、
   ``error`` **不**带 ``auto-resume attempted:`` 前缀（取消不是失败），日志里恰一条
   ``cancelled=true`` 汇总行；事后人工 ``resume()`` 不带 ``trigger="auto"``（A82① 的用户可见面）。
2. 清理期间**再**注入一次取消 ⇒ ``shield`` 让清理仍跑完（标记照样被摘），原始 ``CancelledError``
   照旧抛出、不换成第二类异常。
3. 没带标记的 run 被取消 ⇒ 一次写盘都不发生（不加前缀、不改状态、无标记可摘）。

为什么取消窗口要自己造：``submit()`` 返回时 task 往往还没被调度，「投递后立刻 cancel」会取消在
``_mark_auto_resume`` **之前**（标记都没落盘，判据 1 就退化成恒真）⇒ 用闸门把 ``resume()`` 卡住，
把取消点确定性地放进「标记已落盘、resume 未返回」这个唯一窗口里。

铁律复述：取消时**不**新写终态（``mark_terminal`` 禁止二次写）、占位不回收（INV-7 不重试）、
不进 ``_record_failed_before_start``（那条路径加前缀，属「进 run() 前失败」而非取消）。
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from heagent.agent import auto_resume as ar
from heagent.agent.loop import AgentLoop
from heagent.engine import EngineContainer, RunStatus
from heagent.engine.context import RunContext
from heagent.engine.store import RunStore
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage

if TYPE_CHECKING:
    from pathlib import Path


# ── 替身与夹具（与 ``test_auto_resume_visibility.py`` 同风格） ──


@pytest.fixture(autouse=True)
def _lock_dir_in_tmp(tmp_path: Any, monkeypatch: Any) -> None:
    """锁根钉到 tmp：真续跑按 run 落 ``auto_resume-<id>.lock`` 且刻意不删，不隔离则留孤儿锁进仓库。"""
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_DIR", tmp_path / "locks")


def _config(*, enabled: bool = True, mode: str = "resume") -> SimpleNamespace:
    return SimpleNamespace(run_auto_resume_enabled=enabled, run_auto_resume_mode=mode)


class _StubProvider:
    """最小 provider 替身：本文件里 ``resume()`` 恒被取消在闸门上，provider 实际不被调到。"""

    async def send(self, messages: Any, *, tools: Any = None) -> Any:
        return ProviderResponse(
            content="done",
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="stop",
        )

    async def stream(self, messages: Any, *, tools: Any = None) -> Any:
        yield await self.send(messages, tools=tools)

    def get_metadata(self) -> Any:
        from heagent.providers.base import ProviderMetadata

        return ProviderMetadata(name="stub", model="stub")


def _stale_ctx(*, iteration: int = 2, metadata: dict[str, Any] | None = None) -> RunContext:
    """构造一个「最后活动于 48 小时前」的上下文（真时钟，不依赖夹具时点）。"""
    ctx = RunContext(iteration=iteration, metadata=dict(metadata or {}))
    ctx.updated_at = (datetime.now() - timedelta(hours=48)).isoformat(timespec="seconds")
    return ctx


async def _seed(store: RunStore, ctx: RunContext) -> str:
    await store.start(ctx, prompt="p", system="s")
    await store.checkpoint(
        ctx,
        prompt="p",
        system="s",
        messages=[Message(role=Role.USER, content="hi")],
        results=[],
    )
    # sweep 的 mtime 粗筛（方案 A）以「mtime ≈ updated_at」为前提：回拨 updated_at 时同步老化 mtime。
    age = (datetime.now() - datetime.fromisoformat(ctx.updated_at)).total_seconds()
    stamp = time.time() - age
    os.utime(store._path(ctx.run_id), (stamp, stamp))
    return ctx.run_id


async def _swept_engine(tmp_path: Path, *, iteration: int = 2) -> tuple[EngineContainer, str]:
    """用**真** sweep 收尾一条陈旧 running，返回 ``(container, run_id)``（终态已写 FAILED）。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    run_id = await _seed(store, _stale_ctx(iteration=iteration))
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    closed = await engine.close_stale_runs_once()
    assert closed == [run_id]
    return engine, run_id


class _GatedLoop:
    """真 ``AgentLoop`` 的闸门外壳：只把 ``resume()`` 卡住，里子仍是真 loop。

    为什么需要它：取消必须落在「``_mark_auto_resume`` 已落盘、``resume()`` 未返回」这个窗口，
    否则判据证明不了「标记被摘」。``release`` 刻意永不放开 —— 这一条只等被取消。
    """

    def __init__(self, loop: AgentLoop) -> None:
        self.loop = loop
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def resume(self, run_id: str) -> str:
        self.entered.set()
        await self.release.wait()
        return await self.loop.resume(run_id)


def _scanner(engine: EngineContainer, loop: _GatedLoop) -> ar.AutoResumeScanner:
    return ar.AutoResumeScanner(_config(), engine, lambda: loop)  # type: ignore[arg-type]


def _summaries(caplog: Any) -> list[str]:
    """带 ``candidates=`` 的行 = 汇总行/清单行；逐 run 公告与失败行从不带该字段。"""
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING and "candidates=" in record.getMessage()
    ]


def _started_events(engine: EngineContainer, run_id: str) -> list[Any]:
    return [e for e in engine.events.recent_events if e.event_type == "run_started" and e.run_id == run_id]


@pytest.fixture(autouse=True)
def _clean_attempts() -> Any:
    """占位是模块级进程状态（``AUTO_RESUME_MAX_PER_PROCESS`` = 1）⇒ 每个用例前后各清一次。"""
    ar.reset_auto_resume_state()
    yield
    ar.reset_auto_resume_state()


async def _cancel_in_flight(
    engine: EngineContainer, loop: _GatedLoop, scanner: ar.AutoResumeScanner, run_id: str
) -> asyncio.Task[Any]:
    """投递后等闸门被进入（= 标记已落盘）再取消，返回那个已取消的 task。"""
    task = scanner.submit([run_id])
    assert task is not None
    await asyncio.wait_for(loop.entered.wait(), timeout=5)
    snapshot = await engine.run_store.load(run_id)
    assert snapshot is not None
    # 前提取证：不先确认标记真落盘，后面「标记被摘」的断言就是恒真的。
    assert ar.is_auto_resume(snapshot.context) is True
    task.cancel()
    return task


# ── 判据 1：取消 ⇒ 摘标记 + 不写前缀/终态 + 一条 cancelled 汇总 + 事后人工 resume 干净 ──


@pytest.mark.asyncio
async def test_cancel_clears_the_mark_and_keeps_the_sweep_terminal(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, run_id = await _swept_engine(tmp_path, iteration=4)
    loop = _GatedLoop(AgentLoop(_StubProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10))
    scanner = _scanner(engine, loop)

    with caplog.at_level(logging.WARNING):
        task = await _cancel_in_flight(engine, loop, scanner, run_id)
        with pytest.raises(asyncio.CancelledError):
            await task

    snapshot = await engine.run_store.load(run_id)
    assert snapshot is not None
    assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata
    assert ar.RESUMED_FROM_ITERATION_KEY in snapshot.context.metadata  # 摘标记不连带写起点（刻意保留）
    assert snapshot.context.status is RunStatus.FAILED  # sweep 写的终态不被二次写
    error = snapshot.error or ""
    assert not error.startswith(ar.AUTO_RESUME_ERROR_PREFIX), error

    summaries = _summaries(caplog)
    cancelled_lines = [line for line in summaries if "cancelled=true" in line]
    assert len(cancelled_lines) == 1, summaries
    assert "mode=resume" in cancelled_lines[0]
    assert "candidates=1" in cancelled_lines[0]
    assert "executed=[]" in cancelled_lines[0], cancelled_lines[0]
    assert f"skipped=[{run_id}:{ar.REASON_CANCELLED_BY_SHUTDOWN}]" in cancelled_lines[0], cancelled_lines[0]

    # 用户可见面（A82①）：取消后的人工 resume 不得被误标成自动续跑、不吃 error 前缀。
    assert await loop.loop.resume(run_id) == "done"
    started = _started_events(engine, run_id)
    assert started and "trigger" not in started[-1].details
    resumed = await engine.run_store.load(run_id)
    assert resumed is not None
    assert not (resumed.error or "").startswith(ar.AUTO_RESUME_ERROR_PREFIX), resumed.error


# ── 判据 2：清理期间再注入取消 ⇒ shield 让清理跑完，异常种类不变 ──


@pytest.mark.asyncio
async def test_second_cancel_during_cleanup_still_clears_the_mark(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, run_id = await _swept_engine(tmp_path)
    loop = _GatedLoop(AgentLoop(_StubProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10))
    scanner = _scanner(engine, loop)

    real_clear = ar.AutoResumeScanner._clear_auto_resume_mark
    holder: dict[str, asyncio.Task[Any]] = {}
    cleanup_done = asyncio.Event()
    extra_cancels: list[bool] = []

    async def _clear_with_second_cancel(self: ar.AutoResumeScanner, target: str) -> bool:
        # 第二次取消落在 ``asyncio.shield`` 包住的那次 await 上：没有 shield 时清理在此中断。
        extra_cancels.append(holder["task"].cancel())
        try:
            return await real_clear(self, target)
        finally:
            cleanup_done.set()

    monkeypatch.setattr(ar.AutoResumeScanner, "_clear_auto_resume_mark", _clear_with_second_cancel)

    with caplog.at_level(logging.WARNING):
        task = scanner.submit([run_id])
        assert task is not None
        holder["task"] = task
        await asyncio.wait_for(loop.entered.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # 被 shield 摘出去的内层清理任务仍在跑 ⇒ 等它收尾再断言盘上结果。
        await asyncio.wait_for(cleanup_done.wait(), timeout=5)

    assert extra_cancels == [True], extra_cancels  # 前提：第二次取消确实发出去了
    assert task.cancelled() is True  # 原始 CancelledError 照旧终止任务，没有换成第二类异常
    snapshot = await engine.run_store.load(run_id)
    assert snapshot is not None
    assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata  # 清理抗住二次取消
    assert snapshot.context.status is RunStatus.FAILED
    # 汇总行必须打在 ``await shield(...)`` **之前**：二次取消时清理可能被打断，日志若在后面就没了。
    cancelled_lines = [line for line in _summaries(caplog) if "cancelled=true" in line]
    assert len(cancelled_lines) == 1, caplog.records
    assert f"skipped=[{run_id}:{ar.REASON_CANCELLED_BY_SHUTDOWN}]" in cancelled_lines[0]


# ── 判据 3：没有标记 ⇒ 零写盘 ──


@pytest.mark.asyncio
async def test_cancel_without_mark_performs_no_write(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, run_id = await _swept_engine(tmp_path)
    loop = _GatedLoop(AgentLoop(_StubProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10))
    scanner = _scanner(engine, loop)

    async def _noop_mark(self: ar.AutoResumeScanner, target: str, verdict: Any) -> None:
        """造「取消时盘上没有 ``auto_resume`` 标记」的形态（标记写入不属本 entry 的改点）。"""

    monkeypatch.setattr(ar.AutoResumeScanner, "_mark_auto_resume", _noop_mark)

    writes: list[str] = []
    real_save = engine.run_store.save

    async def _spy_save(snapshot: Any) -> Any:
        writes.append(snapshot.context.run_id)
        return await real_save(snapshot)

    monkeypatch.setattr(engine.run_store, "save", _spy_save)

    with caplog.at_level(logging.WARNING):
        task = scanner.submit([run_id])
        assert task is not None
        await asyncio.wait_for(loop.entered.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert writes == []  # 无标记可摘 ⇒ 一次 save 都不该发生
    snapshot = await engine.run_store.load(run_id)
    assert snapshot is not None
    assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata
    assert snapshot.context.status is RunStatus.FAILED
    assert not (snapshot.error or "").startswith(ar.AUTO_RESUME_ERROR_PREFIX)
    # 汇总行与清理解耦：即便零写盘，取消批次仍要留一行（否则日志里这批凭空消失）。
    cancelled_lines = [line for line in _summaries(caplog) if "cancelled=true" in line]
    assert len(cancelled_lines) == 1, caplog.records
    assert f"skipped=[{run_id}:{ar.REASON_CANCELLED_BY_SHUTDOWN}]" in cancelled_lines[0]


# ── 判据 4：清理写盘失败 ⇒ 不吐第二类异常、标记留在盘上、日志留 cleanup_cancelled ──


@pytest.mark.asyncio
async def test_cleanup_save_failure_keeps_the_cancel_semantics(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """清理期写盘抛 ``Exception`` ⇒ 仍以原始 ``CancelledError`` 终止，且只记一条 ``cleanup_cancelled``。

    为什么必须有一例：``_clear_auto_resume_mark`` 的 ``except Exception`` 分支无判据时，把它改成
    ``raise`` 三例全绿 —— 而那一改会让「取消语义」被一个磁盘错误换成 ``RuntimeError``（调用方看到
    的异常种类变了），且盘上标记的残留无人记录。本用例同时钉三件事：异常种类不变、恰一条
    ``reason=cleanup_cancelled``、标记仍在（fail-loud 留痕，供事后人工排查）。
    """
    engine, run_id = await _swept_engine(tmp_path)
    loop = _GatedLoop(AgentLoop(_StubProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10))
    scanner = _scanner(engine, loop)

    real_save = engine.run_store.save
    calls: list[int] = []

    async def _flaky_save(snapshot: Any) -> str:
        calls.append(1)
        if len(calls) >= 2:  # 第 1 次是 ``_mark_auto_resume``，第 2 次才是清理那次
            raise RuntimeError("disk full")
        return await real_save(snapshot)

    monkeypatch.setattr(engine.run_store, "save", _flaky_save)

    with caplog.at_level(logging.WARNING):
        task = scanner.submit([run_id])
        assert task is not None
        await asyncio.wait_for(loop.entered.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):  # 不是 RuntimeError：异常种类必须不变
            await task

    assert task.cancelled() is True
    assert len(calls) == 2, calls
    cleanup = [r.getMessage() for r in caplog.records if "reason=cleanup_cancelled" in r.getMessage()]
    assert len(cleanup) == 1, caplog.records
    assert "disk full" in cleanup[0]
    snapshot = await engine.run_store.load(run_id)
    assert snapshot is not None
    # 清理失败 ⇒ 标记留在盘上（这是刻意的 fail-loud 留痕：不假装清干净）
    assert ar.AUTO_RESUME_METADATA_KEY in snapshot.context.metadata
    assert snapshot.context.status is RunStatus.FAILED
