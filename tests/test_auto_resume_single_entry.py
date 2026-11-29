"""单次入口（``heagent run <prompt>``）不得把刚投递的续跑批次一起带走（A86）。

形态 B 把续跑清单的投递点放在 run 终结的 ``finally``，而**单次**入口那一轮结束就退出进程：
没有收尾那一步，刚 ``create_task`` 的批次会被进程收尾取消 ⇒ 续跑在单次入口永远不生效。

判据三条：

1. **等到了**：``_run_single`` 返回时，假批次已跑进循环体并走完（不是「发个信号就返回」）；
2. **没取消**：任务 ``cancelled() is False``（走 ``drain`` 会全部 cancelled，与这里反义）；
3. **失败路径同样等**：``loop.run`` 抛错时收尾仍在 ``finally`` 里跑到，且没有批次时是纯 no-op。

注入反证：删掉 ``_run_single`` 里那行 ``await settle_auto_resume_tasks()`` ⇒ 前两例转红。
"""

from __future__ import annotations

import asyncio
from typing import Any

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

    def __init__(self, *, fail: bool = False, deliver: bool = True) -> None:
        self.engine = _FakeEngine()
        self.last_usage = None
        self.provider = _FakeProvider()
        self.finished: list[str] = []
        self.tasks: list[asyncio.Task[Any]] = []
        self._fail = fail
        self._deliver = deliver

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
            await asyncio.sleep(0.01)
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
