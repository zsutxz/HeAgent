"""``RunStore.close_stale_running``：陈旧 running 快照的收尾口径。

判据与三条不变量的来源（2026-11-12 runtime_stats 运维实测）：

- 判据：``status == running`` 且 ``updated_at`` 超 ``max_idle_hours``（活进程每轮迭代
  都 touch 快照）。
- 只能写 ``FAILED``：写 ``aborted`` 之类会让 ``RunSnapshot`` 校验失败，该 run 从统计里
  整条消失。
- ``updated_at`` 必须保持末次真实活动时刻：时长口径 ``updated_at - started_at``，写收尾
  时刻会把每个死 run 放大数小时到数天（实测 4 个死 run 让某日累计时长 4.2h → 4.0d）。
- payload（messages / results / final_answer）原样保留。
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta

import pytest

from heagent.agent.loop import AgentLoop
from heagent.agent.run_lifecycle import drain_startup_maintenance
from heagent.agent.tool_execution import _run_heartbeat_tick
from heagent.config import get_settings, reset_settings
from heagent.engine import EngineContainer
from heagent.engine.context import RunContext, RunStatus
from heagent.engine.store import RunStore
from heagent.pub.types import Message, ToolResult

NOW = datetime(2026, 11, 12, 10, 0, 0)


def _stale_ctx(*, idle_hours: float = 22.0) -> RunContext:
    """构造一个「最后活动于 idle_hours 小时前」的 running 上下文。"""
    ctx = RunContext()
    ctx.updated_at = (NOW - timedelta(hours=idle_hours)).isoformat(timespec="seconds")
    return ctx


async def _seed(store: RunStore, ctx: RunContext, *, messages=None, results=None) -> None:
    await store.start(ctx, prompt="p", system="s")
    if messages is not None or results is not None:
        await store.checkpoint(
            ctx,
            prompt="p",
            system="s",
            messages=messages or [],
            results=results or [],
            final_answer="done",
        )
    # 粗筛（T-20261205-1 方案 A）以快照文件 mtime 为先判，前提「mtime ≈ updated_at」由生产写路径
    # 保证（touch 后 save）。测试回拨 updated_at 时同步老化 mtime，否则走 now=None 路径
    # （容器/loop 级用例）的粗筛会把种子当新鲜文件跳过。now 注入的 store 级用例不粗筛，老化无害。
    _age_file_to_updated_at(store, ctx)


def _age_file_to_updated_at(store: RunStore, ctx: RunContext) -> None:
    """把快照文件 mtime 老化到与 ``ctx.updated_at`` 同龄（真实时钟基准）。"""
    try:
        age = (datetime.now() - datetime.fromisoformat(ctx.updated_at)).total_seconds()
    except (TypeError, ValueError):
        return  # updated_at 本身不可解析（正是本文件某用例的种子）：无「同龄」可言，保持原 mtime
    if age > 0:
        stamp = time.time() - age
        os.utime(store._path(ctx.run_id), (stamp, stamp))


class TestCloseStaleRunning:
    @pytest.mark.asyncio
    async def test_a_snapshot_held_by_an_executor_is_not_closed(self, tmp_path) -> None:
        """执行权锁被持有 ⇒ 跳过收尾（2026-12-08 审查 L4）。

        「陈旧 = 没人管」这个前提只在没人在跑时成立。长 provider 调用期间快照的 ``updated_at``
        十几小时不动，此时另一进程的 sweep 若不带锁地 load→FAILED→save，会把恢复中刚落的
        checkpoint 整份覆写。证伪方向：收尾前不探锁 ⇒ 它照样被标 FAILED（断言转红）。
        """
        from heagent.pub.persist import file_lock

        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = _stale_ctx()
        await _seed(store, ctx)

        async with file_lock(store.execution_lock_path(ctx.run_id), timeout=0):
            assert await store.close_stale_running(max_idle_hours=6, now=NOW) == []
            snapshot = await store.load(ctx.run_id)
            assert snapshot is not None
            assert snapshot.context.status is RunStatus.RUNNING, "别人持锁期间绝不能被标为 failed"
            assert snapshot.error is None

        assert await store.close_stale_running(max_idle_hours=6, now=NOW) == [ctx.run_id]

    @pytest.mark.asyncio
    async def test_the_sweep_holds_the_execution_lock_while_saving(self, tmp_path, monkeypatch) -> None:
        """收尾写盘那一刻执行权锁必须仍被本任务持有（探针式会在 save 之前放锁）。"""

        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = _stale_ctx()
        await _seed(store, ctx)

        from heagent.pub.persist import file_lock

        held_during_save: list[bool] = []
        original_save = store.save

        async def _spy_save(snapshot) -> str:
            try:
                async with file_lock(store.execution_lock_path(ctx.run_id), timeout=0):
                    held_during_save.append(False)
            except OSError:
                held_during_save.append(True)
            return await original_save(snapshot)

        monkeypatch.setattr(store, "save", _spy_save)

        assert await store.close_stale_running(max_idle_hours=6, now=NOW) == [ctx.run_id]
        assert held_during_save == [True], "收尾的读改写必须整体在锁内（探针式会在 save 前放锁）"

    @pytest.mark.asyncio
    async def test_closes_stale_running_and_keeps_payload(self, tmp_path) -> None:
        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = _stale_ctx()
        messages = [Message(role="user", content="hello"), Message(role="assistant", content="hi")]
        results = [ToolResult(tool_call_id="c1", content="ok")]
        await _seed(store, ctx, messages=messages, results=results)

        closed = await store.close_stale_running(max_idle_hours=6, now=NOW)

        assert closed == [ctx.run_id]
        snapshot = await store.load(ctx.run_id)
        assert snapshot is not None
        # 只能写 failed（写别值会让快照校验失败、整条从统计消失）
        assert snapshot.context.status is RunStatus.FAILED
        # updated_at 保持末次真实活动时刻，不收尾时刻
        assert snapshot.context.updated_at == ctx.updated_at
        assert snapshot.error is not None
        assert snapshot.error.startswith("interrupted: stale running snapshot")
        assert ctx.updated_at in snapshot.error
        # payload 原样保留
        assert snapshot.messages == messages
        assert snapshot.results == results
        assert snapshot.final_answer == "done"

    @pytest.mark.asyncio
    async def test_fresh_running_left_untouched(self, tmp_path) -> None:
        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = _stale_ctx(idle_hours=1)
        await _seed(store, ctx)

        assert await store.close_stale_running(max_idle_hours=6, now=NOW) == []
        snapshot = await store.load(ctx.run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.RUNNING
        assert snapshot.error is None

    @pytest.mark.asyncio
    async def test_boundary_idle_is_not_closed(self, tmp_path) -> None:
        """恰好等于阈值不算陈旧（``idle_hours <= max_idle_hours`` 放行）。"""
        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = _stale_ctx(idle_hours=6)
        await _seed(store, ctx)

        assert await store.close_stale_running(max_idle_hours=6, now=NOW) == []

    @pytest.mark.asyncio
    async def test_terminal_runs_left_untouched(self, tmp_path) -> None:
        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = _stale_ctx()
        stale = ctx.updated_at
        ctx.mark_terminal(RunStatus.COMPLETED)
        ctx.updated_at = stale  # mark_terminal 会推进时钟，这里还原成陈旧时刻
        await _seed(store, ctx)

        assert await store.close_stale_running(max_idle_hours=6, now=NOW) == []
        snapshot = await store.load(ctx.run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.COMPLETED

    @pytest.mark.asyncio
    async def test_corrupt_snapshot_is_skipped(self, tmp_path) -> None:
        """损坏 JSON 不影响其余记录的收尾（load() 返回 None 即跳过）。"""
        base = tmp_path / "runs"
        store = RunStore(base_dir=str(base))
        ctx = _stale_ctx()
        await _seed(store, ctx)
        (base / "broken.json").write_text("{not json", encoding="utf-8")

        assert await store.close_stale_running(max_idle_hours=6, now=NOW) == [ctx.run_id]

    @pytest.mark.asyncio
    async def test_unparsable_updated_at_is_skipped(self, tmp_path, caplog) -> None:
        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = RunContext()
        ctx.updated_at = "not-a-timestamp"
        await _seed(store, ctx)

        with caplog.at_level("WARNING", logger="heagent.engine.store"):
            assert await store.close_stale_running(max_idle_hours=6, now=NOW) == []
        assert any("unparsable updated_at" in record.message for record in caplog.records)
        snapshot = await store.load(ctx.run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.RUNNING

    @pytest.mark.asyncio
    async def test_multiple_stale_runs_returned_sorted(self, tmp_path) -> None:
        store = RunStore(base_dir=str(tmp_path / "runs"))
        ids = []
        for idle in (30.0, 20.0, 40.0):
            ctx = _stale_ctx(idle_hours=idle)
            await _seed(store, ctx)
            ids.append(ctx.run_id)

        closed = await store.close_stale_running(max_idle_hours=6, now=NOW)

        assert closed == sorted(ids)

    @pytest.mark.asyncio
    async def test_negative_idle_hours_rejected(self, tmp_path) -> None:
        store = RunStore(base_dir=str(tmp_path / "runs"))
        with pytest.raises(ValueError, match="max_idle_hours"):
            await store.close_stale_running(max_idle_hours=-1)


class _FakeEngine:
    """只暴露 ``run_store`` 的假 engine：心跳 tick 的唯一依赖（不构造真容器）。"""

    def __init__(self, store: RunStore) -> None:
        self.run_store = store


class _FakeLoop:
    """``_run_heartbeat_tick`` 只读 ``loop.engine.run_store``，故按鸭子类型给最小替身。"""

    def __init__(self, store: RunStore) -> None:
        self.engine = _FakeEngine(store)


def _age(path, hours: float) -> None:
    """把文件 mtime 拨到 ``NOW - hours``（心跳新鲜度按 mtime 判，测试需要固定时钟）。"""
    ts = (NOW - timedelta(hours=hours)).timestamp()
    os.utime(path, (ts, ts))


class TestHeartbeatKeepsLiveRun:
    """工具在途心跳：快照时钟陈旧、但进程仍在干活时不得被收尾。

    现实来源（2026-11-25 运维实测）：一次长工具把 ``updated_at`` 拖过阈值，另一个进程启动时
    把在跑的 run 标成 failed。快照只在轮边界 checkpoint 刷新，因此「还活着」必须另有磁盘信号
    ——`RunStore.heartbeat()` 写的 ``<run_id>.alive``；fresh 即证进程在跑。
    """

    @pytest.mark.asyncio
    async def test_fresh_heartbeat_blocks_the_sweep(self, tmp_path) -> None:
        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = _stale_ctx(idle_hours=22)
        await _seed(store, ctx)
        await store.heartbeat(ctx.run_id)
        _age(store._heartbeat_path(ctx.run_id), hours=1)

        assert await store.close_stale_running(max_idle_hours=6, now=NOW) == []
        snapshot = await store.load(ctx.run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.RUNNING
        assert snapshot.error is None
        assert store._heartbeat_path(ctx.run_id).exists()

    @pytest.mark.asyncio
    async def test_stale_heartbeat_does_not_block_and_is_removed(self, tmp_path) -> None:
        """心跳本身也陈旧 ⇒ 证实进程已死，正常收尾并顺手清掉心跳文件。"""
        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = _stale_ctx(idle_hours=22)
        await _seed(store, ctx)
        await store.heartbeat(ctx.run_id)
        _age(store._heartbeat_path(ctx.run_id), hours=22)

        assert await store.close_stale_running(max_idle_hours=6, now=NOW) == [ctx.run_id]
        assert not store._heartbeat_path(ctx.run_id).exists()

    @pytest.mark.asyncio
    async def test_terminal_checkpoint_and_delete_clean_the_heartbeat(self, tmp_path) -> None:
        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = RunContext()
        await _seed(store, ctx)
        await store.heartbeat(ctx.run_id)
        assert store._heartbeat_path(ctx.run_id).exists()

        ctx.mark_terminal(RunStatus.COMPLETED)
        await store.checkpoint(ctx, prompt="p", system="s", messages=[], results=[], final_answer="done")
        assert not store._heartbeat_path(ctx.run_id).exists()

        await store.heartbeat(ctx.run_id)
        assert await store.delete(ctx.run_id) is True
        assert not store._heartbeat_path(ctx.run_id).exists()

    @pytest.mark.asyncio
    async def test_prune_reaps_heartbeats_of_gone_and_expired_records(self, tmp_path) -> None:
        """心跳不会永久堆积：记录已不存在（无主）或记录本轮过期，都随 prune 回收。"""
        store = RunStore(base_dir=str(tmp_path / "runs"))
        # ① 无主心跳：从来没有对应快照（delete 之后残留 / 手工清理过记录）。
        orphan_id = "deadbeefdeadbeefdeadbeefdeadbeef"
        await store.heartbeat(orphan_id)
        _age(store._heartbeat_path(orphan_id), hours=24 * 30)
        # ② 过期记录 + 心跳：记录过期被删时心跳随之清掉。
        ctx = _stale_ctx()
        await _seed(store, ctx)
        await store.heartbeat(ctx.run_id)
        _age(store._path(ctx.run_id), hours=24 * 30)
        _age(store._heartbeat_path(ctx.run_id), hours=24 * 30)

        assert await store.prune(retention_days=7) >= 2
        assert not store._heartbeat_path(orphan_id).exists()
        assert not store._heartbeat_path(ctx.run_id).exists()


@pytest.mark.asyncio
async def test_run_heartbeat_tick_refreshes_the_store_file(tmp_path) -> None:
    """工具在途续租的附带动作：每个 tick 刷新一次心跳文件（``_run_heartbeat_tick`` 的唯一职责）。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    ctx = RunContext()
    tick = _run_heartbeat_tick(_FakeLoop(store), ctx)

    await tick()

    assert store._heartbeat_path(ctx.run_id).exists()


class _StubProvider:
    async def send(self, messages, *, tools=None):
        from heagent.pub.types import ProviderResponse, TokenUsage

        return ProviderResponse(
            content="done",
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="stop",
        )

    async def stream(self, messages, *, tools=None):
        yield await self.send(messages, tools=tools)

    def get_metadata(self):
        from heagent.providers.base import ProviderMetadata

        return ProviderMetadata(name="stub", model="stub")


class TestCloseStaleRunsOnce:
    """``EngineContainer.close_stale_runs_once``：与 prune_runs_once 同构的去重/故障立场 + 接线。"""

    @pytest.mark.asyncio
    async def test_sweeps_then_dedupes(self, tmp_path, caplog) -> None:
        """清单三条口径一次钉住：发现序 / 去重 / 不含历史已 FAILED（外加汇总 INFO 文案）。"""
        store = RunStore(base_dir=str(tmp_path / "runs"))
        first, second = _stale_ctx(), _stale_ctx()
        await _seed(store, first)
        await _seed(store, second)
        # 已终态的陈旧 run 不进清单：收尾闸只看 RUNNING
        done = _stale_ctx()
        stale_at = done.updated_at
        done.mark_terminal(RunStatus.FAILED)
        done.updated_at = stale_at  # mark_terminal 会推进时钟，这里还原成陈旧时刻
        await _seed(store, done)
        engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)

        with caplog.at_level(logging.INFO, logger="heagent.engine.container"):
            closed = await engine.close_stale_runs_once()

        # 发现序 = list_runs 的遍历序（升序）⇒ 清单按 run_id 升序，每条恰一次
        assert closed == sorted([first.run_id, second.run_id])
        assert len(set(closed)) == 2
        assert done.run_id not in closed
        # 汇总 INFO 文案逐字未变（关档逐字等价基线的一环）
        assert any("Closed 2 stale running snapshots as FAILED" in record.message for record in caplog.records)
        # 进程内只扫一次（_runs_stale_closed 去重）
        assert await engine.close_stale_runs_once() == []

    @pytest.mark.asyncio
    async def test_sweep_before_prune_keeps_the_snapshot_alive(self, tmp_path, monkeypatch) -> None:
        """全新 run 启动：先收尾再 prune——既陈旧又超保留期的 running 快照必须先拿到 FAILED（A84）。

        走 ``AgentLoop.run()`` 的真实启动路径（而不是手调两个 ``*_once``），否则本用例对
        ``init_new_run`` 的调用序不敏感。反序时这条快照会被 prune 按 mtime 静默删掉：既没有
        FAILED（统计里少一条被中断的 run），也不进续跑清单（清单只在收尾当场可判）。
        """
        monkeypatch.chdir(tmp_path)
        store = RunStore(base_dir=str(tmp_path / "runs"))
        # 同时满足两判据：updated_at 超空闲阈值（6h）、文件 mtime 超保留期（7d）
        seed_hours = 24 * 30
        ctx = _stale_ctx(idle_hours=seed_hours)
        await _seed(store, ctx)
        record = store._path(ctx.run_id)
        _age(record, hours=seed_hours)

        # 前提自检：把「双满足」变成可判事实，否则常量被改弱时本用例会静默失效
        # （mtime 判据走真实时钟——`RunStore.prune` 用 `time.time()` 算 cutoff；idle 判据走 `NOW`）。
        assert time.time() - record.stat().st_mtime > 7 * 86_400, "种子快照文件 mtime 必须超出保留期"
        idle = (NOW - datetime.fromisoformat(ctx.updated_at)).total_seconds() / 3600
        assert idle > 6.0, f"种子快照必须超出空闲阈值，实测 idle={idle}h"

        loop = AgentLoop(_StubProvider(), max_iterations=2)
        loop.engine.run_store = store
        loop.engine.run_retention_days = 7
        loop.engine.run_stale_idle_hours = 6.0

        # 包住底层收尾与 prune（容器 ``*_once`` 只是薄委托）：记下清单与调用序，不改行为
        order: list[str] = []
        swept: list[list[str]] = []
        prunes: list[int] = []
        real_sweep = store.close_stale_running
        real_prune = store.prune

        async def _sweep_spy(**kwargs) -> list[str]:
            closed = await real_sweep(**kwargs)
            order.append("sweep")
            swept.append(closed)
            return closed

        async def _prune_spy(**kwargs) -> int:
            removed = await real_prune(**kwargs)
            order.append("prune")
            prunes.append(removed)
            return removed

        monkeypatch.setattr(store, "close_stale_running", _sweep_spy)
        monkeypatch.setattr(store, "prune", _prune_spy)

        await loop.run("hi")
        await drain_startup_maintenance()  # 维护已后台化（方案 A）：先等它跑完再断言调用序

        # ① 收尾清单拿得到（反序时记录已被删 ⇒ 清单为空）
        assert swept and swept[0] == [ctx.run_id]
        # ② prune 仍在启动路径上、且排在收尾之后（删掉 prune 或换回旧序都会让这两条红）
        assert order[:2] == ["sweep", "prune"], order
        # ③ 本次启动里的 prune 没删它：写 FAILED 已刷新 mtime ⇒ 不在保留期外（返回 0 且文件在）
        assert prunes and prunes[0] == 0, prunes
        assert record.exists()
        snapshot = await store.load(ctx.run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.FAILED
        # ④ 再放一个保留期后，下一次 prune（新容器 = 新去重门，真扫）才回收它
        _age(record, hours=seed_hours)
        assert await EngineContainer(run_store=store, run_retention_days=7).prune_runs_once() == 1
        assert not record.exists()

    @pytest.mark.asyncio
    async def test_zero_threshold_disables_sweep(self, tmp_path) -> None:
        """run_stale_idle_hours <= 0 = 禁用收尾扫描（测试经 conftest env 全局关闭）。"""
        store = RunStore(base_dir=str(tmp_path / "runs"))
        ctx = _stale_ctx()
        await _seed(store, ctx)
        engine = EngineContainer(run_store=store, run_stale_idle_hours=0)

        assert await engine.close_stale_runs_once() == []
        snapshot = await store.load(ctx.run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.RUNNING  # 未被动过

    def test_default_threshold_is_six_hours(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # 断言「出厂默认」前先清掉该 env，免得开发机环境里的显式设置混进来（写法同 run 保留期那条用例）。
        monkeypatch.delenv("RUN_STALE_IDLE_HOURS", raising=False)
        reset_settings()

        assert get_settings().run_stale_idle_hours == 6.0

    def test_env_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("RUN_STALE_IDLE_HOURS", "12")
        reset_settings()

        assert get_settings().run_stale_idle_hours == 12.0

    @pytest.mark.asyncio
    async def test_failure_is_logged_and_swallowed(self, tmp_path, monkeypatch, caplog) -> None:
        async def _boom() -> list[str]:
            raise OSError("disk gone")

        store = RunStore(base_dir=str(tmp_path / "fresh"))
        engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
        monkeypatch.setattr(store, "close_stale_running", _boom)

        with caplog.at_level(logging.ERROR, logger="heagent.engine.container"):
            assert await engine.close_stale_runs_once() == []

        assert any("Stale running sweep failed" in record.message for record in caplog.records)

    @pytest.mark.asyncio
    async def test_loop_triggers_at_run_start(self, tmp_path, monkeypatch) -> None:
        """全新 run 启动时触发一次（resume 不触发）——与 prune_runs_once 同挂点。"""
        monkeypatch.chdir(tmp_path)
        loop = AgentLoop(_StubProvider(), max_iterations=3)
        calls: list[int] = []

        async def _spy() -> list[str]:
            calls.append(1)
            return []

        monkeypatch.setattr(loop.engine, "close_stale_runs_once", _spy)

        await loop.run("hi")
        await drain_startup_maintenance()  # 维护已后台化（方案 A）：先等任务跑完再断言

        assert len(calls) == 1


# ---- T-20261205-1 方案 A：mtime 粗筛 + 后台化不挡首响 ----


@pytest.mark.asyncio
async def test_mtime_prefilter_only_loads_candidates(tmp_path, monkeypatch) -> None:
    """粗筛：mtime 还在空闲窗口内的快照免 load；只有候选才进收尾（now=None 生产路径）。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    aged, fresh = _stale_ctx(), RunContext()
    await _seed(store, aged)
    await _seed(store, fresh)
    loads: list[str] = []
    real_load = store.load

    async def _load_spy(run_id: str):
        loads.append(run_id)
        return await real_load(run_id)

    monkeypatch.setattr(store, "load", _load_spy)
    assert await store.close_stale_running(max_idle_hours=6) == [aged.run_id]
    assert loads == [aged.run_id]  # 新鲜文件免 load（mtime 在窗口内），只有候选才反序列化


@pytest.mark.asyncio
async def test_startup_maintenance_does_not_block_first_response(tmp_path, monkeypatch) -> None:
    """后台化判据：sweep 被闸住时 engine run_started 照常发出 ⇒ 维护不在首响路径上。"""
    monkeypatch.chdir(tmp_path)
    store = RunStore(base_dir=str(tmp_path / "runs"))
    gate = asyncio.Event()
    real_sweep = store.close_stale_running

    async def _gated_sweep(**kwargs):
        await gate.wait()
        return await real_sweep(**kwargs)

    monkeypatch.setattr(store, "close_stale_running", _gated_sweep)
    loop = AgentLoop(_StubProvider(), max_iterations=2)
    loop.engine.run_store = store

    task = asyncio.create_task(loop.run("hi"))
    try:
        deadline = time.monotonic() + 5
        seen = False
        while time.monotonic() < deadline:
            if any(e.event_type == "run_started" for e in loop.engine.events.recent_events):
                seen = True
                break
            await asyncio.sleep(0.02)
        assert seen, "5s 内未见到 engine run_started"
        assert not gate.is_set(), "run_started 已发而 sweep 仍被闸着 ⇒ 维护不在首响路径上"
    finally:
        gate.set()
        await asyncio.wait_for(task, timeout=10)
        await drain_startup_maintenance()


@pytest.mark.asyncio
async def test_a_crashed_startup_maintenance_task_is_reported_not_swallowed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """维护任务炸了必须留一条 WARNING：它恒不被 await，没人取回异常就等于静默丢失。"""
    from heagent.agent import run_lifecycle

    async def _explode(_loop: AgentLoop) -> None:
        raise RuntimeError("maintenance exploded")

    monkeypatch.setattr(run_lifecycle, "_startup_maintenance", _explode)
    with caplog.at_level(logging.WARNING, logger="heagent.agent.run_lifecycle"):
        run_lifecycle._schedule_startup_maintenance(None)  # type: ignore[arg-type]
        await drain_startup_maintenance()

    assert not run_lifecycle._STARTUP_MAINTENANCE_TASKS
    reported = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING and "startup maintenance task failed" in r.getMessage()
    ]
    assert len(reported) == 1, caplog.text
    assert "maintenance exploded" in reported[0]
