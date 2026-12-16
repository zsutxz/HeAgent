"""共享账本的占用、终态和过期清理竞态。"""

from __future__ import annotations

import asyncio
import multiprocessing
import threading
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from heagent.engine import ledger as ledger_mod
from heagent.engine.ledger import ExecutionLedger, ExecutionStatus
from heagent.pub.persist import atomic_write_text, file_lock

if TYPE_CHECKING:
    from multiprocessing.queues import Queue
    from multiprocessing.synchronize import Barrier
    from pathlib import Path


_ROUNDS = 20


def _locked(directory: Path) -> ExecutionLedger:
    ledger = ExecutionLedger(str(directory))
    ledger._enable_locks = True
    return ledger


async def test_two_instances_claim_once(tmp_path: Path) -> None:
    left, right = _locked(tmp_path), _locked(tmp_path)
    for i in range(_ROUNDS):
        key = f"claim:{i}"
        claims = await asyncio.gather(left.acquire(key, run_id="left"), right.acquire(key, run_id="right"))
        assert sorted(c.acquired for c in claims) == [False, True]
        assert next(c.reason for c in claims if not c.acquired) == "lease active"
        assert claims[0].record == claims[1].record == await left.get(key)


def _claim_worker(directory: Path, barrier: Barrier, results: Queue[list[bool]]) -> None:
    async def compete() -> list[bool]:
        ledger = _locked(directory)
        wins = []
        for i in range(_ROUNDS):
            await asyncio.to_thread(barrier.wait, 15)
            wins.append((await ledger.acquire(f"process:{i}")).acquired)
        return wins

    results.put(asyncio.run(compete()))


def test_spawn_claim_once(tmp_path: Path) -> None:
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(2)
    results = ctx.Queue()
    workers = [ctx.Process(target=_claim_worker, args=(tmp_path, barrier, results)) for _ in range(2)]
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=30)
            assert worker.exitcode == 0
        left, right = results.get(timeout=5), results.get(timeout=5)
        assert len(left) == len(right) == _ROUNDS
        assert all(a != b for a, b in zip(left, right, strict=True))
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.kill()
                worker.join()
        results.close()


@pytest.mark.parametrize("enabled", [True, False])
async def test_terminal_and_retry(tmp_path: Path, enabled: bool) -> None:
    ledger = ExecutionLedger(str(tmp_path))
    ledger._enable_locks = enabled
    assert (await ledger.acquire("key")).acquired
    await ledger.fail("key", "retry")
    assert await ledger.heartbeat("key") is None
    assert (await ledger.acquire("key")).acquired
    done = await ledger.complete("key", metadata={"result": 42})
    assert done.status == ExecutionStatus.COMPLETED
    assert await ledger.fail("key", "late", metadata={}) == done
    assert await ledger.heartbeat("key") is None
    assert (await ledger.acquire("key")).reason == "already completed"
    assert await ledger.get("key") == done
    assert ledger._path("key").with_suffix(".json.lock").exists() is enabled


async def test_heartbeat_and_complete(tmp_path: Path) -> None:
    owner, renewer = _locked(tmp_path), _locked(tmp_path)
    for i in range(_ROUNDS):
        key = f"finish:{i}"
        await owner.acquire(key)
        done, _ = await asyncio.gather(owner.complete(key), renewer.heartbeat(key))
        assert done.status == ExecutionStatus.COMPLETED
        assert done.lease_expires_at is None
        assert await renewer.get(key) == done


async def test_lock_error_propagates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = _locked(tmp_path)
    path = ledger._path("key").with_suffix(".json.lock")
    monkeypatch.setattr(ledger_mod, "file_lock", lambda path: file_lock(path, timeout=0))
    async with file_lock(path):
        with pytest.raises(OSError):
            await ledger.acquire("key")
        assert await ledger.get("key") is None
    assert (await ledger.acquire("key")).acquired


async def test_prune_rechecks_renewed_candidate(tmp_path: Path) -> None:
    ledger = _locked(tmp_path)
    await ledger.acquire("key", lease_seconds=-1)
    cutoff = datetime.now(tz=UTC).replace(tzinfo=None) - timedelta(days=7)
    candidates = ledger_mod._find_stale_paths([ledger._path("key")], cutoff)
    assert candidates
    renewed = await ledger.heartbeat("key")
    assert renewed is not None
    assert ledger_mod._delete_stale(candidates, cutoff) == 0
    assert await ledger.get("key") == renewed


@pytest.mark.parametrize("write_failure", [False, True])
@pytest.mark.parametrize("cancel_count", [1, 2])
async def test_cancelled_heartbeat_holds_lock_until_write_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cancel_count: int, write_failure: bool
) -> None:
    ledger = _locked(tmp_path)
    await ledger.acquire("key")
    started, resume = threading.Event(), threading.Event()

    def paused_write(path: Path, text: str) -> None:
        started.set()
        assert resume.wait(10)
        if write_failure:
            raise OSError("injected write failure")
        atomic_write_text(path, text)

    monkeypatch.setattr(ledger_mod, "atomic_write_text", paused_write)
    beat = asyncio.create_task(ledger.heartbeat("key"))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        for _ in range(cancel_count):
            beat.cancel()
            await asyncio.sleep(0)
        # 给提前退出的任务留出释放文件锁的时间，超时不再取消任务。
        done_tasks, _ = await asyncio.wait({beat}, timeout=0.1)
        assert not done_tasks
        with pytest.raises(OSError):
            async with file_lock(ledger._path("key").with_suffix(".json.lock"), timeout=0):
                pytest.fail("续租写线程未结束时提前放锁")
    finally:
        resume.set()
        with pytest.raises(asyncio.CancelledError):
            await beat
    monkeypatch.setattr(ledger_mod, "atomic_write_text", atomic_write_text)
    done = await _locked(tmp_path).complete("key")
    assert await ledger.get("key") == done
