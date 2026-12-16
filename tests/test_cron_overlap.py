"""跨分钟重叠时，活动集合与最近完成结果独立变化。"""

from __future__ import annotations

import asyncio
import json
import threading
from datetime import datetime
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from heagent.cli.cron_cmd import cron_cmd
from heagent.cron.jobs import CronRunStatus, JobStore
from heagent.cron.scheduler import CronScheduler
from heagent.cron.status import build_status
from heagent.engine import EngineContainer
from heagent.engine.ledger import ExecutionLedger, ExecutionStatus

if TYPE_CHECKING:
    from pathlib import Path

    from heagent.engine.context import RunContext


@pytest.mark.parametrize(
    ("first", "second"), [("success", "failed"), ("failed", "success"), ("cancel", "failed"), ("success", "cancel")]
)
async def test_later_start_finishes_first(tmp_path: Path, first: str, second: str) -> None:
    path = tmp_path / "jobs.json"
    store = JobStore(str(path))
    job = store.create_job("overlap", "* * * * *")
    store.add(job)
    ledger = ExecutionLedger(str(tmp_path / "ledger"))
    entered = [asyncio.Event(), asyncio.Event()]
    gates = [asyncio.Event(), asyncio.Event()]
    outcomes = [first, second]
    ids: list[str] = []

    async def runner(prompt: str, context: RunContext) -> None:
        index = len(ids)
        ids.append(context.run_id)
        entered[index].set()
        await gates[index].wait()
        if outcomes[index] == "failed":
            raise RuntimeError(f"error {index}\ntrace")

    scheduler = CronScheduler(store, engine=EngineContainer(ledger=ledger), job_runner=runner)
    tasks: list[asyncio.Task[None]] = []

    async def finish(index: int) -> None:
        if outcomes[index] == "cancel":
            tasks[index].cancel()
            with pytest.raises(asyncio.CancelledError):
                await tasks[index]
        else:
            gates[index].set()
            await tasks[index]

    try:
        for minute in range(2):
            tasks.append(asyncio.create_task(scheduler._execute_job(job, now=datetime(2026, 1, 1, 12, minute))))
            await asyncio.wait_for(entered[minute].wait(), timeout=5)
        both = store.get(job.id)
        assert both and set(both.active_runs) == set(ids)
        assert build_status(both).active_count == 2
        assert both.last_run is None

        await finish(1)
        one = store.get(job.id)
        assert one and set(one.active_runs) == {ids[0]}
        assert one.last_status == "running"
        assert one.last_error == ("RuntimeError: error 1" if second == "failed" else None)
        assert (one.last_run is None) == (second == "cancel")
        before = path.read_bytes()
        for command in ("status", "list"):
            args = [command, "--jobs-file", str(path)]
            result = CliRunner().invoke(cron_cmd, [*args, "--json"])
            assert result.exit_code == int(second == "failed")
            (row,) = json.loads(result.stdout)
            assert row["status"] == "running" and row["active_count"] == 1
            assert row["last_completed_status"] == (None if second == "cancel" else second)
            assert row["last_run"] == one.last_run and row["last_error"] == one.last_error
            assert "active_runs" not in row
            text = CliRunner().invoke(cron_cmd, args).stdout
            assert "active 1" in text and f"last completed {second if second != 'cancel' else 'none'}" in text
        assert path.read_bytes() == before

        await finish(0)
        final = store.get(job.id)
        assert final and not final.active_runs
        status = build_status(final)
        assert status.active_count == 0
        assert status.status == ("interrupted" if first == "cancel" else first)
        assert status.last_completed_status == (second if first == "cancel" else first)
        assert status.last_run is not None
        if first == "cancel":
            assert (final.last_run, final.last_error) == (one.last_run, one.last_error)
        elif first == "failed":
            assert final.last_error == "RuntimeError: error 0"
            assert final.last_success == one.last_run
        else:
            assert final.last_error is None and final.last_success == final.last_run
        assert all(record.status != ExecutionStatus.RUNNING for record in await ledger.list_records())
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def test_store_merges_concurrent_changes_and_ignores_duplicate_finish(tmp_path: Path) -> None:
    path = str(tmp_path / "jobs.json")
    store = JobStore(path)
    job = store.create_job("parallel", "* * * * *")
    store.add(job)
    ids = [str(index) for index in range(6)]
    await asyncio.gather(*(asyncio.to_thread(JobStore(path).start_run, job.id, key) for key in ids))
    saved = store.get(job.id)
    assert saved and set(saved.active_runs) == set(ids)
    await asyncio.gather(
        *(asyncio.to_thread(JobStore(path).finish_run, job.id, key, CronRunStatus.SUCCESS) for key in ids)
    )
    store.finish_run(job.id, ids[0], CronRunStatus.FAILED, error="duplicate")
    saved = store.get(job.id)
    assert saved and not saved.active_runs and saved.last_status == "success"
    assert saved.last_error is None


def test_stale_runs_are_filtered_individually_and_pruned_on_write(tmp_path: Path) -> None:
    store = JobStore(str(tmp_path / "jobs.json"))
    job = store.create_job("old", "* * * * *")
    job.last_started = "2000-01-01T00:00:00"
    job.last_status = "running"
    assert build_status(job).status == "interrupted"
    assert build_status(job).active_count == 0
    job.last_started = job.created
    assert build_status(job).active_count == 1
    job.active_runs = {"old": "2000-01-01T00:00:00", "bad": "invalid"}
    assert build_status(job).status == "interrupted"
    job.active_runs["live"] = job.created
    assert build_status(job).active_count == 1
    store.add(job)
    store.start_run(job.id, "next")
    saved = store.get(job.id)
    assert saved and set(saved.active_runs) == {"live", "next"}


async def test_cancel_during_registration_preserves_legacy_result(tmp_path: Path) -> None:
    loop = asyncio.get_running_loop()
    entered = asyncio.Event()
    release = threading.Event()

    class SlowStore(JobStore):
        def start_run(self, job_id: str, run_id: str) -> bool:
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(timeout=5)
            return super().start_run(job_id, run_id)

    store = SlowStore(str(tmp_path / "jobs.json"))
    job = store.create_job("cancel", "* * * * *", recurring=False)
    job.last_status = "success"
    job.last_success = job.last_run = job.created
    store.add(job)
    ledger = ExecutionLedger(str(tmp_path / "ledger"))
    calls: list[str] = []

    async def runner(prompt: str, context: RunContext) -> None:
        calls.append(context.run_id)

    scheduler = CronScheduler(store, engine=EngineContainer(ledger=ledger), job_runner=runner)
    task = asyncio.create_task(scheduler._execute_job(job, now=datetime(2026, 1, 1, 12, 0)))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        task.cancel()
        await asyncio.sleep(0)
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    saved = store.get(job.id)
    assert saved and not saved.active_runs and saved.last_status == "interrupted"
    assert saved.last_completed_status == "success" and saved.last_run == job.last_run
    assert not calls
    await scheduler._execute_job(job, now=datetime(2026, 1, 1, 12, 1))
    assert len(calls) == 1 and store.get(job.id) is None
    (record,) = await ledger.list_records()
    assert record.key == f"cron:{job.id}:once" and record.status == ExecutionStatus.COMPLETED
