"""``AutoResumeScanner`` + ``_schedule_auto_resume``：只吃 sweep 产出、档位语义、进程内单执行者。

判据来源：``docs/Goal-5/tickets/epic-80-crash-auto-resume``（R2 / R3 / R7 / R8 + INV-1/3/6）。

四条口径刻意如此：

- **候选集恒等于 sweep 返回值**（INV-3）：收尾后盘上已无 ``RUNNING``，二次扫盘只会得到空集；
  扫描器只认入参清单，``report.candidate_ids`` 原样回显。
- **``report`` 档零执行**（R8）：``loop_factory`` 一次都不许被调用。
- **``off`` 档零痕迹**（INV-1）：不构造扫描器、不打一行日志、不碰 ``loop`` 属性。
- **进程内单执行者**（R7/INV-6）：占位是同步的（占位与投递之间没有 await），且 ``run_id``
  命中优先于「本进程上限」判定 ⇒ 并发第二个实例拿到 ``already_attempted`` 而不是 ``max_per_process``。
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from heagent.agent import auto_resume as ar
from heagent.agent import run_lifecycle
from heagent.engine import EngineContainer
from heagent.engine.context import RunContext, RunStatus
from heagent.engine.store import RunStore
from heagent.pub.types import Message, Role, ToolCall


@pytest.fixture(autouse=True)
def _lock_dir_in_tmp(tmp_path: Any, monkeypatch: Any) -> None:
    """锁根钉到 tmp：真续跑按 run 落 ``auto_resume-<id>.lock`` 且刻意不删（``_claim_lock_path``），
    不隔离则每遍测试都往仓库 ``.heagent/`` 留孤儿锁。"""
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_DIR", tmp_path / "locks")


def _config(*, enabled: bool = True, mode: str = "report") -> SimpleNamespace:
    return SimpleNamespace(run_auto_resume_enabled=enabled, run_auto_resume_mode=mode)


def _stale_ctx(*, iteration: int = 2, idle_hours: float = 48.0) -> RunContext:
    """构造一个「最后活动于 idle_hours 小时前」的 running 上下文（真实时钟，不依赖夹具时点）。"""
    ctx = RunContext(iteration=iteration)
    ctx.updated_at = (datetime.now() - timedelta(hours=idle_hours)).isoformat(timespec="seconds")
    return ctx


async def _seed(store: RunStore, ctx: RunContext, messages: list[Message] | None = None) -> None:
    await store.start(ctx, prompt="p", system="s")
    await store.checkpoint(ctx, prompt="p", system="s", messages=list(messages or []), results=[])
    # sweep 的 mtime 粗筛（方案 A）以「mtime ≈ updated_at」为前提：回拨 updated_at 时同步老化 mtime。
    age = (datetime.now() - datetime.fromisoformat(ctx.updated_at)).total_seconds()
    stamp = time.time() - age
    os.utime(store._path(ctx.run_id), (stamp, stamp))


async def _swept_engine(tmp_path: Any, count: int = 2, *, in_flight: bool = False) -> tuple[EngineContainer, list[str]]:
    """用**真** sweep 收尾 ``count`` 条陈旧 running，返回 (container, 本次收尾清单)。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    messages = (
        [Message(role=Role.ASSISTANT, content="", tool_calls=[ToolCall(id="call-x", name="file_write", arguments={})])]
        if in_flight
        else [Message(role=Role.USER, content="hi")]
    )
    for _ in range(count):
        await _seed(store, _stale_ctx(), messages)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    return engine, await engine.close_stale_runs_once()


class _StubLoop:
    """``resume()`` 替身：只记账，不跑真循环。"""

    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    async def resume(self, run_id: str) -> str:
        self.calls.append(run_id)
        return "ok"


class _UntouchableLoop:
    """``off`` 档的 loop 替身：任何属性访问都算越界（连 ``_runtime`` 都不该被读）。"""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"off 档不得触碰 loop.{name}")


# ── INV-3：候选只来自 sweep 产出 ──


async def test_candidates_come_only_from_sweep_output(tmp_path: Any) -> None:
    """收尾后盘面无 RUNNING，仍是 sweep 清单里的那几条被当作候选（不二次扫盘）。"""
    engine, closed = await _swept_engine(tmp_path, 2)
    assert len(closed) == 2
    for run_id in closed:
        snapshot = await engine.run_store.load(run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.FAILED  # 盘上已无 RUNNING

    calls: list[str] = []
    scanner = ar.AutoResumeScanner(_config(mode="report"), engine, lambda: _StubLoop(calls))
    report = await scanner.scan_once(closed)

    assert report.candidate_ids == closed
    assert {c.run_id for c in report.resumable} == set(closed)
    assert report.executed == []
    assert calls == []  # report 档零执行


async def test_report_mode_lists_candidates_and_never_executes(tmp_path: Any) -> None:
    """``report`` 档：清单带 run_id + 重放起点 + 在途证据标注，``loop_factory`` 零调用。"""
    engine, closed = await _swept_engine(tmp_path, 1)
    built: list[int] = []

    def _factory() -> _StubLoop:
        built.append(1)
        return _StubLoop([])

    scanner = ar.AutoResumeScanner(_config(mode="report"), engine, _factory)
    report = await scanner.scan_once(closed)

    assert built == []
    entry = report.resumable[0]
    assert entry.run_id == closed[0]
    assert entry.resumed_from_iteration == 2  # 快照 iteration（最近轮边界）
    assert entry.in_flight_tool is False
    assert entry.reason == "ok"
    assert scanner.last_report == report


async def test_scan_once_is_idempotent(tmp_path: Any) -> None:
    """``scan_once`` 可重复调用且结果幂等（判定是纯函数的 + 读同一份已收尾快照）。"""
    engine, closed = await _swept_engine(tmp_path, 1)
    scanner = ar.AutoResumeScanner(_config(mode="report"), engine, lambda: _StubLoop([]))

    assert await scanner.scan_once(closed) == await scanner.scan_once(closed)


# ── R8 / INV-1：off 档与归一化 ──


def test_off_mode_builds_no_scanner_and_logs_nothing(monkeypatch: pytest.MonkeyPatch, caplog: Any) -> None:
    """``off`` 档：``_schedule_auto_resume`` 返 ``None``，零 scanner 构造、零日志行。"""
    built: list[int] = []

    def _explode(*_args: object, **_kwargs: object) -> Any:
        built.append(1)  # 计数而非只抛错：装配异常会被 _schedule_auto_resume 吞掉，靠抛错判不出
        raise AssertionError("off 档不得构造 AutoResumeScanner")

    monkeypatch.setattr(run_lifecycle, "AutoResumeScanner", _explode)

    with caplog.at_level(logging.DEBUG):
        task = run_lifecycle._schedule_auto_resume(["run-1"], mode="off", loop=_UntouchableLoop())

    assert task is None
    assert built == []
    assert [r for r in caplog.records if "auto_resume" in r.message or "auto-resume" in r.message] == []


def test_effective_mode_normalizes_disabled_to_off() -> None:
    """``enabled=False`` 时档位残留 ``resume`` 也一律按 ``off``（上游 80.2 的前向约束）。"""
    assert ar.effective_mode(_config(enabled=False, mode="resume")) == "off"
    assert ar.effective_mode(_config(enabled=False, mode="report")) == "off"
    assert ar.effective_mode(_config(enabled=True, mode="resume")) == "resume"
    assert ar.effective_mode(_config(enabled=True, mode="report")) == "report"
    assert ar.effective_mode(_config(enabled=True, mode="off")) == "off"
    # 认不出的输入一律 off（fail-closed）
    assert ar.effective_mode(_config(enabled=True, mode="bogus")) == "off"
    assert ar.effective_mode(SimpleNamespace()) == "off"


def test_disabled_switch_wins_over_resume_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """归一化 + 接线联动：``enabled=False + mode="resume"`` ⇒ 返 ``None`` 且 scanner 零构造。"""

    built: list[int] = []

    def _explode(*_args: object, **_kwargs: object) -> Any:
        built.append(1)
        raise AssertionError("enabled=False 时不得构造 AutoResumeScanner")

    monkeypatch.setattr(run_lifecycle, "AutoResumeScanner", _explode)
    mode = ar.effective_mode(_config(enabled=False, mode="resume"))

    assert mode == "off"
    assert run_lifecycle._schedule_auto_resume(["run-1"], mode=mode, loop=_UntouchableLoop()) is None
    assert built == []


# ── R7 / INV-6：进程内单执行者 + 1 次上限 ──


async def test_two_scanners_only_one_executes(tmp_path: Any) -> None:
    """两个扫描器并发同一个候选：只有一个真续跑，另一个 ``already_attempted``。"""
    engine, closed = await _swept_engine(tmp_path, 1)
    calls: list[str] = []
    factory = lambda: _StubLoop(calls)  # noqa: E731 —— 一处一用的极小替身

    # 两个扫描器给**不同** workspace_root：本用例验的是进程内「已占位」集合（``already_attempted``），
    # workspace 闸门（E81-S07）另有判据；同 root 会让败者先撞上闸门、把这条判据变成 ``workspace_busy``。
    first = ar.AutoResumeScanner(_config(mode="resume"), engine, factory, workspace_root=str(tmp_path / "ws-a"))
    second = ar.AutoResumeScanner(_config(mode="resume"), engine, factory, workspace_root=str(tmp_path / "ws-b"))
    task_a = first.submit(closed)
    task_b = second.submit(closed)
    assert task_a is not None
    assert task_b is not None
    reports = [await task_a, await task_b]

    executed = [r for r in reports if r.executed]
    assert len(executed) == 1
    assert executed[0].executed == closed
    other = next(r for r in reports if r is not executed[0])
    assert [c.reason for c in other.skipped] == [ar.REASON_ALREADY_ATTEMPTED]
    assert calls == closed
    assert ar.AUTO_RESUME_MAX_PER_PROCESS == 1
    assert ar.attempted_run_ids() == frozenset(closed)


async def test_process_budget_caps_resumes_at_one(tmp_path: Any) -> None:
    """两条可续候选：只续第一条，第二条 ``max_per_process``（1 次上限是常数、不设键）。"""
    engine, closed = await _swept_engine(tmp_path, 2)
    calls: list[str] = []
    scanner = ar.AutoResumeScanner(_config(mode="resume"), engine, lambda: _StubLoop(calls))

    task = scanner.submit(closed)

    assert task is not None
    report = await task
    assert report.executed == [closed[0]]
    assert [c.reason for c in report.skipped] == [ar.REASON_MAX_PER_PROCESS]
    assert calls == [closed[0]]
    assert ar.AUTO_RESUME_MAX_PER_PROCESS == len(ar.attempted_run_ids()) == 1


async def test_in_flight_tool_candidate_does_not_burn_the_budget(tmp_path: Any) -> None:
    """在途证据的候选在**占位前**就被判掉 ⇒ 不占用本进程那一次额度（R2 + R7 的交点）。"""
    engine, closed = await _swept_engine(tmp_path, 1, in_flight=True)
    calls: list[str] = []
    scanner = ar.AutoResumeScanner(_config(mode="resume"), engine, lambda: _StubLoop(calls))

    task = scanner.submit(closed)

    assert task is not None
    report = await task
    assert report.executed == []
    assert report.resumable == []
    assert [c.reason.split(":")[0] for c in report.skipped] == [ar.REASON_IN_FLIGHT_TOOL]
    assert calls == []
    assert ar.attempted_run_ids() == frozenset()  # 额度未被烧掉


async def test_report_mode_never_submits(tmp_path: Any) -> None:
    """``submit`` 是 ``resume`` 档独有入口：``report`` 档调它返 ``None``、不建 task。"""
    engine, closed = await _swept_engine(tmp_path, 1)
    scanner = ar.AutoResumeScanner(_config(mode="report"), engine, lambda: _StubLoop([]))

    assert scanner.submit(closed) is None
    assert ar.attempted_run_ids() == frozenset()


# ── 接线：sweep 清单 → 后台投递（不 await、不阻塞） ──


async def test_resume_mode_schedules_a_background_task(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """``_schedule_auto_resume`` 在 ``resume`` 档返回后台 task，await 后报告 ``executed``。"""
    engine, closed = await _swept_engine(tmp_path, 1)
    calls: list[str] = []
    monkeypatch.setattr(run_lifecycle, "clone_loop_for_resume", lambda _loop: _StubLoop(calls))
    loop = SimpleNamespace(_runtime=_config(mode="resume"), engine=engine)

    task = run_lifecycle._schedule_auto_resume(closed, mode="resume", loop=loop)

    assert task is not None
    assert task in run_lifecycle._AUTO_RESUME_TASKS  # 容器级持有引用防 GC
    report = await task
    assert report.executed == closed
    assert calls == closed
    await asyncio.sleep(0)  # done-callback 在任务结束后一个调度步才跑
    assert not run_lifecycle._AUTO_RESUME_TASKS  # 收尾自摘


async def test_report_mode_wiring_produces_a_report(tmp_path: Any) -> None:
    """``report`` 档接线同样后台投递，产出 ``AutoResumeReport`` 且零执行。"""
    engine, closed = await _swept_engine(tmp_path, 1)
    built: list[int] = []

    def _factory() -> _StubLoop:
        built.append(1)
        return _StubLoop([])

    loop = SimpleNamespace(_runtime=_config(mode="report"), engine=engine)
    task = run_lifecycle._schedule_auto_resume(closed, mode="report", loop=loop)

    assert task is not None
    report = await task
    assert report.candidate_ids == closed
    assert report.executed == []
    assert built == []


async def test_scheduling_failure_never_breaks_the_new_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """装配期抛错降级为「本批不续跑」：不 await、不外抛（新 run 的 run_started 不受影响）。"""

    def _boom(*_args: object, **_kwargs: object) -> Any:
        raise RuntimeError("scanner assembly broke")

    monkeypatch.setattr(run_lifecycle, "AutoResumeScanner", _boom)
    loop = SimpleNamespace(_runtime=_config(mode="resume"), engine=object())

    assert run_lifecycle._schedule_auto_resume(["run-1"], mode="resume", loop=loop) is None


class _StubProvider:
    """最小 provider 替身：一次回答即终局（不起工具轮）。"""

    async def send(self, messages: Any, *, tools: Any = None) -> Any:
        from heagent.pub.types import ProviderResponse, TokenUsage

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


async def test_off_mode_real_run_keeps_starting_the_new_run(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch, caplog: Any
) -> None:
    """INV-1 的端到端侧：真实 ``AgentLoop.run`` 走到「有 sweep 清单」分支也不改变任何行为。

    出厂默认（`enabled=False` / `mode=off`）下，清洗期清单被丢弃、当前新 run 照常 start 与
    收尾，且零 scanner 构造、零 ``run_auto_resume`` 日志。
    """
    from heagent.agent.loop import AgentLoop

    built: list[int] = []

    def _explode(*_args: object, **_kwargs: object) -> Any:
        built.append(1)
        raise AssertionError("off 档不得构造 AutoResumeScanner")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_lifecycle, "AutoResumeScanner", _explode)
    loop = AgentLoop(_StubProvider(), max_iterations=3)

    async def _fake_sweep() -> list[str]:
        return ["r-stale-1"]

    monkeypatch.setattr(loop.engine, "close_stale_runs_once", _fake_sweep)

    with caplog.at_level(logging.DEBUG):
        answer = await loop.run("hi")

    assert answer == "done"
    assert loop.last_run_context is not None  # 新 run 正常跑完并写下事后产物
    assert built == []  # 计数判据：装配异常会被吞掉，只靠抛错判不出「零构造」
    assert ar.attempted_run_ids() == frozenset()
    assert [r for r in caplog.records if "auto_resume" in r.message or "auto-resume" in r.message] == []


async def test_enabled_config_actually_reaches_the_scanner(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """接线的正面判据：`enabled=True / mode=report` 时 ``init_new_run`` 必须把 sweep 清单投给扫描器。

    上一例只证明「关档不构造」——把调用点写死 `mode="off"`、把 `if closed:` 改成 `if False:`，
    它仍会全绿。本例如实钉住「开关打开 ⇒ 清单真的流到扫描器」，且生效档位来自 ``loop._runtime``
    的归一化（`enabled=True` + `mode="report"` ⇒ `report`）。
    """
    from heagent.agent.loop import AgentLoop
    from heagent.config import get_settings, resolve_runtime_config

    seen: list[str] = []
    real = run_lifecycle.AutoResumeScanner

    def _spy(config: object, container: object, factory: object, **kwargs: object) -> Any:
        # ``**_kwargs``：装配点会带 ``workspace_root`` / ``requeue``（E81-S07 形态 B），
        # 替身按原样透传即可，别把新关键字当成「接线断了」。
        seen.append(ar.effective_mode(config))
        return real(config, container, factory, **kwargs)  # type: ignore[arg-type]

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_lifecycle, "AutoResumeScanner", _spy)
    loop = AgentLoop(
        _StubProvider(),
        max_iterations=3,
        runtime_config=resolve_runtime_config(
            get_settings(), run_auto_resume_enabled=True, run_auto_resume_mode="report"
        ),
    )

    async def _fake_sweep() -> list[str]:
        return ["r-missing"]  # 快照不存在 ⇒ scan_once 落 snapshot_missing，不产生日志噪声

    monkeypatch.setattr(loop.engine, "close_stale_runs_once", _fake_sweep)

    await loop.run("hi")
    await asyncio.sleep(0)  # 让 report 档的后台 task 跑到首次调度

    assert seen == ["report"]


# ── E80 三审落改：克隆面隔离（审批 / 会话）、档位单真源、日志有界 ──


def test_clone_isolates_approval_and_session() -> None:
    """续跑克隆：``engine`` 走浅投影（``approval_handler`` 不随迁）、``session`` 不随迁、其余共享。

    两条都是「后台续跑不得侵占前台」的具体化：共享 engine 会把 CLI 的交互式审批带进后台
    （抢 stdin，且审批提示里没有 run 标识），共享 session 会以 ``save(base=None)`` 整份覆写
    前台正在进行的会话。
    """
    from heagent.engine.approval import ConsoleApprovalHandler

    engine = EngineContainer()
    engine.approval_handler = ConsoleApprovalHandler(prompt_fn=lambda *_a: "n")
    template = SimpleNamespace(
        provider=object(),
        registry=object(),
        guard=object(),
        middlewares=[],
        max_iterations=7,
        skills=None,
        facts=None,
        profile=None,
        soul=None,
        session=object(),
        compressor=None,
        window_reset=None,
        cron_store=None,
        engine=engine,
        context_dir=None,
        # ``_runtime`` 传 None：``AgentLoop`` 会自己 resolve（真 ``ResolvedRuntimeConfig``），
        # 本用例只核克隆面，档位由配置默认值决定。
        _runtime=None,
        delegation_depth=2,
        subagent_announcer=None,
    )

    clone = ar.clone_loop_for_resume(template)

    assert clone.engine is not engine, "engine 必须是浅投影：直接共享会让后台续跑改到前台的审批面"
    assert clone.engine.approval_handler is None, "后台续跑不得继承交互式审批（APPROVAL_REQUIRED 走阻断路径）"
    assert engine.approval_handler is not None, "阳性对照：模板 loop 的 engine 不得被改写"
    assert clone.session is None, "后台续跑不得写会话文件（resume 的 save(base=None) 是整份覆写）"
    assert clone.engine.run_store is engine.run_store and clone.engine.policy is engine.policy
    assert clone.max_iterations == 7 and clone.delegation_depth == 2, "其余面仍随迁"


async def test_dispatch_follows_the_scanner_mode_not_the_argument(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """档位单真源：调用点误传 ``mode="report"`` 而配置是 ``resume`` ⇒ 仍必须真续跑。

    分派与日志都以 ``scanner.mode`` 为准，形参只服务「``off`` 档不碰 loop 任何属性」那次早退。
    旧实现按形参分派，这类不一致会退化成「静默不执行 + 零日志」。
    """
    engine, closed = await _swept_engine(tmp_path, 1)
    calls: list[str] = []
    monkeypatch.setattr(run_lifecycle, "clone_loop_for_resume", lambda _loop: _StubLoop(calls))
    loop = SimpleNamespace(_runtime=_config(mode="resume"), engine=engine)

    task = run_lifecycle._schedule_auto_resume(closed, mode="report", loop=loop)

    assert task is not None
    report = await task
    assert report.executed == closed, "配置为 resume 时必须走 submit（旧实现按形参走 scan_once）"
    assert calls == closed


def test_error_brief_is_bounded() -> None:
    """逐 run 失败行的异常原文**有界**（200 字符 + 截断标记），不把整段消息落进日志。"""
    brief = ar._exc_brief(RuntimeError("x" * 500))
    assert brief.startswith("RuntimeError: ")
    assert "truncated 500 chars" in brief
    assert len(brief) < 260
    assert ar._exc_brief(RuntimeError("short")) == "RuntimeError: short"


async def test_failure_before_the_run_loop_still_gets_the_prefix(tmp_path: Any) -> None:
    """``resume()`` 在进 ``run()`` 之前就抛错 ⇒ 仍补 R6 的 ``error`` 前缀并摘掉自动续跑标记。

    ``run_lifecycle.on_run_failed`` 只在**进了** ``run()`` 之后才有机会加前缀；``build_resume_state``
    抛错走的是没有 run 生命周期的分支（E80 三审镜头一 F1 的落改判据）。
    """
    engine, closed = await _swept_engine(tmp_path, 1)

    class _BoomLoop:
        """``resume()`` 直接抛错：模拟「进 run() 之前就失败」。"""

        async def resume(self, run_id: str) -> str:
            raise RuntimeError("build_resume_state blew up")

    scanner = ar.AutoResumeScanner(_config(mode="resume"), engine, _BoomLoop)
    task = scanner.submit(closed)

    assert task is not None
    report = await task
    assert report.executed == []
    assert [(c.run_id, c.reason) for c in report.skipped] == [(closed[0], ar.REASON_RESUME_FAILED)]
    snapshot = await engine.run_store.load(closed[0])
    assert snapshot is not None
    assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata, "失败后必须摘标记，否则人工 resume 会被误标"
    assert (snapshot.error or "").startswith(ar.AUTO_RESUME_ERROR_PREFIX), "R6 的 error 前缀必须在两条失败路径上都落地"


async def test_report_and_resume_modes_agree_on_a_traced_run(tmp_path: Any) -> None:
    """盘上留着自动续跑痕迹的已收尾快照：``report`` 与 ``resume`` 两档都判 ``already_resumed``。

    为什么必须有这条判据（E81 三审 F3）：两次判据一个信 sweep 清单、一个信盘面。少了扫描层那一道
    盘面过滤，「已被自动续跑、随后被杀、再被 sweep 收尾」的 run 会在 ``report`` 档被报成
    ``resumable``，而在 ``resume`` 档被锁内判成 ``already_resumed`` 跳过 ⇒ 两档结论相反，
    事后照 ``report`` 行去查「为什么没续」会一无所获。
    """
    engine, closed = await _swept_engine(tmp_path, 1)
    snapshot = await engine.run_store.load(closed[0])
    assert snapshot is not None
    snapshot.context.metadata[ar.AUTO_RESUME_METADATA_KEY] = True  # 「另一个进程续到一半被杀」的盘面
    await engine.run_store.save(snapshot)

    calls: list[str] = []
    report_scanner = ar.AutoResumeScanner(_config(mode="report"), engine, lambda: _StubLoop(calls))
    report = await report_scanner.scan_once(closed)
    assert report.resumable == []
    assert [(c.run_id, c.reason) for c in report.skipped] == [(closed[0], ar.REASON_ALREADY_RESUMED)]

    ar.reset_auto_resume_state()  # report 档不占位；这里只为让两档互不干扰
    resume_scanner = ar.AutoResumeScanner(_config(mode="resume"), engine, lambda: _StubLoop(calls))
    task = resume_scanner.submit(closed)
    assert task is not None
    executed = await task
    assert executed.executed == []
    assert [(c.run_id, c.reason) for c in executed.skipped] == [(closed[0], ar.REASON_ALREADY_RESUMED)]
    assert calls == []
