"""续跑与前台 run 的 workspace 互斥（E81-S07 / R2 / A79 下半，**形态 B**：真正 run 串行）。

形态 B 由两半组成，两半都必须有判据，缺一半就退化：

1. **延后投递**（`run_lifecycle.init_new_run` 只挂起 → `execute_run` / `stream_run` 的 `finally` 才
   投递，且顺序固定为「落盘 → 释放 workspace 锁 → 投递」）：触发本次 sweep 的前台 run 永远不与
   续跑并发 —— 这正是原票面「触发点 = 前台 run 启动那一刻」与闸门互斥的根因。判据是**时序**，
   不能只断言 `workspace_busy` 不出现（那条在旧实现里也是绿的）。
2. **workspace 粒度闸门**（`auto_resume.workspace_lock_path` 一把锁、两侧同一推导）：前台 run
   非阻塞持有（拿不到照常跑），续跑批次非阻塞尝试（拿不到整批 `workspace_busy`）。

`report` / `off` 两档零行为变化：`report` 仍当场扫（只列不跑）、`off` 不挂起不取锁。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from heagent.agent import auto_resume as ar
from heagent.agent import run_lifecycle
from heagent.agent.loop import AgentLoop
from heagent.config import reset_settings
from heagent.engine import EngineContainer
from heagent.engine.context import RunContext
from heagent.engine.store import RunStore
from heagent.pub.persist import file_lock
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("clean_settings")


RESUME_NOTICE = "resumed_from_iteration="


def _config(*, mode: str = "resume") -> SimpleNamespace:
    return SimpleNamespace(run_auto_resume_enabled=mode != "off", run_auto_resume_mode=mode)


def _stale_ctx() -> RunContext:
    """「最后活动于 48 小时前」的运行上下文（真时钟，不依赖夹具时点）。"""
    ctx = RunContext(iteration=2, metadata={})
    ctx.updated_at = (datetime.now() - timedelta(hours=48)).isoformat(timespec="seconds")
    return ctx


class _GatedProvider:
    """前台 run 的 provider 替身：``send`` 卡在 ``release`` 上，用来制造「run 仍在跑」的确定窗口。"""

    def __init__(self, release: asyncio.Event) -> None:
        self._release = release
        self.started = asyncio.Event()

    async def send(self, messages: Any, *, tools: Any = None) -> Any:
        self.started.set()
        await self._release.wait()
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


class _PlainProvider(_GatedProvider):
    """不设闸门的 provider：一次回答即终局（给「真跑一次 run」的用例用）。"""

    def __init__(self) -> None:
        release = asyncio.Event()
        release.set()
        super().__init__(release)


def _notices(caplog: Any) -> list[str]:
    """``resume`` 档的**逐 run 公告**（``resumed_from_iteration=`` 是它的判别特征，汇总行不带）。"""
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and RESUME_NOTICE in r.getMessage()]


async def _seed_stale(store: RunStore) -> str:
    """写一条「陈旧的 running」快照，返回 run_id（真 sweep 会把它收尾成 FAILED）。"""
    ctx = _stale_ctx()
    await store.start(ctx, prompt="p", system="s")
    await store.checkpoint(ctx, prompt="p", system="s", messages=[Message(role=Role.USER, content="hi")], results=[])
    # sweep 的 mtime 粗筛（方案 A）以「mtime ≈ updated_at」为前提：回拨 updated_at 时同步老化 mtime。
    age = (datetime.now() - datetime.fromisoformat(ctx.updated_at)).total_seconds()
    stamp = time.time() - age
    os.utime(store._path(ctx.run_id), (stamp, stamp))
    return ctx.run_id


async def _drain_tasks() -> None:
    """清场：把本用例派生出的后台续跑任务收干净（集合是容器级共享态）。"""
    for task in list(run_lifecycle._AUTO_RESUME_TASKS):
        run_lifecycle._AUTO_RESUME_TASKS.discard(task)
        if not task.done():
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


# ── 判据 1：延后投递（时序） ──


@pytest.mark.asyncio
async def test_resume_starts_only_after_the_triggering_run_finishes(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """前台 run 卡在 provider 期间**不得**有续跑公告；它结束后才恰有一条。

    反证方向（见 plan 的注入表）：把投递点挪回 ``init_new_run`` ⇒ 本用例的「窗口内 0 条」断言转红。
    """
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_DIR", tmp_path / "locks")
    monkeypatch.setenv("RUN_AUTO_RESUME_ENABLED", "true")
    monkeypatch.setenv("RUN_AUTO_RESUME_MODE", "resume")
    reset_settings()

    store = RunStore(base_dir=str(tmp_path / "runs"))
    run_id = await _seed_stale(store)  # 先种陈旧 running：前台 run 的 sweep 会收尾它
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    release = asyncio.Event()
    provider = _GatedProvider(release)
    loop = AgentLoop(provider, engine=engine, context_dir=str(tmp_path), max_iterations=5)

    try:
        with caplog.at_level(logging.WARNING):
            task = asyncio.create_task(loop.run("hi"))
            await asyncio.wait_for(provider.started.wait(), timeout=10)
            await asyncio.sleep(0.05)  # 给「万一有人当场投递」留出窗口

            # 前提：sweep 真的产出并被挂起（否则下面的「0 条」只是「什么都没扫到」）
            assert loop._pending_auto_resume == [run_id]
            assert _notices(caplog) == [], "触发 run 还没结束，续跑就已投递（形态 B 被破坏）"

            release.set()
            assert await asyncio.wait_for(task, timeout=10) == "done"

            # run 结束（finally 里释放锁 → 投递）之后，续跑才发生且恰一次
            for _ in range(200):
                if _notices(caplog):
                    break
                await asyncio.sleep(0.01)
            notices = _notices(caplog)
            assert len(notices) == 1, notices
            assert f"run_id={run_id}" in notices[0]
            assert loop._pending_auto_resume == []  # 取空即清，不会重复投递
    finally:
        await _drain_tasks()


# ── 判据 2：workspace 闸门（整批 workspace_busy） ──


@pytest.mark.asyncio
async def test_workspace_busy_skips_the_whole_batch(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同一 workspace 的锁被前台占着 ⇒ 整批一条都不执行，全部记 ``workspace_busy``。"""
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_DIR", tmp_path / "locks")
    store = RunStore(base_dir=str(tmp_path / "runs"))
    await _seed_stale(store)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    closed = await engine.close_stale_runs_once()
    assert len(closed) == 1

    template = AgentLoop(_PlainProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=5)
    requeued: list[str] = []
    scanner = ar.AutoResumeScanner(
        _config(),
        engine,
        lambda: ar.clone_loop_for_resume(template),
        workspace_root=str(tmp_path),
        requeue=requeued.extend,  # 生产装配 = loop._pending_auto_resume.extend
    )
    try:
        with caplog.at_level(logging.WARNING):
            async with file_lock(ar.workspace_lock_path(str(tmp_path)), timeout=0):
                report = await asyncio.wait_for(scanner.submit(closed), timeout=10)

        assert report is not None
        assert report.executed == []
        assert [c.reason for c in report.skipped] == [ar.REASON_WORKSPACE_BUSY]
        assert _notices(caplog) == [], "闸门忙时不该逐 run 公告"
        summary = [r.getMessage() for r in caplog.records if "candidates=" in r.getMessage()]
        assert len(summary) == 1, summary
        assert f"{closed[0]}:workspace_busy" in summary[0]
        # 闸门在占位与 claim 锁之外 ⇒ 被挡下的一批不烧本进程额度、不在 runs/占位集合留痕
        assert ar.attempted_run_ids() == frozenset()
        # 回灌：闸门忙可重试 ⇒ 候选必须交回挂起清单，否则「宁可少续一次」变成「永远不续」
        assert requeued == closed
    finally:
        await _drain_tasks()


@pytest.mark.asyncio
async def test_different_workspaces_do_not_block_each_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """锁键含 workspace 分量 ⇒ 持 ``root_a`` 的锁不影响 ``root_b`` 的续跑。"""
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_DIR", tmp_path / "locks")
    store = RunStore(base_dir=str(tmp_path / "runs"))
    await _seed_stale(store)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    closed = await engine.close_stale_runs_once()
    other_root = tmp_path / "another-workspace"

    template = AgentLoop(_PlainProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=5)
    scanner = ar.AutoResumeScanner(
        _config(), engine, lambda: ar.clone_loop_for_resume(template), workspace_root=str(other_root)
    )
    try:
        async with file_lock(ar.workspace_lock_path(str(tmp_path)), timeout=0):
            report = await asyncio.wait_for(scanner.submit(closed), timeout=20)

        assert report is not None
        assert report.executed == closed, report.skipped
        assert ar.REASON_WORKSPACE_BUSY not in {c.reason for c in report.skipped}
    finally:
        await _drain_tasks()


# ── 判据 3：report / off 零行为变化 ──


@pytest.mark.asyncio
async def test_report_and_off_do_not_take_the_workspace_lock(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``report`` 档只列不跑（被持锁也照常出清单行）；``off`` 档不挂起、不取锁。"""
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_DIR", tmp_path / "locks")
    monkeypatch.setenv("RUN_AUTO_RESUME_ENABLED", "true")
    monkeypatch.setenv("RUN_AUTO_RESUME_MODE", "off")
    reset_settings()

    store = RunStore(base_dir=str(tmp_path / "runs"))
    run_id = await _seed_stale(store)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    closed = await engine.close_stale_runs_once()
    assert closed == [run_id]

    # report 档：被持锁也照常产出清单（它零执行、根本不碰 workspace 闸门），且不新建锁文件
    locks_dir = tmp_path / "locks"
    report_scanner = ar.AutoResumeScanner(_config(mode="report"), engine, lambda: None)
    with caplog.at_level(logging.WARNING):
        async with file_lock(ar.workspace_lock_path(str(tmp_path)), timeout=0):
            # 快照取在**持锁之后**：锁文件是本用例自己这把锁建出来的，不算扫描器留下的
            before_report = set(locks_dir.glob("workspace-*.lock")) if locks_dir.is_dir() else set()
            report = await asyncio.wait_for(report_scanner.scan_once(closed), timeout=10)
            after_report = set(locks_dir.glob("workspace-*.lock")) if locks_dir.is_dir() else set()
    assert report is not None and report.resumable
    lines = [r.getMessage() for r in caplog.records if "mode=report" in r.getMessage()]
    assert len(lines) == 1, lines
    assert after_report - before_report == set(), after_report - before_report

    # off 档：真跑一次 run ⇒ 不挂起、且**不新增** workspace 锁文件（上面 report 段与闸门用例都会建锁，
    # 所以这里比的是「跑之前 / 跑之后」的集合差，而不是「目录为空」）
    before = set(locks_dir.glob("workspace-*.lock")) if locks_dir.is_dir() else set()
    loop = AgentLoop(_PlainProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=5)
    await loop.run("hi")
    assert loop._pending_auto_resume == []
    after = set(locks_dir.glob("workspace-*.lock")) if locks_dir.is_dir() else set()
    assert after - before == set(), after - before


# ── 判据 4：投递必须在释放 workspace 锁之后（顺序不变式，确定性判据） ──


@pytest.mark.asyncio
async def test_delivery_happens_after_the_workspace_lock_is_released(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """前台 run 的 `finally` 里「释放锁 → 投递」顺序不可换：投递那一刻锁必须已释放。

    为什么用替身量这一条：真投递只是 `create_task`，任务真正抢锁发生在此后的调度点 ⇒ 只靠
    「续跑最终是否发生」观察不到顺序错误（投递先于释放时，任务跑到时锁多半已经放掉，用例会假绿）。
    这里把 `_hold_workspace_lock` 换成记录型替身、把投递换成「记下此刻锁是否已关」的探针，
    顺序错误当场可判 —— 而顺序错误在生产上的后果是：批次第一步撞上自己人的锁 ⇒ 整批
    `workspace_busy`，`resume` 档在正常流程里永不发生。
    """
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_DIR", tmp_path / "locks")
    monkeypatch.setenv("RUN_AUTO_RESUME_ENABLED", "true")
    monkeypatch.setenv("RUN_AUTO_RESUME_MODE", "resume")
    reset_settings()

    store = RunStore(base_dir=str(tmp_path / "runs"))
    await _seed_stale(store)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    loop = AgentLoop(_PlainProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=5)

    class _RecordingStack:
        def __init__(self) -> None:
            self.closed = False

        async def aclose(self) -> None:
            self.closed = True

    stack = _RecordingStack()
    observed: dict[str, Any] = {}

    async def _fake_hold(_loop: Any) -> _RecordingStack:
        return stack

    def _fake_deliver(_loop: Any) -> None:
        observed["pending"] = list(_loop._pending_auto_resume)
        observed["released"] = stack.closed
        _loop._pending_auto_resume.clear()  # 吃掉挂起清单：本用例不派生真后台任务

    monkeypatch.setattr(run_lifecycle, "_hold_workspace_lock", _fake_hold)
    monkeypatch.setattr(run_lifecycle, "_deliver_pending_auto_resume", _fake_deliver)

    # Plan A backgrounding: pending is populated by the background maintenance task; make the
    # test premise deterministic by holding the provider until pending is populated.
    # 只门第一次调用：续跑段（克隆共享同一 provider 实例）发生在投递清空 pending 之后，
    # 逐次等待会在那里空转到超时。
    _real_send = loop.provider.send
    _pending_seen = False

    async def _send_after_pending(messages: Any, *, tools: Any = None) -> Any:
        nonlocal _pending_seen
        if not _pending_seen:
            deadline = time.monotonic() + 10
            while not loop._pending_auto_resume:
                if time.monotonic() > deadline:
                    raise AssertionError("pending not populated within 10s")
                await asyncio.sleep(0.01)
            _pending_seen = True
        return await _real_send(messages, tools=tools)

    monkeypatch.setattr(loop.provider, "send", _send_after_pending)

    await loop.run("hi")

    assert observed["pending"], "前提：sweep 真的挂起了清单（否则本用例什么都没验到）"
    assert observed["released"] is True, "投递发生在释放 workspace 锁之前（顺序被换 ⇒ 批次永远 workspace_busy）"


# ── 判据 5：流式入口与 run() 逐字同口径（交互主路径走的是 run_stream） ──


@pytest.mark.asyncio
async def test_stream_run_delivers_after_release_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`stream_run` 的「取锁 → 释放 → 投递」与 `execute_run` 同口径，顺序错误同样当场转红。

    为什么要单独一例：两条终结路径是**两份显式代码**（不是共享 helper），且 `stream_runtime` 是按名
    import 的 ⇒ 在 `run_lifecycle` 上打的桩对流式路径无效。CLI 交互与 GUI 走的正是 `run_stream`，
    只测 `run()` 等于把交互主路径留在判据之外。
    """
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_DIR", tmp_path / "locks")
    monkeypatch.setenv("RUN_AUTO_RESUME_ENABLED", "true")
    monkeypatch.setenv("RUN_AUTO_RESUME_MODE", "resume")
    reset_settings()

    from heagent.agent import stream_runtime as sr

    store = RunStore(base_dir=str(tmp_path / "runs"))
    await _seed_stale(store)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    loop = AgentLoop(_PlainProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=5)

    class _RecordingStack:
        def __init__(self) -> None:
            self.closed = False

        async def aclose(self) -> None:
            self.closed = True

    stack = _RecordingStack()
    observed: dict[str, Any] = {}

    async def _fake_hold(_loop: Any) -> _RecordingStack:
        return stack

    def _fake_deliver(_loop: Any) -> None:
        observed["pending"] = list(_loop._pending_auto_resume)
        observed["released"] = stack.closed
        _loop._pending_auto_resume.clear()

    monkeypatch.setattr(sr, "_hold_workspace_lock", _fake_hold)
    monkeypatch.setattr(sr, "_deliver_pending_auto_resume", _fake_deliver)

    # Plan A backgrounding: pending is populated by the background maintenance task; make the
    # test premise deterministic by holding the stream until pending is populated.
    # 只门第一次调用：续跑段（克隆共享同一 provider 实例）发生在投递清空 pending 之后，
    # 逐次等待会在那里空转到超时。
    _real_stream = loop.provider.stream
    _pending_seen = False

    async def _stream_after_pending(messages: Any, *, tools: Any = None) -> Any:
        nonlocal _pending_seen
        if not _pending_seen:
            deadline = time.monotonic() + 10
            while not loop._pending_auto_resume:
                if time.monotonic() > deadline:
                    raise AssertionError("pending not populated within 10s")
                await asyncio.sleep(0.01)
            _pending_seen = True
        async for ev in _real_stream(messages, tools=tools):
            yield ev

    monkeypatch.setattr(loop.provider, "stream", _stream_after_pending)

    events = [event async for event in loop.run_stream("hi")]

    assert any(getattr(event, "type", None) == "done" for event in events), "前提：流式 run 真的跑完"
    assert observed["pending"], "前提：sweep 真的挂起了清单"
    assert observed["released"] is True, "流式入口的投递发生在释放 workspace 锁之前（顺序被换）"
