"""用真实账本验证一次性任务与循环任务的跨分钟调度。"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING
from unittest.mock import patch

from heagent.cron.jobs import CronRunStatus, JobStore
from heagent.cron.scheduler import CronScheduler
from heagent.engine import EngineContainer
from heagent.engine.ledger import ExecutionLedger, ExecutionStatus

if TYPE_CHECKING:
    from pathlib import Path

    from heagent.cron.scheduler import JobRunner
    from heagent.engine.context import RunContext


def _scheduler(
    tmp_path: Path, runner: JobRunner, *, recurring: bool = False
) -> tuple[CronScheduler, JobStore, ExecutionLedger, str]:
    store = JobStore(str(tmp_path / "jobs.json"))
    job = store.create_job("hello", "* * * * *", recurring=recurring)
    store.add(job)
    ledger = ExecutionLedger(str(tmp_path / "ledger"))
    scheduler = CronScheduler(store, engine=EngineContainer(ledger=ledger), job_runner=runner)
    return scheduler, store, ledger, job.id


async def _tick(scheduler: CronScheduler, minute: int) -> None:
    """只等本轮派发的任务，允许上一分钟的 runner 仍在执行。"""
    previous = scheduler._job_tasks.copy()
    with patch("heagent.cron.scheduler.datetime") as clock:
        clock.now.return_value = datetime(2026, 1, 1, 12, minute)
        await scheduler._check_and_execute()
    await asyncio.gather(*(scheduler._job_tasks - previous))


async def test_once_running_across_minutes_is_removed_after_success(tmp_path: Path) -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def runner(prompt: str, context: RunContext) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await release.wait()

    scheduler, store, ledger, job_id = _scheduler(tmp_path, runner)
    first = asyncio.create_task(_tick(scheduler, 0))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        await _tick(scheduler, 1)
        assert calls == 1
        assert store.get(job_id) is not None
        assert [record.status for record in await ledger.list_records()] == [ExecutionStatus.RUNNING]
    finally:
        release.set()
        await first

    assert calls == 1
    assert store.get(job_id) is None
    assert [record.status for record in await ledger.list_records()] == [ExecutionStatus.COMPLETED]


async def test_once_failure_retries_same_key_on_next_match(tmp_path: Path) -> None:
    calls = 0

    async def runner(prompt: str, context: RunContext) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary failure")

    scheduler, store, ledger, job_id = _scheduler(tmp_path, runner)
    await _tick(scheduler, 0)
    job = store.get(job_id)
    assert job is not None and job.last_status == CronRunStatus.FAILED
    (failed,) = await ledger.list_records()
    assert failed.status == ExecutionStatus.FAILED

    await _tick(scheduler, 1)
    assert calls == 2
    assert store.get(job_id) is None
    (completed,) = await ledger.list_records()
    assert completed.key == failed.key
    assert completed.status == ExecutionStatus.COMPLETED


async def test_recurring_keeps_minute_keys(tmp_path: Path) -> None:
    calls = 0

    async def runner(prompt: str, context: RunContext) -> None:
        nonlocal calls
        calls += 1

    scheduler, store, ledger, job_id = _scheduler(tmp_path, runner, recurring=True)
    await _tick(scheduler, 0)
    await _tick(scheduler, 0)
    await _tick(scheduler, 1)
    assert calls == 2
    assert store.get(job_id) is not None
    assert {record.key for record in await ledger.list_records()} == {
        f"cron:{job_id}:2026-01-01T12:00",
        f"cron:{job_id}:2026-01-01T12:01",
    }


async def test_once_recovers_interrupted_removal(tmp_path: Path) -> None:
    async def unexpected(prompt: str, ctx: RunContext) -> None:
        raise AssertionError("already completed")

    scheduler, store, ledger, job_id = _scheduler(tmp_path, unexpected)
    key = f"cron:{job_id}:once"
    await ledger.acquire(key)
    await ledger.complete(key)
    await _tick(scheduler, 1)
    assert store.get(job_id) is None
