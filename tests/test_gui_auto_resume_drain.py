"""GUI 退出路径 drain 后台续跑任务（E81-S11 / R4，台账 A82② 的第三个进程入口）。

`heagent gui`（Textual TUI）与 CLI 一样经 `init_new_run` → `_schedule_auto_resume` 投递后台续跑任务，
却既不经过 `EmbeddedHttpService.close()` 也不经过 `_serve_web`（E81-S05 的两个调用点）⇒ 退出时不 drain
的话，任务随事件循环关闭被硬杀在 `resume()` 中途。注意「下一进程会再续一遍同一 run」**不成立**：
`sweep` 只收 `RUNNING` 快照，而留下的标记 / 重放起点会让后续判据落 `already_resumed`（E81 三审 F4）。
钩子挂在 `HeAgentApp.action_quit()`（主路径）+ `on_unmount()`
（兜底），两条都调用同一个模块级 `_drain_auto_resume_tasks()`，幂等由
`run_lifecycle.drain_auto_resume_tasks` 自身保证。

四条判据：

1. `action_quit()` 里有 `await` 的 drain：永不结束的假续跑任务 ⇒ 退出动作返回时任务已 cancelled、
   `_AUTO_RESUME_TASKS` 清空，且 GC 后不再产生 `Task was destroyed but it is pending` /
   `coroutine … was never awaited` 告警。
2. 无任务时 `action_quit()` 立即返回（不阻塞退出）、`heagent.gui.app` / `run_lifecycle` 两个 logger
   都不产日志（幂等 = off 档零行为变化）。
3. **钩子实证**：只调 `App.exit()`（不经 `action_quit`）时 drain 仍发生，且确实由 `on_unmount` 发起
   —— 用 spy 数调用次数，避免把「别处顺手 drain 了」误当成钩子生效。
4. fail-safe：drain 抛错时退出流程仍走完（`action_quit()` 正常返回、`return_code == 0`），只留
   WARNING，不把「正常退出」变成「退出时报错」。

全部用例按 `tests/test_gui_goal.py` 口径 `pytest.importorskip("textual")`：CI 只装 `.[dev]` 时跳过。
任务登记按生产口径（`_AUTO_RESUME_TASKS.add` + `_on_auto_resume_done`，见
`run_lifecycle._schedule_auto_resume`），不直接塞裸 set —— 否则 drain 里「结束瞬间集合被 callback
改写」这条真实约束就被绕过了。
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import logging
import time
import warnings
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("textual")

from heagent.agent import run_lifecycle

if TYPE_CHECKING:
    from heagent.gui.app import HeAgentApp

GUI_LOGGER = "heagent.gui.app"
LIFECYCLE_LOGGER = "heagent.agent.run_lifecycle"
DRAIN_FAILED = "auto-resume drain at GUI exit failed"


# ── 装配与夹具 ─────────────────────────────────────────


def _make_app() -> HeAgentApp:
    """构造最小可跑的 HeAgentApp（与 `tests/test_gui_goal.py::_make_app` 同口径）。"""
    from heagent.gui.app import HeAgentApp
    from heagent.gui.bridge import AgentBridge
    from heagent.gui.state import GuiState

    state = GuiState()
    bridge = AgentBridge(loop=None, state=state)  # type: ignore[arg-type]
    return HeAgentApp(
        bridge,
        state,
        loop=SimpleNamespace(provider=object(), engine=object()),  # type: ignore[arg-type]
    )


async def _forever() -> None:
    """永不结束的假续跑任务：只有取消能让它退出（模拟卡在 provider 调用里的 ``resume()``）。"""
    await asyncio.sleep(3600)


def _register() -> asyncio.Task[Any]:
    """按生产口径登记假任务：进容器级集合 + 挂收尾 callback，返回任务本体。"""
    task = asyncio.create_task(_forever())
    run_lifecycle._AUTO_RESUME_TASKS.add(task)
    task.add_done_callback(run_lifecycle._on_auto_resume_done)
    return task


async def _cleanup(tasks: list[asyncio.Task[Any]]) -> None:
    """清场：把自己注册的任务从容器级集合摘掉并等它真结束（否则污染同批其它用例）。"""
    for task in list(tasks):
        run_lifecycle._AUTO_RESUME_TASKS.discard(task)
        if not task.done():
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    tasks.clear()


# ── 判据 1：action_quit 里 drain 到终态，不留 pending 告警 ──


async def test_action_quit_drains_background_resume_tasks(caplog: pytest.LogCaptureFixture) -> None:
    """注册永不结束的假任务后 `action_quit()` ⇒ 任务 cancelled、集合清空、GC 无 pending 告警。"""
    caplog.set_level(logging.ERROR, logger="asyncio")
    caplog.set_level(logging.DEBUG, logger=GUI_LOGGER)
    app = _make_app()
    tasks: list[asyncio.Task[Any]] = []
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            async with app.run_test() as pilot:
                await pilot.pause()
                tasks.append(_register())
                await pilot.pause()

                await pilot.app.action_quit()

                # drain 在 action_quit 内部就被 await 完了：退出动作返回的瞬间任务已到终态。
                assert tasks[0].cancelled()
                assert not run_lifecycle._AUTO_RESUME_TASKS

            # 丢掉本地强引用再收垃圾：还有 PENDING 任务的话，``Task.__del__`` 此刻就会喊出来。
            tasks.clear()
            gc.collect()

        never_awaited = [str(w.message) for w in caught if "was never awaited" in str(w.message)]
        assert never_awaited == []
        destroyed = [record.getMessage() for record in caplog.records if "destroyed" in record.getMessage().lower()]
        assert destroyed == []
    finally:
        await _cleanup(tasks)


# ── 判据 2：无任务时立即返回且完全静默（幂等 / off 档零行为变化） ──


async def test_quit_without_tasks_returns_immediately_and_silently(caplog: pytest.LogCaptureFixture) -> None:
    """集合已空 ⇒ 退出动作不等待、不产日志、集合仍空（重复调用同样如此）。"""
    caplog.set_level(logging.DEBUG)
    app = _make_app()
    assert not run_lifecycle._AUTO_RESUME_TASKS

    async with app.run_test() as pilot:
        await pilot.pause()
        started = time.perf_counter()
        await pilot.app.action_quit()
        elapsed = time.perf_counter() - started

    assert elapsed < 0.5, f"无任务时退出动作等了 {elapsed:.3f}s（drain 应是纯 no-op）"
    assert not run_lifecycle._AUTO_RESUME_TASKS
    # off 档 / 已 drain 过：两个 logger 一条都不该有（尤其不能出现「drain 了 0 条」这类噪声行）。
    noisy = [
        record.getMessage()
        for record in caplog.records
        if record.name in {GUI_LOGGER, LIFECYCLE_LOGGER} and "auto-resume" in record.getMessage()
    ]
    assert noisy == []


# ── 判据 3：钩子实证（不经 action_quit 的退出路径仍被 on_unmount 兜住） ──


async def test_exit_without_action_quit_still_drains(monkeypatch: pytest.MonkeyPatch) -> None:
    """只调 `App.exit()` ⇒ 退出块结束时任务仍被 drain，且 drain 确实由 `on_unmount` 发起。"""
    import heagent.gui.app as gui_app

    calls: list[str] = []
    original = gui_app._drain_auto_resume_tasks

    async def _spy() -> int:
        calls.append("drain")
        return await original()

    monkeypatch.setattr(gui_app, "_drain_auto_resume_tasks", _spy)

    app = _make_app()
    tasks: list[asyncio.Task[Any]] = []
    try:
        async with app.run_test() as pilot:
            await pilot.pause()
            tasks.append(_register())
            await pilot.pause()

            pilot.app.exit()  # 刻意不走 action_quit
            await pilot.pause()

        # `_shutdown()` 已 await 过 `Unmount` 事件 ⇒ 兜底钩子跑完，任务到终态。
        assert tasks[0].cancelled()
        assert not run_lifecycle._AUTO_RESUME_TASKS
        # 恰好一次：action_quit 没被调用过，只可能是 on_unmount 发起的。
        assert calls == ["drain"]
    finally:
        await _cleanup(tasks)


# ── 判据 4：drain 抛错不阻断退出（fail-safe 只留 WARNING） ──


async def test_drain_failure_does_not_block_exit(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """drain 抛 `RuntimeError` ⇒ 退出动作照常完成、`return_code == 0`，只留 WARNING。

    ``heagent.agent.run_lifecycle.drain_auto_resume_tasks`` 是**延迟导入**的，所以桩打在模块属性上
    （模块级 `from … import` 会把名字绑死在导入时刻，那样的桩压根看不见）。
    """
    caplog.set_level(logging.WARNING, logger=GUI_LOGGER)

    async def _boom() -> int:
        raise RuntimeError("drain exploded")

    monkeypatch.setattr(run_lifecycle, "drain_auto_resume_tasks", _boom)
    app = _make_app()

    async with app.run_test() as pilot:
        await pilot.pause()
        before = len(caplog.records)

        await pilot.app.action_quit()  # 不抛 = 退出流程没被 drain 的异常拖住

        during = [record.getMessage() for record in caplog.records[before:] if DRAIN_FAILED in record.getMessage()]
        assert len(during) == 1, during
        assert "RuntimeError" in during[0] and "drain exploded" in during[0]

    # 退出真走完了（异常没有冒到 Textual 的收尾路径上）。
    assert app.return_code == 0
    total = [record.getMessage() for record in caplog.records if DRAIN_FAILED in record.getMessage()]
    # on_unmount 兜底会再 drain 一次；桩每次都抛 ⇒ 全程最多两条（退出动作那条 + 兜底那条）。
    assert 1 <= len(total) <= 2, total
