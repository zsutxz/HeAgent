"""自动续跑的可见性与失败回落（E80-S04 / R4 / R6 + AD-80-7 / INV-1 / INV-7）。

三处可见性**只走既有通道**（AD-80-7）：``run_started.details["trigger"]="auto"``
（与既有 ``resume: True`` 并存）、``RunContext.metadata["resumed_from_iteration"]``、
一条 ``run_auto_resume`` WARNING。不新增 ``RunEventKind``、不给 ``RunStatus`` 加值、
不改 ``SCHEMA_VERSION``、不复用 ``run_resumed``（那是暂停/恢复，语义不同）。

四条口径刻意如此：

- **标记写在盘上再 resume**：``build_resume_state`` 载入的是磁盘快照，其 ``context`` 原样成为
  ``_ResumeState.run_context`` ⇒ metadata 随行即三处可见性成立，不必改 ``resume_runtime``。
- **失败前缀唯一落点** ``run_lifecycle.on_run_failed``：默认关档 / 手工 run / 手工 resume 的
  ``error`` 逐字不变（INV-1），判据依据是快照 metadata 标记而非此刻的配置档位。
- **一次上限、失败即止**（INV-7）：``resume()`` 只调一次、占位保留、再来一次是
  ``already_attempted``，不重试。
- **判定器异常不外抛**：单 run 级降级成 ``judge_error``，当前新 run 的 ``run_started`` 照发
  （架构「不打断全新 run」）。

``report`` 档走不到上面任何一处（它不跑 ``resume``），故 S10 给它补**一条** ``mode=report``
清单 WARNING 作唯一可见性出口（R8）：空清单不产日志、在途证据随 ``skipped`` 的
``in_flight_tool:<call_id>`` 落盘。判据在文件末尾的 R8 段。
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from heagent.agent import auto_resume as ar
from heagent.agent import run_lifecycle
from heagent.agent.loop import AgentLoop
from heagent.engine import EngineContainer, RunStatus
from heagent.engine.context import RunContext
from heagent.engine.store import RunStore
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage, ToolCall


# ── 替身与夹具 ──


@pytest.fixture(autouse=True)
def _lock_dir_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """锁根钉到 tmp：真续跑按 run 落 ``auto_resume-<id>.lock`` 且刻意不删，不隔离则留孤儿锁进仓库。"""
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_DIR", tmp_path / "locks")


def _config(*, enabled: bool = True, mode: str = "resume") -> SimpleNamespace:
    return SimpleNamespace(run_auto_resume_enabled=enabled, run_auto_resume_mode=mode)


class _StubProvider:
    """最小 provider 替身：一次回答即终局（不起工具轮）。"""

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


class _FailingProvider(_StubProvider):
    """续跑段 provider 抛错 ⇒ 续跑自身失败（R6 的失败面）。"""

    async def send(self, messages: Any, *, tools: Any = None) -> Any:
        raise RuntimeError("provider exploded")


def _stale_ctx(
    *, iteration: int = 2, metadata: dict[str, Any] | None = None, status: RunStatus | None = None
) -> RunContext:
    """构造一个「最后活动于 48 小时前」的上下文（真时钟，不依赖夹具时点）。"""
    ctx = RunContext(iteration=iteration, metadata=dict(metadata or {}))
    ctx.updated_at = (datetime.now() - timedelta(hours=48)).isoformat(timespec="seconds")
    if status is not None:
        ctx.mark_terminal(status)
    return ctx


async def _seed(store: RunStore, ctx: RunContext) -> str:
    """写一份带一条消息的快照，返回 ``run_id``。"""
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


async def _swept_engine(
    tmp_path: Path, *, iteration: int = 2, metadata: dict[str, Any] | None = None
) -> tuple[EngineContainer, list[str]]:
    """用**真** sweep 收尾一条陈旧 running，返回 ``(container, 本次收尾清单)``。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    await _seed(store, _stale_ctx(iteration=iteration, metadata=metadata))
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    return engine, await engine.close_stale_runs_once()


def _started_events(engine: EngineContainer, run_id: str) -> list[Any]:
    return [e for e in engine.events.recent_events if e.event_type == "run_started" and e.run_id == run_id]


def _auto_resume_warnings(caplog: Any) -> list[logging.LogRecord]:
    """``run_auto_resume`` 的全部 WARNING 行：``resume`` 档 = 逐 run 公告 + 收尾汇总各一条，
    ``report`` 档 = 清单一条，失败侧另有 ``reason=…`` 行。**``candidates=`` 是汇总行/清单行的判别特征**
    （逐 run 公告从不带该字段）。"""
    return [r for r in caplog.records if r.levelno == logging.WARNING and r.getMessage().startswith("run_auto_resume")]


async def _run_auto_resume(
    tmp_path: Path, caplog: Any = None, *, iteration: int = 2
) -> tuple[EngineContainer, Any, str]:
    """端到端跑一次自动续跑（真 AgentLoop + 真 sweep + 真 resume 路径）。"""
    engine, closed = await _swept_engine(tmp_path, iteration=iteration)
    assert len(closed) == 1
    run_id = closed[0]
    loop = AgentLoop(_StubProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10)
    scanner = ar.AutoResumeScanner(_config(), engine, lambda: ar.clone_loop_for_resume(loop))
    if caplog is None:
        task = scanner.submit(closed)
    else:
        with caplog.at_level(logging.WARNING):
            task = scanner.submit(closed)
    assert task is not None
    report = await task
    assert report.executed == closed  # 前提：这一条真的被续跑了
    return engine, report, run_id


# ── R4：三处可见性 ──


@pytest.mark.asyncio
async def test_run_started_carries_the_auto_trigger(tmp_path: Path) -> None:
    """① ``run_started.details`` 带 ``trigger="auto"``，且既有 ``resume: True`` 并存。"""
    engine, _report, run_id = await _run_auto_resume(tmp_path)

    started = _started_events(engine, run_id)
    assert started, "续跑段必须发 run_started（既有通道，不新增事件类型）"
    assert started[-1].details["trigger"] == ar.AUTO_RESUME_TRIGGER == "auto"
    assert started[-1].details["resume"] is True  # 既有键不被 trigger 取代
    assert "stream" in started[-1].details  # 载荷其余字段逐字保留


@pytest.mark.asyncio
async def test_resumed_from_iteration_lands_in_metadata(tmp_path: Path) -> None:
    """② ``RunContext.metadata["resumed_from_iteration"]`` = 判定给的轮边界（最近轮），

    且「本次是自动续跑」标记在终态落盘前已被摘掉 —— 它只在本次尝试在途期间存在，否则失败的
    自动尝试会把之后的人工 ``resume()`` 也染成 ``trigger="auto"``（见下一条用例）。
    """
    engine, _report, run_id = await _run_auto_resume(tmp_path, iteration=5)

    snapshot = await engine.run_store.load(run_id)
    assert snapshot is not None
    assert snapshot.context.metadata[ar.RESUMED_FROM_ITERATION_KEY] == 5
    assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata
    assert snapshot.context.status is RunStatus.COMPLETED  # 续跑自己跑完了


@pytest.mark.asyncio
async def test_one_auto_resume_warning_per_resume(tmp_path: Path, caplog: Any) -> None:
    """③ 逐 run 公告**恰一条**（含 run_id / 重放起点 / 生效档位），汇总行**恰一条**。

    两条行同档但职责不同，别合并成 ``>= 1``：公告说「这一条正在被续跑」，汇总说「整批续了谁、
    拒了谁」（``candidates=`` 是汇总行的判别特征，公告行从不带该字段）。
    """
    _engine, _report, run_id = await _run_auto_resume(tmp_path, caplog, iteration=3)

    lines = [r.getMessage() for r in _auto_resume_warnings(caplog)]
    notices = [line for line in lines if "candidates=" not in line]
    summaries = [line for line in lines if "candidates=" in line]
    assert len(notices) == 1, lines
    assert len(summaries) == 1, lines
    assert f"run_id={run_id}" in notices[0]
    assert "resumed_from_iteration=3" in notices[0]
    assert "mode=resume" in notices[0]
    assert "mode=resume" in summaries[0]
    assert "candidates=1" in summaries[0]
    assert f"executed=[{run_id}@3]" in summaries[0], summaries[0]
    assert "skipped=[]" in summaries[0], summaries[0]


@pytest.mark.asyncio
async def test_manual_resume_carries_no_trigger(tmp_path: Path) -> None:
    """手工 ``resume()``（没有自动标记）不带 ``trigger``：两路径在事件流与日志里可区分。

    这是「加 trigger」的反脆弱侧 —— 把 ``trigger`` 无条件写进 ``resume_details`` 会立刻变红。
    """
    engine, closed = await _swept_engine(tmp_path)
    loop = AgentLoop(_StubProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10)

    assert await loop.resume(closed[0]) == "done"

    started = _started_events(engine, closed[0])
    assert started and started[-1].details["resume"] is True
    assert "trigger" not in started[-1].details


# ── R6：失败前缀、一次上限、不重试 ──


@pytest.mark.asyncio
async def test_failed_auto_resume_prefixes_error_and_is_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """续跑自身失败：终态 FAILED + ``error`` 前缀 + 只调 1 次 + 占位保留（INV-7）。"""
    engine, closed = await _swept_engine(tmp_path)
    run_id = closed[0]
    loop = AgentLoop(_FailingProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10)

    calls: list[str] = []
    original = AgentLoop.resume

    async def _counting(self: AgentLoop, target: str) -> str:
        calls.append(target)
        return await original(self, target)

    monkeypatch.setattr(AgentLoop, "resume", _counting)
    scanner = ar.AutoResumeScanner(_config(), engine, lambda: ar.clone_loop_for_resume(loop))

    task = scanner.submit(closed)
    assert task is not None
    report = await task

    # 失败即止：不重试、不 discard 占位
    assert calls == [run_id]
    assert report.executed == []
    assert [c.reason for c in report.skipped] == [ar.REASON_RESUME_FAILED]
    assert ar.attempted_run_ids() == frozenset({run_id})

    # 终态与错误前缀（唯一落点 on_run_failed）
    snapshot = await engine.run_store.load(run_id)
    assert snapshot is not None
    assert snapshot.context.status is RunStatus.FAILED
    error = snapshot.error or ""
    assert error.startswith(ar.AUTO_RESUME_ERROR_PREFIX), error
    assert "provider exploded" in error
    failed = [e for e in engine.events.recent_events if e.event_type == "run_failed" and e.run_id == run_id]
    assert failed and str(failed[-1].details["error"]).startswith("auto-resume attempted:")

    # 同进程再来一次：不重试、投递次数仍为 1。
    # 具体 reason 是 ``already_resumed`` 而不是 ``already_attempted``：失败善后摘掉了
    # ``auto_resume`` 标记但**保留** ``resumed_from_iteration``（对事后人工 resume 是有效线索），
    # 扫描层的盘面过滤因此先于「进程内已占位」命中 —— 与 ``judge_closed_auto_resume`` 同口径
    # （两档对同一条 run 的结论不得相反，E81 三审 F3）。
    again = scanner.submit(closed)
    assert again is not None
    again_report = await again
    assert again_report.executed == []
    assert [c.reason for c in again_report.skipped] == [ar.REASON_ALREADY_RESUMED]
    assert calls == [run_id]


# ── R6：取代 / 取消两条旁路 ──


@pytest.mark.asyncio
async def test_superseded_run_not_resumed(tmp_path: Path) -> None:
    """被新 run 取代（``metadata["superseded_by"]``）：不续跑，``reason`` 点名取代者。

    ``superseded_by`` 只是**否决信号**（INV-3）：候选仍只来自 sweep 清单，写入侧不在本 entry。
    """
    engine, closed = await _swept_engine(tmp_path, metadata={"superseded_by": "r-newer"})
    run_id = closed[0]
    built: list[int] = []

    def _factory() -> Any:
        built.append(1)
        raise AssertionError("被取代的 run 不得续跑")

    scanner = ar.AutoResumeScanner(_config(), engine, _factory)
    task = scanner.submit(closed)
    assert task is not None
    report = await task

    assert report.executed == []
    assert [c.run_id for c in report.skipped] == [run_id]
    assert report.skipped[0].reason == f"{ar.REASON_SUPERSEDED}:r-newer"
    assert built == []  # loop 都没造
    snapshot = await engine.run_store.load(run_id)
    assert snapshot is not None and snapshot.context.status is RunStatus.FAILED  # 仍是 sweep 写的 FAILED


@pytest.mark.asyncio
async def test_cancelled_run_not_resumed(tmp_path: Path) -> None:
    """``metadata["cancelled"]`` 为真的 run 不续跑，``reason == "cancelled"``。"""
    engine, closed = await _swept_engine(tmp_path, metadata={"cancelled": True})
    built: list[int] = []

    def _factory() -> Any:
        built.append(1)
        raise AssertionError("已取消的 run 不得续跑")

    scanner = ar.AutoResumeScanner(_config(), engine, _factory)
    task = scanner.submit(closed)
    assert task is not None
    report = await task

    assert report.executed == []
    assert [c.reason for c in report.skipped] == [ar.REASON_CANCELLED]
    assert built == []


# ── 架构「不打断全新 run」：判定器异常按 run 级降级 ──


@pytest.mark.asyncio
async def test_judge_error_degrades_to_a_skip_and_keeps_the_new_run_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: Any
) -> None:
    """判定器抛错 ⇒ ``reason=judge_error``、不外抛，且当前新 run 照常 started 并跑完。

    走**真接线**（``init_new_run`` → ``_schedule_auto_resume``），任务引用用 ``submit`` 的
    替身抓取，避免靠 sleep 轮询判「后台跑完了没有」。
    """
    from heagent.config import get_settings, resolve_runtime_config

    monkeypatch.chdir(tmp_path)
    engine = EngineContainer(run_store=RunStore(base_dir=str(tmp_path / "runs")))
    stale_id = await _seed(engine.run_store, _stale_ctx(status=RunStatus.FAILED))

    def _boom(*_args: object, **_kwargs: object) -> Any:
        raise RuntimeError("judge blew up")

    monkeypatch.setattr(ar, "judge_auto_resume", _boom)
    tasks: list[asyncio.Task[Any]] = []
    real_submit = run_lifecycle.AutoResumeScanner.submit

    def _submit(self: Any, candidate_ids: Any) -> Any:
        task = real_submit(self, candidate_ids)
        if task is not None:
            tasks.append(task)
        return task

    monkeypatch.setattr(run_lifecycle.AutoResumeScanner, "submit", _submit)
    loop = AgentLoop(
        _StubProvider(),
        engine=engine,
        context_dir=str(tmp_path),
        max_iterations=10,
        runtime_config=resolve_runtime_config(
            get_settings(), run_auto_resume_enabled=True, run_auto_resume_mode="resume"
        ),
    )

    async def _fake_sweep() -> list[str]:
        return [stale_id]

    monkeypatch.setattr(loop.engine, "close_stale_runs_once", _fake_sweep)

    with caplog.at_level(logging.WARNING):
        answer = await loop.run("hi")

    # 当前新 run 一切照旧
    assert answer == "done"
    assert loop.last_run_context is not None
    new_run_id = loop.last_run_context.run_id
    started = _started_events(engine, new_run_id)
    assert started, "判定器抛错不得吞掉当前新 run 的 run_started"
    assert "trigger" not in started[-1].details

    # 单 run 级降级：一条 judge_error 记录 + 一条 WARNING，零执行
    assert len(tasks) == 1
    report = await tasks[0]
    assert report.executed == []
    assert [(c.run_id, c.reason) for c in report.skipped] == [(stale_id, ar.REASON_JUDGE_ERROR)]
    assert any(ar.REASON_JUDGE_ERROR in r.getMessage() for r in caplog.records)
    assert ar.attempted_run_ids() == frozenset()  # 判不出的候选不烧额度


# ── INV-1：默认关档逐字不变 ──


@pytest.mark.asyncio
async def test_off_mode_leaves_no_visibility_marks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: Any
) -> None:
    """``enabled=False``（档位键残留 ``resume``）：无 ``trigger`` 键、``error`` 无前缀、零日志。"""
    from heagent.config import get_settings, resolve_runtime_config

    monkeypatch.chdir(tmp_path)
    loop = AgentLoop(
        _FailingProvider(),
        max_iterations=10,
        runtime_config=resolve_runtime_config(
            get_settings(), run_auto_resume_enabled=False, run_auto_resume_mode="resume"
        ),
    )

    with caplog.at_level(logging.WARNING), pytest.raises(RuntimeError, match="provider exploded"):
        await loop.run("hi")

    assert loop.last_run_context is not None
    started = _started_events(loop.engine, loop.last_run_context.run_id)
    assert started and "trigger" not in started[-1].details
    failed = [e for e in loop.engine.events.recent_events if e.event_type == "run_failed"]
    assert failed and str(failed[-1].details["error"]).startswith("provider exploded")  # 无前缀
    assert _auto_resume_warnings(caplog) == []
    assert ar.attempted_run_ids() == frozenset()


# ── R8：``report`` 档的清单日志（该档唯一可见性出口） ──


def _exploding_factory() -> Any:
    """``report`` 档的 ``loop_factory`` 替身：被调用即判据失败（该档恒定零构造）。"""
    raise AssertionError("report 档不得构造 AgentLoop")


@pytest.mark.asyncio
async def test_report_mode_logs_one_candidate_list_line(tmp_path: Path, caplog: Any) -> None:
    """``report`` 档产出清单后打**恰一条** WARNING，字段齐到可替代快照取证。

    这条行是 E80-S07 真机承兑的判据来源（``grep run_auto_resume`` 命中即可读出可续清单 + 重放
    起点 + 拒绝原因），所以字段逐项钉住：``mode`` / ``candidates=<n>`` / ``<run_id>@<iteration>``
    / ``skipped=[<run_id>:<reason>]``。删掉该 ``logger.warning`` 调用即本用例变红。
    """
    engine, closed = await _swept_engine(tmp_path, iteration=4)
    resumable_id = closed[0]
    scanner = ar.AutoResumeScanner(_config(mode="report"), engine, _exploding_factory)

    with caplog.at_level(logging.WARNING):
        report = await scanner.scan_once([resumable_id, "r-missing"])

    # 前提：一条可续（真 sweep 收尾的快照）、一条缺快照 ⇒ 两栏各一条
    assert report.executed == []  # report 档零执行
    assert [c.run_id for c in report.resumable] == [resumable_id]
    assert [c.reason for c in report.skipped] == [ar.REASON_SNAPSHOT_MISSING]

    warnings = _auto_resume_warnings(caplog)
    assert len(warnings) == 1, [r.getMessage() for r in warnings]
    assert warnings[0].levelno == logging.WARNING
    line = warnings[0].getMessage()
    assert line.startswith("run_auto_resume "), line
    assert "mode=report" in line
    assert "candidates=2" in line
    entry = report.resumable[0]
    assert f"resumable=[{resumable_id}@4]" in line, line  # 钉字面值，不是拿 report 自己的渲染值自证
    assert entry.resumed_from_iteration == 4
    assert "skipped=[r-missing:snapshot_missing]" in line
    assert ar.REASON_SNAPSHOT_MISSING in line  # 用既有 reason 常量，不新造词


@pytest.mark.asyncio
async def test_report_mode_logs_even_when_every_candidate_is_skipped(tmp_path: Path, caplog: Any) -> None:
    """非空清单**全被拒**时照样记一条:被拒本身就是 ``report`` 档要报的结论。

    「有可续才记」会让「扫了 3 条、0 条可续」这个最需要看到的结论静默消失。
    """
    engine, _closed = await _swept_engine(tmp_path)
    scanner = ar.AutoResumeScanner(_config(mode="report"), engine, _exploding_factory)

    with caplog.at_level(logging.WARNING):
        report = await scanner.scan_once(["r-missing-1", "r-missing-2"])

    assert report.resumable == []
    warnings = _auto_resume_warnings(caplog)
    assert len(warnings) == 1, [r.getMessage() for r in warnings]
    line = warnings[0].getMessage()
    assert "candidates=2" in line
    assert "resumable=[]" in line
    assert "skipped=[r-missing-1:snapshot_missing r-missing-2:snapshot_missing]" in line


@pytest.mark.asyncio
async def test_report_mode_empty_candidate_list_logs_nothing(tmp_path: Path, caplog: Any) -> None:
    """空清单（sweep 什么也没收尾）⇒ 零日志：稳态不该在 ``logs/`` 里刷行。

    与上两条合起来才钉住边界「``candidates`` 非空才记」—— 只看非空侧会把「无条件记」当成
    正确实现，之后真机日志被稳态空清单淹掉也没人察觉。
    """
    engine, _closed = await _swept_engine(tmp_path)
    scanner = ar.AutoResumeScanner(_config(mode="report"), engine, _exploding_factory)

    with caplog.at_level(logging.DEBUG):  # 放宽到 DEBUG：任何级别都不该有本模块的行
        report = await scanner.scan_once([])

    assert report.candidate_ids == []
    assert report.resumable == report.skipped == report.executed == []
    assert [r.getMessage() for r in caplog.records if r.getMessage().startswith("run_auto_resume")] == []


# ── R8 对称侧：``resume`` 档收尾的汇总行（台账 A83①） ──


def _in_flight_messages(call_id: str) -> list[Message]:
    """assistant 发了工具调用却没有对应 ``role=tool`` 结果 ⇒ 「崩溃停在工具执行中」。"""
    return [
        Message(role=Role.USER, content="hi"),
        Message(role=Role.ASSISTANT, content="", tool_calls=[ToolCall(id=call_id, name="file_write", arguments={})]),
    ]


@pytest.mark.asyncio
async def test_resume_mode_logs_one_summary_of_resumed_and_rejected(tmp_path: Path, caplog: Any) -> None:
    """``resume`` 档收尾打**恰一条**汇总行：续了谁、拒了谁、每条为什么。

    没有这一行的旧形态里，被 ``in_flight_tool`` / ``cancelled`` / ``superseded_by`` 挡下的候选
    **一条日志都不留**（逐 run 那三处只覆盖「真进了续跑」的路径）⇒ 事后无法回答「扫到 4 条、
    为什么只续了 1 条」。故本用例同时钉四件事：恰一条、``candidates=4``、三个 ``reason`` 各在、
    ``executed=[<run_id>@<iter>]`` 指向真续跑的那条。删掉 ``_resume_all`` 收尾那条
    ``logger.warning`` 调用即变红。

    四条候选全部来自**真 sweep**（都是 48h 陈旧的 running）—— 候选集不旁路 INV-3。
    """
    store = RunStore(base_dir=str(tmp_path / "runs"))
    resumable_id = await _seed(store, _stale_ctx(iteration=4))
    superseded_id = await _seed(store, _stale_ctx(metadata={"superseded_by": "r-newer"}))
    cancelled_id = await _seed(store, _stale_ctx(metadata={"cancelled": True}))
    in_flight_ctx = _stale_ctx()
    await store.start(in_flight_ctx, prompt="p", system="s")
    in_flight_id = in_flight_ctx.run_id
    await store.checkpoint(
        in_flight_ctx,
        prompt="p",
        system="s",
        messages=_in_flight_messages("call-1"),
        results=[],
    )
    # Plan A pre-filter premise: age file mtime to match updated_at (same as _seed helper).
    _age = (datetime.now() - datetime.fromisoformat(in_flight_ctx.updated_at)).total_seconds()
    _stamp = time.time() - _age
    os.utime(store._path(in_flight_ctx.run_id), (_stamp, _stamp))

    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    closed = await engine.close_stale_runs_once()
    assert sorted(closed) == sorted([resumable_id, superseded_id, cancelled_id, in_flight_id])

    loop = AgentLoop(_StubProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10)
    scanner = ar.AutoResumeScanner(_config(), engine, lambda: ar.clone_loop_for_resume(loop))
    with caplog.at_level(logging.WARNING):
        task = scanner.submit(closed)
    assert task is not None
    report = await task

    # 前提：只有一条真被续跑，另三条全部落进 skipped（三种不同 reason）
    assert report.executed == [resumable_id]
    assert {c.reason for c in report.skipped} == {
        f"{ar.REASON_SUPERSEDED}:r-newer",
        ar.REASON_CANCELLED,
        f"{ar.REASON_IN_FLIGHT_TOOL}:call-1",
    }

    lines = [r.getMessage() for r in _auto_resume_warnings(caplog)]
    summaries = [line for line in lines if "candidates=" in line]
    assert len(summaries) == 1, lines
    line = summaries[0]
    assert line.startswith("run_auto_resume "), line
    assert "mode=resume" in line
    assert "candidates=4" in line
    # 三栏各逐项钉字面值（不拿 report 自己的渲染值自证）
    assert f"executed=[{resumable_id}@4]" in line, line
    assert f"{superseded_id}:{ar.REASON_SUPERSEDED}:r-newer" in line, line
    assert f"{cancelled_id}:{ar.REASON_CANCELLED}" in line, line
    assert f"{in_flight_id}:{ar.REASON_IN_FLIGHT_TOOL}:call-1" in line, line
    # 逐 run 公告只有真续跑那一条（汇总行不替代它，也不复制它）
    notices = [ln for ln in lines if "candidates=" not in ln]
    assert len(notices) == 1, lines
    assert f"run_id={resumable_id}" in notices[0]


@pytest.mark.asyncio
async def test_resume_mode_logs_summary_even_when_every_candidate_is_skipped(tmp_path: Path, caplog: Any) -> None:
    """整批**全被拒**也必须产一条汇总（``executed=[]``）——与 ``report`` 档同名用例对称。

    为什么这条不能省：把收尾条件写成 ``if report.executed:`` 时，本用例是**唯一**会转红的守卫
    （另两例都恰好有一条真续跑）。丢掉它，「扫到 3 条、一条都没续」这种最该被看见的批次在
    ``logs/`` 里恒无痕迹 —— 恰是 A83① 要消除的形态。
    """
    store = RunStore(base_dir=str(tmp_path / "runs"))
    superseded_id = await _seed(store, _stale_ctx(metadata={"superseded_by": "r-newer"}))
    cancelled_id = await _seed(store, _stale_ctx(metadata={"cancelled": True}))
    in_flight_ctx = _stale_ctx()
    await store.start(in_flight_ctx, prompt="p", system="s")
    in_flight_id = in_flight_ctx.run_id
    await store.checkpoint(
        in_flight_ctx,
        prompt="p",
        system="s",
        messages=_in_flight_messages("call-9"),
        results=[],
    )
    # Plan A pre-filter premise: age file mtime to match updated_at (same as _seed helper).
    _age = (datetime.now() - datetime.fromisoformat(in_flight_ctx.updated_at)).total_seconds()
    _stamp = time.time() - _age
    os.utime(store._path(in_flight_ctx.run_id), (_stamp, _stamp))

    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    closed = await engine.close_stale_runs_once()
    assert sorted(closed) == sorted([superseded_id, cancelled_id, in_flight_id])

    loop = AgentLoop(_StubProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10)
    scanner = ar.AutoResumeScanner(_config(), engine, lambda: ar.clone_loop_for_resume(loop))
    with caplog.at_level(logging.WARNING):
        task = scanner.submit(closed)
    assert task is not None
    report = await task

    assert report.executed == []
    assert {c.reason for c in report.skipped} == {
        f"{ar.REASON_SUPERSEDED}:r-newer",
        ar.REASON_CANCELLED,
        f"{ar.REASON_IN_FLIGHT_TOOL}:call-9",
    }

    lines = [r.getMessage() for r in _auto_resume_warnings(caplog)]
    summaries = [ln for ln in lines if "candidates=" in ln]
    assert len(summaries) == 1, lines
    line = summaries[0]
    assert "mode=resume" in line
    assert "candidates=3" in line
    assert "executed=[]" in line, line
    for snippet in (
        f"{superseded_id}:{ar.REASON_SUPERSEDED}:r-newer",
        f"{cancelled_id}:{ar.REASON_CANCELLED}",
        f"{in_flight_id}:{ar.REASON_IN_FLIGHT_TOOL}:call-9",
    ):
        assert snippet in line, line
    # 一条都没续 ⇒ 逐 run 公告一条也没有（汇总行不得替代它）
    assert [ln for ln in lines if "candidates=" not in ln] == []


# ── 标记的生命周期与「不改坏 sweep 快照」判据 ──


@pytest.mark.asyncio
async def test_auto_attempt_failure_does_not_poison_a_later_manual_resume(tmp_path: Path) -> None:
    """自动续跑失败后，人工 ``resume()`` 同一个 run **不得**被染成 ``trigger="auto"``。

    标记若留在盘上快照里（``build_resume_state`` 每次原样复用 ``context``），最可能的运维动作
    ——「自动续跑失败了，我手工再补一次」—— 会在事件流与日志里被读成又一次自动续跑。
    """
    engine, closed = await _swept_engine(tmp_path)
    run_id = closed[0]

    failing = AgentLoop(_FailingProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10)
    task = ar.AutoResumeScanner(_config(), engine, lambda: ar.clone_loop_for_resume(failing)).submit(closed)
    assert task is not None
    failed_report = await task  # 失败被扫描器吞成一条 skipped（不向调用方外抛）
    assert [c.reason for c in failed_report.skipped] == [ar.REASON_RESUME_FAILED]
    assert failed_report.executed == []

    # 同一个 run 换一个能跑通的 provider 手工续
    manual = AgentLoop(_StubProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10)
    assert await manual.resume(run_id) == "done"

    started = _started_events(engine, run_id)
    assert started and started[-1].details["resume"] is True
    assert "trigger" not in started[-1].details, "人工续跑被误标成自动续跑（标记未随终态清理）"


@pytest.mark.asyncio
async def test_manual_resume_failure_has_no_prefix(tmp_path: Path) -> None:
    """手工 ``resume()`` 自己失败时 ``error`` 逐字不变（只有自动路径加前缀）。"""
    engine, closed = await _swept_engine(tmp_path)
    loop = AgentLoop(_FailingProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10)

    with pytest.raises(RuntimeError, match="provider exploded"):
        await loop.resume(closed[0])

    snapshot = await engine.run_store.load(closed[0])
    assert snapshot is not None
    assert snapshot.error == "provider exploded", snapshot.error


@pytest.mark.asyncio
async def test_marking_keeps_the_sweep_snapshot_evidence(tmp_path: Path) -> None:
    """写标记只能动两条 metadata：``save`` 而非 ``checkpoint``（后者会清掉收尾证据）。

    sweep 写下的 ``error="interrupted: stale running snapshot …"`` 是「这条 run 为什么被收尾」的
    唯一盘上证据，``updated_at`` 是时长口径的来源；``checkpoint`` 会把 ``error`` 写 None 并顺手
    删心跳 —— 一旦有人把 ``save`` 换成 ``checkpoint``，本用例立刻变红。
    """
    engine, closed = await _swept_engine(tmp_path)
    run_id = closed[0]
    before = await engine.run_store.load(run_id)
    assert before is not None
    assert before.error is not None and before.error.startswith("interrupted:")
    assert engine.run_store._heartbeat_path(run_id).exists() is False

    scanner = ar.AutoResumeScanner(_config(), engine, lambda: None)  # type: ignore[arg-type,return-value]
    verdict = ar.judge_auto_resume(before, before.messages, superseded_by=None)
    await scanner._mark_auto_resume(run_id, verdict)

    after = await engine.run_store.load(run_id)
    assert after is not None
    dumped_before, dumped_after = before.model_dump(), after.model_dump()
    metadata_before = dumped_before["context"].pop("metadata")
    metadata_after = dumped_after["context"].pop("metadata")
    assert dumped_before == dumped_after, "写标记不得改动快照其余任何字段"
    assert metadata_after == {
        **metadata_before,
        ar.AUTO_RESUME_METADATA_KEY: True,
        ar.RESUMED_FROM_ITERATION_KEY: verdict.resumed_from_iteration,
    }
    assert after.error is not None and after.error.startswith("interrupted:")
    assert engine.run_store._heartbeat_path(run_id).exists() is False


# ── R3 形态②：续跑不拥有会话文件（A80 / E81-S08） ──


@pytest.mark.asyncio
async def test_auto_resume_owns_no_session_file(tmp_path: Path) -> None:
    """自动续跑**不写**会话文件：克隆不随迁 ``session``，真续跑后会话目录仍为空。

    两层的分工要说准，别把「取证」当「第二道牙」：

    1. **本用例的牙** = ``clone_loop_for_resume`` 的 ``session=None``（刻意对称破缺：模板 loop 有
       会话、克隆没有）。搬成 ``session=loop.session`` 时，后台续跑会在前台 run 正在写的会话上
       动手 —— 前台那轮对话有被写掉的风险，这条断言当场转红。
    2. **结构性兜底的取证** = 真续跑后会话目录仍为空。这一层**不独立成立**：入口屏蔽
       （``run_lifecycle.mask_session_id_on_resume``）保证 ``persist_and_cache`` 拿不到
       ``session_id``，所以即便克隆随迁了会话也不会真写盘 —— 要造出写盘必须同时撤掉屏蔽。
       保留它的意义是给「续跑不拥有会话文件」这句话留一条端到端观测，而不是当第二道闸。
    """
    from heagent.context.session import SessionStore

    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    engine, closed = await _swept_engine(tmp_path)
    loop = AgentLoop(
        _StubProvider(),
        engine=engine,
        context_dir=str(tmp_path),
        session=SessionStore(base_dir=str(sessions_dir)),
        max_iterations=10,
    )

    cloned = ar.clone_loop_for_resume(loop)
    assert loop.session is not None  # 前提：模板 loop 真有会话可写
    assert cloned.session is None, "克隆随迁了 session：后台续跑会写掉前台正在进行的会话"

    scanner = ar.AutoResumeScanner(_config(), engine, lambda: ar.clone_loop_for_resume(loop))
    task = scanner.submit(closed)
    assert task is not None
    report = await task

    assert report.executed == closed  # 前提：这一条真的被续跑了
    assert list(sessions_dir.glob("*.json")) == [], "续跑写了会话文件（R3 形态②：续跑不拥有会话文件）"
