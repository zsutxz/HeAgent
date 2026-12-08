"""执行权锁：同一条 run 在任一时刻只有一个执行者（全库审查 H1，2026-12-06）。

**H1 的形状**：人工 ``resume()`` 对一条「另一个执行者正在跑」的 run 没有任何防线——
``resume_runtime.build_resume_state`` 只对 ``COMPLETED`` 短路，TUI 的「恢复」按钮对任何状态
都放开 ⇒ 点下去就是两个执行者各自 checkpoint、互相覆写同一个 ``run_id``，不需要时序巧合。

**为什么选锁而不是盘上存活判据**：``updated_at`` 只在轮边界刷新（provider / 工具长调用期间
不动）、心跳 ``.alive`` 只覆盖工具在途，两者都答不了「另一个进程正在跑它吗」；而用
``updated_at`` 判活会把 6 小时内的手工崩溃恢复一并拒掉。锁由执行者持有 ⇒ 它自己就是所有权
凭证，崩溃时随进程退出自动释放（死 run 没有持有者，恢复照旧）。

判据面（与下面用例一一对应）：

1. 外部持有执行权锁 ⇒ ``resume()`` 抛 ``AgentResumeError``，且**一行都不落盘**；
2. 真跑一次 run 期间锁被持有、终态落盘之后才放开（顺序即语义：续跑方不可能早于盘面看到终态）；
3. 崩溃留下的 run（无持有者）照旧可恢复；
4. 在途续跑挡住第二次 ``resume()``（TUI 点「正在跑」的 run 的形状）；
5. 拿不到锁的**全新** run 照常跑（只记一条 WARNING——前台 run 不为 advisory 锁让路）；
6. ``RunStore.prune``：执行权锁随记录回收，且不会被「无主锁」那一遍扫走（unlink 活锁 =
   互斥失效：A 等旧 inode、B 拿新文件同时成立）；
7. 自动续跑的失败善后遇到「已被别人持有」的 run：一个字都不写（否则会把在途 RUNNING 快照
   改写成「失败过」）。
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from heagent.agent.auto_resume import (
    AUTO_RESUME_METADATA_KEY,
    REASON_CROSS_PROCESS_CLAIMED,
    AutoResumeScanner,
)
from heagent.agent.loop import AgentLoop
from heagent.engine import EngineContainer, RunStatus
from heagent.engine.context import RunContext
from heagent.engine.store import RunSnapshot, RunStore
from heagent.providers.base import ProviderMetadata
from heagent.pub.exceptions import AgentResumeError
from heagent.pub.persist import file_lock
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from heagent.tools.registry import ToolRegistry

pytestmark = pytest.mark.usefixtures("clean_settings")


def _final(content: str) -> ProviderResponse:
    return ProviderResponse(
        content=content,
        usage=TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        model="stub",
        finish_reason="stop",
    )


class _StubProvider:
    """最小 provider：按序返回预置响应，并记录调用次数。"""

    def __init__(self, responses: list[ProviderResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[list[Message]] = []

    async def send(self, messages: list[Message], *, tools: list[object] | None = None) -> ProviderResponse:
        self.calls.append(list(messages))
        return self._responses.pop(0) if self._responses else _final("no more responses")

    async def stream(
        self, messages: list[Message], *, tools: list[object] | None = None
    ) -> AsyncGenerator[ProviderResponse, None]:
        yield await self.send(messages, tools=tools)

    def get_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(name="stub", model="stub")


class _BlockingProvider(_StubProvider):
    """首响前挂住，直到测试放行——把「run 正在执行」这个状态定格下来。"""

    def __init__(self, started: asyncio.Event, release: asyncio.Event) -> None:
        super().__init__([_final("recovered")])
        self._started = started
        self._release = release

    async def send(self, messages: list[Message], *, tools: list[object] | None = None) -> ProviderResponse:
        self.calls.append(list(messages))
        self._started.set()
        await self._release.wait()
        return _final("recovered")


def _engine(tmp_path: Path) -> tuple[EngineContainer, RunStore]:
    store = RunStore(base_dir=str(tmp_path / "runs"))
    return EngineContainer(run_store=store), store


async def _seed(store: RunStore, *, status: RunStatus = RunStatus.RUNNING) -> RunContext:
    """种一条快照（``RUNNING`` = 崩溃残留，``FAILED`` = 已收尾），返回它的 run_context。"""
    ctx = RunContext(iteration=2)
    messages = [Message(role=Role.USER, content="crashed")]
    await store.start(ctx, prompt="crashed", system=None)
    await store.checkpoint(ctx, prompt="crashed", system=None, messages=messages, results=[])
    if status is RunStatus.FAILED:
        ctx.mark_terminal(RunStatus.FAILED, iteration=2)
        await store.checkpoint(ctx, prompt="crashed", system=None, messages=messages, results=[], error="boom")
    return ctx


# ══════════════════════════════════════════════════════════════════════
# 1 / 2 / 3 / 4 / 5：resume 的所有权面
# ══════════════════════════════════════════════════════════════════════


class TestResumeOwnership:
    async def test_resume_is_refused_while_another_executor_holds_the_run(
        self, tmp_path: Path, fresh_registry: ToolRegistry
    ) -> None:
        """另一执行者持有这条 run ⇒ ``resume()`` 显性失败，且**一行都不落盘**。

        「不落盘」是这条判据的牙：闸门若放在 ``build_resume_state`` / 检查点之后，被拒的续跑
        仍会把 ``updated_at`` 写进在途 run 的快照——那份快照属于别人。
        """
        engine, store = _engine(tmp_path)
        ctx = await _seed(store)
        snapshot_path = store._path(ctx.run_id)
        before = snapshot_path.read_bytes()

        provider = _StubProvider([_final("should never run")])
        loop = AgentLoop(provider, registry=fresh_registry, engine=engine)
        held = store.execution_lock_path(ctx.run_id)
        with pytest.raises(AgentResumeError) as excinfo:
            async with file_lock(held, timeout=0):
                await loop.resume(ctx.run_id)

        assert ctx.run_id in str(excinfo.value)
        assert provider.calls == []
        assert snapshot_path.read_bytes() == before  # 连检查点都没写

    @pytest.mark.parametrize("stream", [False, True])
    async def test_resume_locks_before_reading_snapshot(
        self, tmp_path: Path, fresh_registry: ToolRegistry, monkeypatch: pytest.MonkeyPatch, stream: bool
    ) -> None:
        engine, store = _engine(tmp_path)
        ctx = await _seed(store)
        original_load = store.load
        reads = 0

        async def load(run_id: str) -> RunSnapshot | None:
            nonlocal reads
            reads += 1
            with pytest.raises(OSError):
                async with file_lock(store.execution_lock_path(run_id), timeout=0):
                    pytest.fail("snapshot read started before acquiring the execution lock")
            return await original_load(run_id)

        monkeypatch.setattr(store, "load", load)
        loop = AgentLoop(_StubProvider([_final("recovered")]), registry=fresh_registry, engine=engine)
        if stream:
            events = [event async for event in loop.resume_stream(ctx.run_id)]
            assert events[-1].final_answer == "recovered"
        else:
            assert await loop.resume(ctx.run_id) == "recovered"
        assert reads >= 1

    async def test_a_run_nobody_holds_can_still_be_resumed(self, tmp_path: Path, fresh_registry: ToolRegistry) -> None:
        """崩溃留下的 run（无持有者）照旧可恢复——闸门不能退化成「RUNNING 一律拒」。"""
        engine, store = _engine(tmp_path)
        ctx = await _seed(store, status=RunStatus.FAILED)

        loop = AgentLoop(_StubProvider([_final("recovered")]), registry=fresh_registry, engine=engine)
        assert await loop.resume(ctx.run_id) == "recovered"

        after = await store.load(ctx.run_id)
        assert after is not None
        assert after.context.status is RunStatus.COMPLETED

    async def test_the_lock_is_held_for_the_whole_run_and_released_at_the_end(
        self, tmp_path: Path, fresh_registry: ToolRegistry, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """真跑一次 run：执行中锁被持有，**终态落盘那一刻锁仍在手上**，结束后才放开（顺序即语义）。

        放锁挪到 persist 之前的回归，两个端点断言（执行中持有 / 结束后释放）都抓不住——判据必须量
        「终态 save 那一刻」的锁状态（2026-12-08 审查 L7；「那一刻」手法同 M10 判据）。
        """
        engine, store = _engine(tmp_path)
        started, release = asyncio.Event(), asyncio.Event()
        loop = AgentLoop(_BlockingProvider(started, release), registry=fresh_registry, engine=engine)

        # save 探针：量「每次落盘那一刻」执行权锁是否仍被持有（终态 save 必须在放锁之前）。
        save_lock_states: list[bool] = []
        original_save = store.save

        async def _spy_save(snapshot: object) -> None:
            try:
                async with file_lock(store.execution_lock_path(snapshot.context.run_id), timeout=0):  # type: ignore[attr-defined]
                    save_lock_states.append(False)
            except OSError:
                save_lock_states.append(True)
            return await original_save(snapshot)

        monkeypatch.setattr(store, "save", _spy_save)

        task = asyncio.create_task(loop.run("hi"))
        await started.wait()
        run_ids = await store.list_runs()
        assert len(run_ids) == 1
        run_id = run_ids[0]
        held = store.execution_lock_path(run_id)

        with pytest.raises(OSError):
            async with file_lock(held, timeout=0):
                pass

        release.set()
        await task

        assert save_lock_states, "终态落盘必须真的发生过（探针一次都没拦到 save）"
        assert all(save_lock_states), "终态 save 那一刻锁必须仍被持有（放锁提前会在这里转红）"

        # 终态已在盘上、锁已放开：此刻后到的续跑看到的是 COMPLETED 而不是「在途」
        snapshot = await store.load(run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.COMPLETED
        async with file_lock(held, timeout=0):
            pass

    async def test_second_resume_of_a_run_in_flight_is_refused(
        self, tmp_path: Path, fresh_registry: ToolRegistry
    ) -> None:
        """同一条 run 的在途续跑挡住第二次 ``resume()``（TUI 点「正在跑」的 run 的形状）。"""
        engine, store = _engine(tmp_path)
        ctx = await _seed(store, status=RunStatus.FAILED)

        started, release = asyncio.Event(), asyncio.Event()
        first = AgentLoop(_BlockingProvider(started, release), registry=fresh_registry, engine=engine)
        second_provider = _StubProvider([_final("second executor")])
        second = AgentLoop(second_provider, registry=fresh_registry, engine=engine)

        task = asyncio.create_task(first.resume(ctx.run_id))
        await started.wait()  # 第一个执行者已进主循环、持着执行权锁

        with pytest.raises(AgentResumeError):
            await second.resume(ctx.run_id)
        assert second_provider.calls == []

        release.set()
        assert await task == "recovered"

    async def test_a_fresh_run_still_runs_when_the_lock_cannot_be_taken(
        self,
        tmp_path: Path,
        fresh_registry: ToolRegistry,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """全新 run 拿不到锁只记 WARNING 照常跑：``run_id`` 本次新铸，没有第二个执行者。

        让 ``execution_lock_path`` 指到「父路径是普通文件」的位置 ⇒ 建锁必抛 ``OSError``，
        走的就是生产里文件系统故障那条分支（不是替身分支）。
        """
        engine, store = _engine(tmp_path)
        blocker = tmp_path / "not-a-directory"
        blocker.write_text("x", encoding="utf-8")
        monkeypatch.setattr(store, "execution_lock_path", lambda run_id: blocker / f"{run_id}.run.lock")

        loop = AgentLoop(_StubProvider([_final("ok")]), registry=fresh_registry, engine=engine)
        with caplog.at_level(logging.WARNING, logger="heagent.agent.run_lifecycle"):
            assert await loop.run("hi") == "ok"

        assert any("run execution lock unavailable" in record.getMessage() for record in caplog.records)


# ══════════════════════════════════════════════════════════════════════
# 自动续跑的失败善后：别人持有这条 run 时一个字都不写
# ══════════════════════════════════════════════════════════════════════


class TestAutoResumeCleanupRespectsTheOwner:
    async def test_auto_resume_gives_up_without_touching_a_run_held_by_another_executor(self, tmp_path: Path) -> None:
        """scanner 输了起跑线（执行权锁被人工续跑占住）⇒ 记 skip、**不**往在途快照写失败痕迹。

        没有这道判据时：``_record_failed_before_start`` 会在善后里给快照补 ``auto-resume attempted:``
        前缀并摘标记——把一条正被跑着的快照改写成「失败过」。

        ``reason`` 记的是 ``cross_process_claimed``（并发现实）而**不是** ``resume_failed``：锁被
        别人持有是正常并发结果，记成失败会让汇总行 ``skipped=[id:resume_failed]`` 看起来像故障。
        """
        engine, store = _engine(tmp_path)
        ctx = await _seed(store, status=RunStatus.FAILED)
        scanner = AutoResumeScanner(
            SimpleNamespace(run_auto_resume_enabled=True, run_auto_resume_mode="resume"),
            engine,
            lambda: AgentLoop(_StubProvider([_final("never runs")]), registry=None, engine=engine),
            workspace_root=str(tmp_path),  # 并行用例之间不共用 workspace 闸门（键随根变化）
        )

        async with file_lock(store.execution_lock_path(ctx.run_id), timeout=0):
            task = scanner.submit([ctx.run_id])
            assert task is not None
            report = await task

        snapshot = await store.load(ctx.run_id)
        assert report.executed == []
        assert [candidate.reason for candidate in report.skipped] == [REASON_CROSS_PROCESS_CLAIMED]
        assert snapshot is not None
        assert snapshot.error == "boom"  # 没补 `auto-resume attempted:` 前缀
        assert snapshot.context.status is RunStatus.FAILED  # 状态也没动

    async def test_the_cleanup_holds_the_execution_lock_across_the_whole_read_modify_write(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """善后全程持锁：``save`` 那一刻执行权锁必须**仍被本任务持有**。

        反证方向：把实现退回「探针拿到即放」⇒ ``save`` 时锁已释放、同一任务能再取到 ⇒
        记 ``False``、断言转红。这条窗口不能靠「最终内容对不对」测（探针式最终内容也一样），
        只能在**写盘那一瞬**量锁的状态。
        """
        engine, store = _engine(tmp_path)
        ctx = await _seed(store, status=RunStatus.FAILED)
        scanner = AutoResumeScanner(
            SimpleNamespace(run_auto_resume_enabled=True, run_auto_resume_mode="resume"),
            engine,
            lambda: AgentLoop(_StubProvider([_final("never runs")]), registry=None, engine=engine),
            workspace_root=str(tmp_path),
        )

        # 现场：``_mark_auto_resume`` 已落标记、``resume()`` 进主循环前失败。
        seeded = await store.load(ctx.run_id)
        assert seeded is not None
        seeded.context.metadata[AUTO_RESUME_METADATA_KEY] = True
        await store.save(seeded)

        held_during_save: list[bool] = []
        original_save = store.save

        async def _spy_save(snapshot: Any) -> str:
            # 同一任务里再取同一把锁：取不到 ⇒ 主路径仍持有它（善后是持锁写盘）。
            try:
                async with file_lock(store.execution_lock_path(ctx.run_id), timeout=0):
                    held_during_save.append(False)
            except OSError:
                held_during_save.append(True)
            return await original_save(snapshot)

        monkeypatch.setattr(store, "save", _spy_save)
        await scanner._record_failed_before_start(ctx.run_id)

        assert held_during_save == [True], "善后写盘时执行权锁必须仍被持有（探针式会在 save 前放锁）"


# ══════════════════════════════════════════════════════════════════════
# 7：自动续跑的**标记写入**同样持执行权锁（2026-12-08 审查 L5）
# ══════════════════════════════════════════════════════════════════════


class TestAutoResumeMarkOwnsTheExecutionLock:
    """``_mark_auto_resume`` 的 load→写标记→save 必须在执行权锁内完成。

    它此前只持**跨进程占位锁**（保护「谁拥有这条 run」），与执行者/人工续跑者对同一份快照的
    读改写没有互斥：标记可能被对方刚落的 init checkpoint 整份覆写（这条 run 从此被
    ``already_resumed`` 排除、漏续一次），也可能反向留「FAILED + 标记」。方向 fail-closed
    （绝不双跑），代价是漏续——与 INV-7 同族，但成因可消除。
    """

    def _scanner(self, engine: EngineContainer, tmp_path: Path) -> AutoResumeScanner:
        return AutoResumeScanner(
            SimpleNamespace(run_auto_resume_enabled=True, run_auto_resume_mode="resume"),
            engine,
            lambda: AgentLoop(_StubProvider([_final("never runs")]), registry=None, engine=engine),
            workspace_root=str(tmp_path),
        )

    async def test_the_mark_writes_nothing_when_an_executor_holds_the_run(self, tmp_path: Path) -> None:
        """执行权被持有 ⇒ 一个字都不写、返回 ``False``（调用方据此落 ``cross_process_claimed``）。"""
        engine, store = _engine(tmp_path)
        ctx = await _seed(store, status=RunStatus.FAILED)
        scanner = self._scanner(engine, tmp_path)
        before = await store.load(ctx.run_id)
        assert before is not None

        async with file_lock(store.execution_lock_path(ctx.run_id), timeout=0):
            marked = await scanner._mark_auto_resume(  # noqa: SLF001 - 被断言的正是这一步
                ctx.run_id, SimpleNamespace(resumed_from_iteration=1)
            )

        assert marked is False
        after = await store.load(ctx.run_id)
        assert after is not None
        assert after.context.metadata == before.context.metadata, "别人持锁期间绝不能被写上自动续跑标记"

    async def test_the_mark_holds_the_lock_while_saving(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """写标记那一刻锁必须仍被本任务持有（探针式会在 save 之前放锁）。"""
        engine, store = _engine(tmp_path)
        ctx = await _seed(store, status=RunStatus.FAILED)
        scanner = self._scanner(engine, tmp_path)

        held: list[bool] = []
        original_save = store.save

        async def _spy_save(snapshot: Any) -> str:
            try:
                async with file_lock(store.execution_lock_path(ctx.run_id), timeout=0):
                    held.append(False)
            except OSError:
                held.append(True)
            return await original_save(snapshot)

        monkeypatch.setattr(store, "save", _spy_save)

        verdict = SimpleNamespace(resumed_from_iteration=1)
        assert await scanner._mark_auto_resume(ctx.run_id, verdict) is True  # noqa: SLF001
        assert held == [True], "标记的读改写必须整体在锁内（探针式会在 save 前放锁）"
        snapshot = await store.load(ctx.run_id)
        assert snapshot is not None
        assert snapshot.context.metadata[AUTO_RESUME_METADATA_KEY] is True


# ══════════════════════════════════════════════════════════════════════
# 6：prune 的回收口径
# ══════════════════════════════════════════════════════════════════════


def _age(path: Path, *, days: float = 10) -> None:
    ts = time.time() - days * 86_400
    os.utime(path, (ts, ts))


class TestPruneOwnsTheExecutionLock:
    async def test_execution_lock_is_recycled_with_its_record(self, tmp_path: Path) -> None:
        """记录过期 ⇒ 执行权锁随记录一并回收（不留无主锁）。"""
        store = RunStore(base_dir=str(tmp_path / "runs"))
        base = tmp_path / "runs"
        base.mkdir(parents=True, exist_ok=True)
        record = base / "old-run.json"
        record.write_text("{}", encoding="utf-8")
        exec_lock = store.execution_lock_path("old-run")
        exec_lock.write_text("", encoding="utf-8")
        _age(record)
        _age(exec_lock)

        assert await store.prune(retention_days=7) == 2

        assert not record.exists()
        assert not exec_lock.exists()

    async def test_live_execution_lock_is_never_swept_as_an_orphan_lock(self, tmp_path: Path) -> None:
        """记录仍在（新鲜）而执行权锁 mtime 很老 ⇒ **不许**当无主锁删掉。

        无主锁那一遍按「去掉 ``.lock`` 后缀」反推记录名，对 ``<run_id>.run.lock`` 会推出
        ``<run_id>.run``（永远不命中）。若放任它进那一遍，unlink 一条正被持有的锁会让
        「A 等旧 inode、B 拿新文件」同时成立 —— 互斥直接失效。
        """
        store = RunStore(base_dir=str(tmp_path / "runs"))
        base = tmp_path / "runs"
        base.mkdir(parents=True, exist_ok=True)
        record = base / "fresh-run.json"
        record.write_text("{}", encoding="utf-8")
        exec_lock = store.execution_lock_path("fresh-run")
        exec_lock.write_text("", encoding="utf-8")
        _age(exec_lock, days=30)  # 长 run 期间锁文件从不被 touch

        assert await store.prune(retention_days=7) == 0

        assert record.exists()
        assert exec_lock.exists()

    async def test_a_live_execution_lock_survives_an_expired_record(self, tmp_path: Path) -> None:
        """活锁永不因记录过期被回收（回收前非阻塞探锁，2026-12-07 L23）。

        证伪方向：去掉 ``prune`` 回收前的 ``file_lock(exec_lock, timeout=0)`` 探测（改回「过期即
        unlink」）即转红——长跑 run + 短保留期下，A 等旧 inode、B 拿新文件，互斥当场失效。
        判据本体：持锁期 ``prune == 0`` 且四件套原样；放锁后同一轮 ``prune == 4`` 全收。
        """
        store = RunStore(base_dir=str(tmp_path / "runs"))
        base = tmp_path / "runs"
        base.mkdir(parents=True, exist_ok=True)
        record = base / "long-run.json"
        record.write_text("{}", encoding="utf-8")
        exec_lock = store.execution_lock_path("long-run")
        exec_lock.write_text("", encoding="utf-8")
        _age(record)
        _age(exec_lock)

        artifacts = base / "long-run"
        artifacts.mkdir()
        heartbeat = base / "long-run.alive"
        heartbeat.touch()
        _age(heartbeat)

        async with file_lock(exec_lock, timeout=0):
            assert await store.prune(retention_days=7) == 0
            assert not await store.delete("long-run")
            assert all(path.exists() for path in (record, exec_lock, artifacts, heartbeat))

        assert await store.prune(retention_days=7) == 4
        assert not any(path.exists() for path in (record, exec_lock, artifacts, heartbeat))

    async def test_expired_orphan_execution_lock_is_reaped_after_release(self, tmp_path: Path) -> None:
        store = RunStore(base_dir=str(tmp_path / "runs"))
        lock = store.execution_lock_path("orphan")
        async with file_lock(lock, timeout=0):
            _age(lock)
            assert await store.prune(retention_days=7) == 0
            assert lock.exists()
        assert await store.prune(retention_days=7) == 1
        assert not lock.exists()

    async def test_a_held_orphan_short_lock_is_not_reaped(self, tmp_path: Path) -> None:
        """无主**配套短锁**（``<run_id>.json.lock``）也走持锁回收：被持有 ⇒ 保留到下一轮。

        与执行权锁同一条纪律（``persist.retire_lock``）：从「扫描出候选」到「执行 unlink」之间，若有人
        正拿着这把短锁在写记录，无证明的 unlink 会让「持有者锁着旧 inode」与「下一个写入者 open 出
        同路径新文件」同时成立 ⇒ 互斥从那一刻失效。所以「记录已不存在 + 自身已过期」这两条筛选之后，
        还必须加一条「此刻没有持有者」。
        """
        store = RunStore(base_dir=str(tmp_path / "runs"))
        base = tmp_path / "runs"
        base.mkdir(parents=True, exist_ok=True)
        orphan_lock = base / "gone.json.lock"
        orphan_lock.write_bytes(b"\n")
        _age(orphan_lock)

        async with file_lock(orphan_lock, timeout=0):  # 有人正拿着这把短锁
            assert await store.prune(retention_days=7) == 0
            assert orphan_lock.exists(), "被持有的短锁绝不能被回收"

        assert await store.prune(retention_days=7) == 1
        assert not orphan_lock.exists()
