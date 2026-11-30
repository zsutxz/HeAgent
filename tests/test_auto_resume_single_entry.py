"""单次入口（``heagent run <prompt>``）不得把刚投递的续跑批次一起带走。

形态 B 把续跑清单的投递点放在 run 终结的 ``finally``，而**单次**入口那一轮结束就退出进程：
没有收尾那一步，刚 ``create_task`` 的批次会被进程收尾取消 ⇒ 续跑在单次入口永远不生效。

判据十五条（第 12 条的判据测试落在 ``tests/test_cli_http_lifecycle.py``）：

1. **等到了**：``_run_single`` 返回时，假批次已跑进循环体并走完（不是「发个信号就返回」）；
2. **没取消**：任务 ``cancelled() is False``（走 ``drain`` 会全部 cancelled，与这里反义）；
3. **失败路径同样等**：``loop.run`` 抛错时收尾仍在 ``finally`` 里跑到，且没有批次时是纯 no-op。
4. **先关服务再等**：先关闭内嵌 HTTP/WS listener（settle 可达分钟级，listener 多开一分钟就多
   一分钟「提交进来 → 退出时被连坐杀掉」的窗口），再 settle 等批次；且 close 的 drain 步骤在
   此关闭（False）——drain=取消、settle=等待，互斥，收尾责任归 settle。
5. **close 抛错仍 settle**：关服务那一步抛错也不许把 settle 跳过（否则刚投递的批次留成
   pending），且原异常照常向上传播。
6. **settle 被打断有兜底**：settle 被取消（二次 Ctrl+C 形态）时先走有界 drain 收走批次再原样
   上抛——批次不能裸奔到进程退出（那里是无界 teardown）。
7. **双抛不丢因**：close 与 settle 双抛时 settle 的异常上抛，close 的原错误落日志（显性失败）。
8. **报告面不拦收尾**：活动回顾/旁路发布抛错只记 WARNING，close+settle 照跑。
9. **在途有提示**：批次在途时 settle 前向 stderr 打一行（计数取 close 之后的真实快照），无批次不打。
10. **报告面两步各自兜**：活动回顾抛错不拖累 end_run（hub 不留死 run）。
11. **裸中断立即退出**：close 里的 KeyboardInterrupt/SystemExit 走有界 drain 后立即上抛，不陪 settle。
12. **二次 close 补收残滞**：首调 drain=False 后集合仍有任务时，二次 close 的早退分支补收（安全网）。
13. **提示失败不拦收尾**：announce 抛错（如 stderr 管道已关）只记 WARNING，settle 照跑。
14. **在途不换主因**：run 自身失败待传播时 close 失败只落日志，主因归属不动。
15. **settle 追新**：等待期间批次自身再投递的新续跑（快照之后派生）也被等到，不作废。

注入反证：删掉 ``_run_single`` 里的收尾 ⇒ 前两例转红；提前 close 挪回 with 退出（或
``drain_auto_resume`` 传 True）⇒ 第 4 例转红；把 try/finally 拆成顺序两步 ⇒ 第 5 例转红；
删掉兜底 ``except`` ⇒ 第 6 例转红。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import types
from typing import Any

import click
import pytest

from heagent.agent import run_lifecycle
from heagent.cli import interactive
from heagent.engine.observability import EventBus


class _FakeProvider:
    """只提供 ``get_metadata().model``（``_print_usage`` 已被打桩，其余字段用不到）。"""

    class _Meta:
        model = "stub-model"

    def get_metadata(self) -> _FakeProvider._Meta:
        return self._Meta()


class _FakeEngine:
    """``_run_single`` 只碰 ``engine.events``（进度订阅与收尾回基线）。"""

    def __init__(self) -> None:
        self.events = EventBus()


class _FakeLoop:
    """最小 loop 替身：``run`` 里按 ``_schedule_auto_resume`` 的形状登记一条「续跑批次」。"""

    def __init__(self, *, fail: bool = False, deliver: bool = True, delay: float = 0.01) -> None:
        self.engine = _FakeEngine()
        self.last_usage = None
        self.provider = _FakeProvider()
        self.finished: list[str] = []
        self.tasks: list[asyncio.Task[Any]] = []
        self._fail = fail
        self._deliver = deliver
        self._delay = delay

    async def run(self, prompt: str, *, system: str | None = None) -> str:
        del prompt, system
        if self._deliver:
            self._deliver_batch()
        if self._fail:
            raise RuntimeError("provider down")
        return "done"

    def _deliver_batch(self) -> None:
        """生产口径两步：进容器级集合 + 挂收尾 callback（与 ``_schedule_auto_resume`` 同形）。"""

        async def _batch() -> None:
            await asyncio.sleep(self._delay)
            self.finished.append("resumed")

        task = asyncio.create_task(_batch())
        run_lifecycle._AUTO_RESUME_TASKS.add(task)
        task.add_done_callback(run_lifecycle._on_auto_resume_done)
        self.tasks.append(task)


def _patch_seams(monkeypatch: pytest.MonkeyPatch, loop: _FakeLoop) -> None:
    """把 ``_run_single`` 的装配面全部换成替身：本文件只测收尾那一步。"""
    monkeypatch.setattr(interactive, "_prepare_engine", lambda **_kw: (loop.engine, None))
    monkeypatch.setattr(interactive, "_build_event_sink", lambda *_a, **_kw: None)
    monkeypatch.setattr(interactive, "_build_loop", lambda *_a, **_kw: (loop, None))
    monkeypatch.setattr(interactive, "show_tool_activity", lambda _loop: None)
    monkeypatch.setattr(interactive, "_print_usage", lambda *_a, **_kw: None)


async def _run_single(loop: _FakeLoop) -> None:
    """统一入口：关内嵌 HTTP/WS（本文件与监听面无关），provider 用替身。"""
    await interactive._run_single(  # type: ignore[arg-type]
        "hi", _FakeProvider(), None, 3, no_http=True, no_ws=True
    )


async def _cleanup(loop: _FakeLoop) -> None:
    """兜底：实现被注入破坏时批次会留在集合里，收尾免得污染后续用例。"""
    for task in loop.tasks:
        if not task.done():
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    await asyncio.sleep(0)
    run_lifecycle._AUTO_RESUME_TASKS.clear()


async def test_single_entry_waits_for_the_resume_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    """正常结束：``_run_single`` 返回时批次已跑完、没被取消、集合回空。"""
    loop = _FakeLoop()
    _patch_seams(monkeypatch, loop)
    try:
        await _run_single(loop)

        assert loop.finished == ["resumed"]  # 等到了（删掉 settle 那行 ⇒ 这里是空列表）
        assert [task.cancelled() for task in loop.tasks] == [False]  # 没取消
        assert not run_lifecycle._AUTO_RESUME_TASKS
    finally:
        await _cleanup(loop)


async def test_single_entry_waits_even_when_the_run_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """``loop.run`` 抛错：收尾在 ``finally`` 里，批次照样等（失败路径也投递，见 E81-S10 的 F 例）。"""
    loop = _FakeLoop(fail=True)
    _patch_seams(monkeypatch, loop)
    try:
        with pytest.raises(RuntimeError, match="provider down"):
            await _run_single(loop)

        assert loop.finished == ["resumed"]
        assert [task.cancelled() for task in loop.tasks] == [False]
        assert not run_lifecycle._AUTO_RESUME_TASKS
    finally:
        await _cleanup(loop)


async def test_single_entry_is_unchanged_when_nothing_was_delivered(monkeypatch: pytest.MonkeyPatch) -> None:
    """没有批次（off 档的常态）：收尾是纯 no-op，不建任何任务、状态机不变。"""
    loop = _FakeLoop(deliver=False)
    _patch_seams(monkeypatch, loop)
    before = set(asyncio.all_tasks())
    try:
        await _run_single(loop)

        assert set(asyncio.all_tasks()) == before
        assert not run_lifecycle._AUTO_RESUME_TASKS
    finally:
        await _cleanup(loop)


# ── 判据 4：先关服务再 settle（settle 窗口不再受理新 run / WS） ──


class _RecordingCM:
    """替身 async CM：记录 open / close(drain 旗标) / exit 次序（判据 4 的观察点）。"""

    def __init__(self, calls: list[str]) -> None:
        self._calls = calls

    async def __aenter__(self) -> Any:
        self._calls.append("open")

        async def _close(*, drain_auto_resume: bool = True) -> None:
            self._calls.append(f"close:drain={drain_auto_resume}")

        return types.SimpleNamespace(close=_close, cli_hub=None)

    async def __aexit__(self, *_exc: object) -> None:
        self._calls.append("exit")


def _recording_http_service(calls: list[str]) -> Any:
    """替身 ``build_http_service``：返回 :class:`_RecordingCM`（open/close/exit 次序可见）。"""

    def _build(*_a: object, **_kw: object) -> _RecordingCM:
        return _RecordingCM(calls)

    return _build


async def test_single_entry_closes_the_service_before_settling(monkeypatch: pytest.MonkeyPatch) -> None:
    """先关内嵌服务（不再受理新 run / WS），再 settle 等批次自然跑完；close 的 drain 关闭。

    两半缺一即红：提前 close 挪回 with 退出 ⇒ 顺序变成 settle 在前、settle 窗口仍在收新提交；
    ``drain_auto_resume`` 传 True（或漏传 False）⇒ 批次在 close 里被 drain 取消，``finished``
    变空、``cancelled()`` 翻真。
    """
    loop = _FakeLoop()
    _patch_seams(monkeypatch, loop)
    calls: list[str] = []
    real_settle = run_lifecycle.settle_auto_resume_tasks

    async def _spy_settle() -> int:
        calls.append("settle")
        return await real_settle()

    monkeypatch.setattr(run_lifecycle, "settle_auto_resume_tasks", _spy_settle)
    monkeypatch.setattr("heagent.cli.http.build_http_service", _recording_http_service(calls))
    try:
        await _run_single(loop)

        assert calls == ["open", "close:drain=False", "settle", "exit"], calls
        assert loop.finished == ["resumed"]  # 批次照样等到了
        assert [task.cancelled() for task in loop.tasks] == [False]
        assert not run_lifecycle._AUTO_RESUME_TASKS
    finally:
        await _cleanup(loop)


# ── 判据 5：close 抛错时 settle 仍要跑（try/finally，不留 pending 批次） ──


async def test_single_entry_settles_even_when_closing_the_service_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """close 抛错 ⇒ settle 仍在 ``finally`` 里跑到，且原异常如实向上传播。

    注入反证：把 ``try/finally`` 拆成顺序两步（直接 ``await http.close(...)`` 再 settle）⇒ 本例
    转红 —— close 的异常直接冲出 ``finally``，``finished`` 变空、``_AUTO_RESUME_TASKS`` 留残留。
    """
    loop = _FakeLoop()
    _patch_seams(monkeypatch, loop)
    calls: list[str] = []

    class _RaisingCloseCM(_RecordingCM):
        """close 抛 ``OSError``（模拟 listener 收尾失败），其余与判据 4 的替身同形。"""

        async def __aenter__(self) -> Any:
            self._calls.append("open")

            async def _close(*, drain_auto_resume: bool = True) -> None:
                self._calls.append(f"close:drain={drain_auto_resume}")
                raise OSError("listener teardown failed")

            return types.SimpleNamespace(close=_close, cli_hub=None)

    def _build(*_a: object, **_kw: object) -> _RaisingCloseCM:
        return _RaisingCloseCM(calls)

    monkeypatch.setattr("heagent.cli.http.build_http_service", _build)
    try:
        with pytest.raises(OSError, match="listener teardown failed"):
            await _run_single(loop)

        assert calls == ["open", "close:drain=False", "exit"], calls
        assert loop.finished == ["resumed"]  # 收尾没被 close 的异常跳过
        assert [task.cancelled() for task in loop.tasks] == [False]
        assert not run_lifecycle._AUTO_RESUME_TASKS
    finally:
        await _cleanup(loop)


# ── 判据 6：settle 被打断 ⇒ 兜底有界 drain ──


async def test_a_cancelled_settle_falls_back_to_the_bounded_drain(monkeypatch: pytest.MonkeyPatch) -> None:
    """settle 被取消（二次 Ctrl+C 形态）⇒ 原异常上抛、批次被兜底 drain 取消并收走。"""
    loop = _FakeLoop(delay=3600.0)
    _patch_seams(monkeypatch, loop)

    async def _interrupted_settle() -> int:
        raise asyncio.CancelledError

    monkeypatch.setattr(run_lifecycle, "settle_auto_resume_tasks", _interrupted_settle)
    with pytest.raises(asyncio.CancelledError):
        await _run_single(loop)

    assert [task.cancelled() for task in loop.tasks] == [True]  # 兜底 drain 真的取消并收走了
    assert not run_lifecycle._AUTO_RESUME_TASKS
    await _cleanup(loop)


# ── 判据 7：close 与 settle 双抛不丢因 ──


async def test_both_failures_surface_when_close_and_settle_both_raise(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """双抛：settle 的异常上抛，close 的原错误落 ERROR 日志（显性失败，不许静默替换）。"""
    caplog.set_level(logging.ERROR, logger="heagent.agent.run_lifecycle")
    loop = _FakeLoop(delay=3600.0)
    _patch_seams(monkeypatch, loop)
    calls: list[str] = []

    class _RaisingCloseCM(_RecordingCM):
        """close 抛 ``OSError``，其余与判据 4 的替身同形。"""

        async def __aenter__(self) -> Any:
            self._calls.append("open")

            async def _close(*, drain_auto_resume: bool = True) -> None:
                self._calls.append(f"close:drain={drain_auto_resume}")
                raise OSError("listener teardown failed")

            return types.SimpleNamespace(close=_close, cli_hub=None)

    async def _interrupted_settle() -> int:
        raise asyncio.CancelledError

    monkeypatch.setattr(run_lifecycle, "settle_auto_resume_tasks", _interrupted_settle)
    monkeypatch.setattr("heagent.cli.http.build_http_service", lambda *_a, **_kw: _RaisingCloseCM(calls))
    with pytest.raises(asyncio.CancelledError):
        await _run_single(loop)

    assert any("listener teardown failed" in record.getMessage() for record in caplog.records)
    assert [task.cancelled() for task in loop.tasks] == [True]  # 兜底 drain 仍收走批次
    assert not run_lifecycle._AUTO_RESUME_TASKS
    await _cleanup(loop)


# ── 判据 8：报告面失败不拦收尾 ──


async def test_a_failing_report_does_not_skip_the_exit_ritual(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """活动回顾抛错 ⇒ 只记 WARNING，close+settle 照跑，批次等到、``_run_single`` 正常返回。"""
    caplog.set_level(logging.WARNING, logger="heagent.cli.interactive")
    loop = _FakeLoop()
    _patch_seams(monkeypatch, loop)

    def _boom(_loop: object) -> None:
        raise RuntimeError("activity rendering exploded")

    monkeypatch.setattr(interactive, "show_tool_activity", _boom)
    try:
        await _run_single(loop)

        assert loop.finished == ["resumed"]
        assert [task.cancelled() for task in loop.tasks] == [False]
        assert any("run tail reporting failed" in record.getMessage() for record in caplog.records)
    finally:
        await _cleanup(loop)


# ── 判据 9：批次在途时 stderr 有提示 ──


async def test_the_exit_announces_pending_resume_tasks(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """批次在途 ⇒ settle 前向 stderr 打一行提示；无批次 ⇒ 不打。"""
    loop = _FakeLoop(delay=0.5)
    _patch_seams(monkeypatch, loop)
    try:
        await _run_single(loop)

        assert "[auto-resume] waiting for 1 background task" in capsys.readouterr().err
    finally:
        await _cleanup(loop)

    empty = _FakeLoop(deliver=False)
    _patch_seams(monkeypatch, empty)
    await _run_single(empty)

    assert "[auto-resume]" not in capsys.readouterr().err


# ── 判据 10：报告面两步各自兜，end_run 不被拖累 ──


async def test_end_run_still_fires_when_the_report_step_raises(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """活动回顾抛错 ⇒ end_run 仍发射（hub 不留死 run），第一步的 WARNING 照落。"""
    caplog.set_level(logging.WARNING, logger="heagent.cli.interactive")
    loop = _FakeLoop()
    _patch_seams(monkeypatch, loop)
    hub_calls: list[str] = []

    class _HubStubCM(_RecordingCM):
        """替身服务带可观测中枢：``end_run`` 记进 ``hub_calls``。"""

        async def __aenter__(self) -> Any:
            service = await super().__aenter__()
            service.cli_hub = types.SimpleNamespace(end_run=lambda: hub_calls.append("end_run"))
            return service

    def _boom(_loop: object) -> None:
        raise RuntimeError("activity rendering exploded")

    monkeypatch.setattr(interactive, "show_tool_activity", _boom)
    monkeypatch.setattr("heagent.cli.http.build_http_service", lambda *_a, **_kw: _HubStubCM([]))
    try:
        await _run_single(loop)

        assert hub_calls == ["end_run"]  # 第一步炸了，第二步照跑
        assert any("run tail reporting failed" in record.getMessage() for record in caplog.records)
        assert loop.finished == ["resumed"]
    finally:
        await _cleanup(loop)


# ── 判据 11：close 里的裸中断立即退出，不陪 settle ──


async def test_a_raw_interrupt_during_close_exits_immediately_with_a_bounded_drain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """close 抛裸 ``KeyboardInterrupt`` ⇒ 兜底有界 drain 收走批次后原样上抛，settle 不跑。"""
    loop = _FakeLoop()
    _patch_seams(monkeypatch, loop)
    settle_calls: list[str] = []
    real_settle = run_lifecycle.settle_auto_resume_tasks

    async def _spy_settle() -> int:
        settle_calls.append("settle")
        return await real_settle()

    monkeypatch.setattr(run_lifecycle, "settle_auto_resume_tasks", _spy_settle)

    class _KICloseCM(_RecordingCM):
        """close 抛 ``KeyboardInterrupt``，其余与判据 4 的替身同形。"""

        async def __aenter__(self) -> Any:
            self._calls.append("open")

            async def _close(*, drain_auto_resume: bool = True) -> None:
                self._calls.append(f"close:drain={drain_auto_resume}")
                raise KeyboardInterrupt

            return types.SimpleNamespace(close=_close, cli_hub=None)

    monkeypatch.setattr("heagent.cli.http.build_http_service", lambda *_a, **_kw: _KICloseCM([]))
    with pytest.raises(KeyboardInterrupt):
        await _run_single(loop)

    assert settle_calls == []  # 不陪分钟级 settle（延迟 Exception 的才推迟）
    assert [task.cancelled() for task in loop.tasks] == [True]  # 兜底 drain 收走批次
    assert not run_lifecycle._AUTO_RESUME_TASKS
    await _cleanup(loop)


# ── 判据 13：提示失败不拦收尾 ──


async def test_a_failing_announce_does_not_skip_the_settle(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """announce 抛错（stderr 管道已关形态）⇒ 只记 WARNING，settle 照跑，批次等到、未取消。"""
    caplog.set_level(logging.WARNING, logger="heagent.agent.run_lifecycle")
    loop = _FakeLoop(delay=0.3)
    _patch_seams(monkeypatch, loop)
    real_echo = click.echo

    def _echo(message: object = "", **_kw: object) -> None:
        if isinstance(message, str) and message.startswith("[auto-resume]"):
            raise BrokenPipeError("stderr pipe closed")
        real_echo(message, **_kw)  # type: ignore[arg-type]

    monkeypatch.setattr(click, "echo", _echo)
    try:
        await _run_single(loop)

        assert any("exit announce failed" in record.getMessage() for record in caplog.records)
        assert loop.finished == ["resumed"]
        assert [task.cancelled() for task in loop.tasks] == [False]
        assert not run_lifecycle._AUTO_RESUME_TASKS
    finally:
        await _cleanup(loop)


# ── 判据 14：在途不换主因 ──


async def test_the_run_failure_stays_primary_when_close_also_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """run 抛非 ERROR_FAMILIES 异常且 close 也抛错 ⇒ 主异常仍是 run 的，close 错误只落日志。"""
    caplog.set_level(logging.ERROR, logger="heagent.agent.run_lifecycle")
    loop = _FakeLoop(fail=True)
    _patch_seams(monkeypatch, loop)

    class _RaisingCloseCM(_RecordingCM):
        """close 抛 ``OSError``，其余与判据 4 的替身同形。"""

        async def __aenter__(self) -> Any:
            self._calls.append("open")

            async def _close(*, drain_auto_resume: bool = True) -> None:
                self._calls.append(f"close:drain={drain_auto_resume}")
                raise OSError("listener teardown failed")

            return types.SimpleNamespace(close=_close, cli_hub=None)

    monkeypatch.setattr("heagent.cli.http.build_http_service", lambda *_a, **_kw: _RaisingCloseCM([]))
    with pytest.raises(RuntimeError, match="provider down"):
        await _run_single(loop)

    assert any("listener teardown failed" in record.getMessage() for record in caplog.records)
    assert loop.finished == ["resumed"]  # settle 照常等完批次
    await _cleanup(loop)


# ── 判据 15：settle 追新（快照之后派生的批次不作废） ──


async def test_settle_waits_for_batches_spawned_during_the_wait() -> None:
    """批次 A 收尾时再投递 B ⇒ settle 等到 B 也跑完才返回（快照后派生的不作废）。

    注入反证：settle 改回单轮快照 ⇒ 返回 1、B 留在集合里（退出路径会取消它，正是要防的作废形态）。
    """
    finished: list[str] = []
    spawned: list[asyncio.Task[Any]] = []

    async def _batch(name: str) -> None:
        await asyncio.sleep(0.02)
        finished.append(name)

    async def _spawner() -> None:
        await asyncio.sleep(0.01)
        task_b = asyncio.create_task(_batch("b"))
        run_lifecycle._AUTO_RESUME_TASKS.add(task_b)
        task_b.add_done_callback(run_lifecycle._on_auto_resume_done)
        spawned.append(task_b)

    task_a = asyncio.create_task(_spawner())
    run_lifecycle._AUTO_RESUME_TASKS.add(task_a)
    task_a.add_done_callback(run_lifecycle._on_auto_resume_done)
    try:
        waited = await run_lifecycle.settle_auto_resume_tasks()

        assert waited == 2  # 快照一代 + 追到的新一代
        assert finished == ["b"]
        assert spawned and spawned[0].cancelled() is False
        assert not run_lifecycle._AUTO_RESUME_TASKS
    finally:
        for task in spawned:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        await asyncio.sleep(0)
