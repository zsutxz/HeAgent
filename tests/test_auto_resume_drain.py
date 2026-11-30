"""后台续跑批次收尾的两面判据：``drain``（退出前取消，有界）与 ``settle``（单次入口等自然跑完，不取消）。

drain 三条：

1. 全部取消并收尾：``cancel()`` 只是请求取消，必须断言到任务真结束、集合真空，GC 才不会再产
   ``Task was destroyed but it is pending`` / ``never awaited`` 告警。
2. 有界：忽略取消的假任务至多等 ``timeout`` 秒，返回未完成数并留 WARNING。
3. 无任务时纯 no-op 幂等：返回 0、不建 task、不产日志。

settle 三条（与 drain 反义）：

4. 等到自然完成：任务真跑到结尾（不是「发个信号就返回」）、一个没被取消、集合回空。
5. 已结束任务不计数；集合空时纯 no-op 幂等。
6. 批次失败只由 done callback 记账，settle 照常返回，不打断退出。

任务登记走生产口径两步（进 ``_AUTO_RESUME_TASKS`` + 挂 ``_on_auto_resume_done``），不塞裸 set。
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import logging
import warnings
from typing import TYPE_CHECKING, Any

from heagent.agent import run_lifecycle

if TYPE_CHECKING:
    import pytest

LOGGER = "heagent.agent.run_lifecycle"


async def _forever() -> None:
    """永不结束的假续跑任务：只有取消能让它退出（模拟卡在 provider 调用里的 ``resume()``）。"""
    await asyncio.sleep(3600)


def _register(task: asyncio.Task[Any]) -> asyncio.Task[Any]:
    """按生产口径登记假任务：进容器级集合 + 挂收尾 callback。"""
    run_lifecycle._AUTO_RESUME_TASKS.add(task)
    task.add_done_callback(run_lifecycle._on_auto_resume_done)
    return task


# ── 判据 1：全部取消并收尾，不留 pending 告警 ──


async def test_drain_cancels_and_awaits_every_background_task(caplog: pytest.LogCaptureFixture) -> None:
    """三个永不结束的假任务 ⇒ ``drain`` 返回时全部 cancelled、集合清空、GC 无 pending 告警。"""
    caplog.set_level(logging.ERROR, logger="asyncio")
    tasks = [_register(asyncio.create_task(_forever())) for _ in range(3)]

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")

        unfinished = await run_lifecycle.drain_auto_resume_tasks()

        # 有界收尾：等到了终态，不是「发了 cancel 就走」。
        assert unfinished == 0
        assert [task.cancelled() for task in tasks] == [True, True, True]
        assert not run_lifecycle._AUTO_RESUME_TASKS

        # 丢掉本地强引用再收垃圾：还有 PENDING 任务的话，``Task.__del__`` 此刻就会喊出来。
        tasks.clear()
        gc.collect()

    never_awaited = [str(w.message) for w in caught if "was never awaited" in str(w.message)]
    assert never_awaited == []
    destroyed = [record.getMessage() for record in caplog.records if "destroyed" in record.getMessage().lower()]
    assert destroyed == []


# ── 判据 2：有界（忽略取消的任务不会被无限等待） ──


async def test_drain_is_bounded_when_a_task_ignores_cancellation(caplog: pytest.LogCaptureFixture) -> None:
    """假任务吞掉 ``CancelledError`` ⇒ ``drain(timeout=0.05)`` 返回 1 并留一条 WARNING。"""
    caplog.set_level(logging.WARNING, logger=LOGGER)
    started = asyncio.Event()
    release = asyncio.Event()

    async def _stubborn() -> None:
        started.set()
        while not release.is_set():
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                continue  # 模拟卡在不可取消的 await 里：取消请求被吞掉

    task = _register(asyncio.create_task(_stubborn()))
    # 先让假任务真的跑进循环体再取消：取消尚未启动的协程会让它一行都不执行，
    # 「忽略取消」的分支根本没跑到，用例退化成恒真。
    await started.wait()
    try:
        unfinished = await run_lifecycle.drain_auto_resume_tasks(timeout=0.05)

        assert unfinished == 1
        assert not task.done()  # 有界：不再等它，也不假装修好
        assert list(run_lifecycle._AUTO_RESUME_TASKS) == [task]  # 仍归它自己的 callback 收尾
        lines = [record.getMessage() for record in caplog.records if "auto-resume drain" in record.getMessage()]
        assert len(lines) == 1, lines
        assert "unfinished=1" in lines[0]
        assert "0.05" in lines[0]
    finally:
        release.set()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)  # 让 done callback 跑完（集合回到空）
    assert not run_lifecycle._AUTO_RESUME_TASKS


# ── 判据 3：无任务时是纯 no-op（含 off 档） ──


async def test_drain_without_tasks_creates_nothing_and_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    """集合已空 ⇒ 返回 0、不创建任何 task、不打任何日志；重复调用同样返回 0。"""
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    before = set(asyncio.all_tasks())

    assert not run_lifecycle._AUTO_RESUME_TASKS
    assert await run_lifecycle.drain_auto_resume_tasks() == 0
    assert await run_lifecycle.drain_auto_resume_tasks() == 0

    assert set(asyncio.all_tasks()) == before  # 没新造任务（连收尾协程都没有）
    assert [record.getMessage() for record in caplog.records if record.name == LOGGER] == []


# ── 判据 4–6：settle 等自然完成、**不取消**（单次入口） ──


async def test_settle_waits_for_tasks_without_cancelling_them() -> None:
    """两个会自然结束的假任务 ⇒ ``settle`` 返回 2：都跑到了结尾、一个都没被取消、集合回空。

    这条对 ``drain`` 是**反义判据**：同一批任务走 ``drain`` 会全部 ``cancelled`` ⇒ 单次入口的续跑
    全作废。故断言里既查「等到了」也查「没取消」。
    """
    finished: list[str] = []

    async def _quick(name: str) -> None:
        await asyncio.sleep(0.01)
        finished.append(name)

    tasks = [_register(asyncio.create_task(_quick("a"))), _register(asyncio.create_task(_quick("b")))]

    waited = await run_lifecycle.settle_auto_resume_tasks()

    assert waited == 2
    assert [task.cancelled() for task in tasks] == [False, False]
    assert sorted(finished) == ["a", "b"]  # 真跑进循环体并走完，不是「发个信号就返回」
    assert not run_lifecycle._AUTO_RESUME_TASKS


async def test_settle_ignores_finished_tasks_and_stays_silent_when_empty(caplog: pytest.LogCaptureFixture) -> None:
    """已结束的任务不计数也不等；集合空时返回 0、不建 task、不打日志（幂等）。"""
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    done_task = _register(asyncio.create_task(_forever()))
    done_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await done_task
    await asyncio.sleep(0)  # 让 done callback 摘掉引用
    before = set(asyncio.all_tasks())

    assert await run_lifecycle.settle_auto_resume_tasks() == 0
    assert await run_lifecycle.settle_auto_resume_tasks() == 0

    assert set(asyncio.all_tasks()) == before
    assert [record.getMessage() for record in caplog.records if record.name == LOGGER] == []


async def test_settle_does_not_raise_when_the_batch_fails(caplog: pytest.LogCaptureFixture) -> None:
    """批次炸了也只由 done callback 记一条，``settle`` 照常返回 —— 续跑失败不得打断单次入口的退出。"""
    caplog.set_level(logging.WARNING, logger=LOGGER)

    async def _boom() -> None:
        raise RuntimeError("resume blew up")

    _register(asyncio.create_task(_boom()))

    assert await run_lifecycle.settle_auto_resume_tasks() == 1

    lines = [record.getMessage() for record in caplog.records if "auto-resume task failed" in record.getMessage()]
    assert len(lines) == 1, lines
    assert "resume blew up" in lines[0]
