"""共享账本的占用、终态和过期清理竞态。"""

from __future__ import annotations

import asyncio
import json
import multiprocessing
import os
import threading
from contextvars import Context
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from heagent.engine import ledger as ledger_mod
from heagent.engine.ledger import ExecutionLedger, ExecutionStatus
from heagent.pub import persist
from heagent.pub.exceptions import LedgerError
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


def _claim_worker(directory: Path, barrier: Barrier, results: Queue[list[str | None]], name: str) -> None:
    async def compete() -> list[str | None]:
        ledger = _locked(directory)
        wins = []
        for i in range(_ROUNDS):
            await asyncio.to_thread(barrier.wait, 15)
            claim = await ledger.acquire(f"process:{i}", run_id=name)
            wins.append(name if claim.acquired else None)
        return wins

    results.put(asyncio.run(compete()))


def test_spawn_claim_once(tmp_path: Path) -> None:
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(2)
    results = ctx.Queue()
    workers = [ctx.Process(target=_claim_worker, args=(tmp_path, barrier, results, name)) for name in ("left", "right")]
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=30)
            assert worker.exitcode == 0
        left, right = results.get(timeout=5), results.get(timeout=5)
        assert len(left) == len(right) == _ROUNDS
        reader = _locked(tmp_path)
        for i, (a, b) in enumerate(zip(left, right, strict=True)):
            assert (a is None) != (b is None)
            key = f"process:{i}"
            saved = json.loads(reader._path(key).read_text(encoding="utf-8"))
            assert saved["key"] == key
            assert saved["status"] == "running"
            assert saved["run_id"] == (a or b)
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
    done = await ledger.complete("key")
    assert done.status == ExecutionStatus.COMPLETED
    assert await ledger.get("key") == done


@pytest.mark.parametrize("shared", [False, True], ids=["two-instances", "two-tasks"])
@pytest.mark.parametrize("operation", ["complete", "fail", "heartbeat"])
async def test_expired_owner_cannot_write(tmp_path: Path, shared: bool, operation: str) -> None:
    old = _locked(tmp_path)
    current = old if shared else _locked(tmp_path)
    assert (await old.acquire("key", lease_seconds=-1, run_id="same")).acquired
    takeover = current.acquire("key", run_id="same", metadata={"owner": "new"})
    # 同实例由子任务接管，跨实例则在同一个任务内接管。
    winner = await asyncio.create_task(takeover) if shared else await takeover
    assert winner.acquired
    path = current._path("key")
    before = path.read_bytes()
    if operation == "complete":
        assert await old.complete("key", metadata={"owner": "old"}, recreate_if_missing=True) == winner.record
    elif operation == "fail":
        assert await old.fail("key", "late") == winner.record
    else:
        assert await old.heartbeat("key", lease_seconds=600) is None
    assert path.read_bytes() == before
    assert (await _locked(tmp_path).acquire("key")).reason == "lease active"
    assert await _locked(tmp_path).get("key") == winner.record


async def test_legacy_record_and_retry(tmp_path: Path) -> None:
    ledger = _locked(tmp_path)
    ledger._path("key").write_text('{"key":"key","status":"running"}', encoding="utf-8")
    assert await ledger.heartbeat("key") is not None
    await ledger.fail("key", "retry")
    first = await ledger.acquire("key")
    await ledger.fail("key", "retry again")
    second = await ledger.acquire("key")
    assert first.record.claim_id and second.record.claim_id != first.record.claim_id
    assert await _locked(tmp_path).heartbeat("key") is None
    assert await ledger.get("key") == second.record


async def test_eviction_does_not_authorize_stale_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ledger_mod, "_CLAIM_LIMIT", 2)
    ledger = _locked(tmp_path)
    await ledger.acquire("key", lease_seconds=-1)
    for key in ("a", "b", "c"):
        await ledger.acquire(key)
    assert len(ledger_mod._CLAIMS.get()) == 2
    winner = await asyncio.create_task(ledger.acquire("key"))
    assert winner.acquired
    assert await ledger.heartbeat("key") is None
    assert await ledger.get("key") == winner.record


async def test_claim_cleanup(tmp_path: Path) -> None:
    ledger = _locked(tmp_path)
    for key in ("a", "b"):
        await ledger.acquire(key)
    await ledger.complete("a")
    assert await ledger.heartbeat("b") is not None
    await ledger.fail("b", "retry")
    assert not ledger_mod._CLAIMS.get()


async def test_unbound_renewer_needs_winning_generation(tmp_path: Path) -> None:
    ledger = _locked(tmp_path)
    claim = await ledger.acquire("key")
    assert claim.acquired and claim.record.claim_id
    renewer = Context()
    assert await asyncio.create_task(ledger.heartbeat("key"), context=renewer) is None
    first = await asyncio.create_task(
        ledger.heartbeat("key", lease_seconds=-1, claim_id=claim.record.claim_id), context=renewer
    )
    assert first is not None
    winner = await ledger.acquire("key")
    assert await asyncio.create_task(ledger.heartbeat("key", claim_id=claim.record.claim_id), context=renewer) is None
    assert winner.acquired
    assert await asyncio.create_task(ledger.heartbeat("key"), context=renewer) is None
    assert await _locked(tmp_path).get("key") == winner.record
    assert (await ledger.complete("key")).status == ExecutionStatus.COMPLETED


async def test_first_acquisition_gather_requires_winner_handoff(tmp_path: Path) -> None:
    ledger = _locked(tmp_path)
    claims = await asyncio.gather(ledger.acquire("key"), ledger.acquire("key"))
    assert sum(c.acquired for c in claims) == 1
    winner = next(c for c in claims if c.acquired)
    assert winner.record.claim_id
    assert await ledger.complete("key") == winner.record
    done = await ledger.complete("key", claim_id=winner.record.claim_id)
    assert done.status == ExecutionStatus.COMPLETED
    assert done.claim_id == winner.record.claim_id
    assert await _locked(tmp_path).get("key") == done


@pytest.mark.parametrize("operation", ["complete", "fail", "heartbeat"])
async def test_late_write_after_child_retry(tmp_path: Path, operation: str) -> None:
    ledger = _locked(tmp_path)
    first = await ledger.acquire("key", run_id="same")
    assert (await ledger.fail("key", "retry")).status == ExecutionStatus.FAILED
    retry = await asyncio.create_task(ledger.acquire("key", run_id="same", metadata={"owner": "child"}))
    assert retry.acquired and retry.record.claim_id != first.record.claim_id
    path = ledger._path("key")
    before = path.read_bytes()
    if operation == "complete":
        assert await ledger.complete("key", metadata={"late": True}, recreate_if_missing=True) == retry.record
    elif operation == "fail":
        assert await ledger.fail("key", "late") == retry.record
    else:
        assert await ledger.heartbeat("key", lease_seconds=600) is None
    assert path.read_bytes() == before
    assert (await ledger.complete("key", claim_id=retry.record.claim_id)).status == ExecutionStatus.COMPLETED


@pytest.mark.parametrize("operation", ["complete", "fail"])
async def test_explicit_child_handoff_overrides_stale_context(tmp_path: Path, operation: str) -> None:
    ledger = _locked(tmp_path)
    first = await ledger.acquire("key", lease_seconds=-1)
    second = await asyncio.create_task(ledger.acquire("key"))
    token = second.record.claim_id
    assert second.acquired and token and token != first.record.claim_id
    assert await asyncio.create_task(ledger.heartbeat("key")) is None
    assert await asyncio.create_task(ledger.complete("key"), context=Context()) == second.record
    renewed = await ledger.heartbeat("key", claim_id=token, lease_seconds=600)
    assert renewed is not None and renewed.claim_id == token
    assert await ledger.heartbeat("key", claim_id=first.record.claim_id) is None
    if operation == "complete":
        done = await ledger.complete("key", claim_id=token)
        assert done.status == ExecutionStatus.COMPLETED
    else:
        done = await ledger.fail("key", "child failed", claim_id=token)
        assert done.status == ExecutionStatus.FAILED
    assert done.claim_id == token
    assert await _locked(tmp_path).get("key") == done


@pytest.mark.parametrize("operation", ["heartbeat", "complete", "fail"])
@pytest.mark.parametrize("scenario", ["race", "inherited", "pruned", "wait_for", "child_pruned"])
async def test_non_owner_cannot_borrow_claim(tmp_path: Path, scenario: str, operation: str) -> None:
    ledger = _locked(tmp_path)
    key = "shared"

    async def late_write() -> None:
        before = ledger._path(key).read_bytes()
        if operation == "heartbeat":
            result = await ledger.heartbeat(key, lease_seconds=600)
        elif operation == "complete":
            result = await ledger.complete(key, metadata={"late": True})
        else:
            result = await ledger.fail(key, "late")
        assert ledger._path(key).read_bytes() == before
        if operation == "heartbeat":
            assert result is None
        else:
            assert result == await ledger.get(key)

    async def compete() -> ledger_mod.LedgerClaim:
        claim = await ledger.acquire(key)
        if not claim.acquired:
            assert claim.reason == "lease active"
            await late_write()
        return claim

    if scenario in {"wait_for", "child_pruned"}:
        if scenario == "child_pruned":
            old = await asyncio.create_task(ledger.acquire(key, lease_seconds=-1))
            assert old.acquired
            assert await _locked(tmp_path).prune(retention_days=1) == 1
        winner = await asyncio.create_task(ledger.acquire(key))
        assert winner.acquired and winner.record.claim_id
        if scenario == "wait_for":
            loser = await asyncio.wait_for(ledger.acquire(key), timeout=5)
            assert not loser.acquired and loser.reason == "lease active"
        else:
            assert old.record.claim_id != winner.record.claim_id
        await late_write()
        done = await ledger.complete(key, claim_id=winner.record.claim_id)
        assert done.status == ExecutionStatus.COMPLETED
        return
    if scenario == "race":
        claims = await asyncio.gather(compete(), compete())
        assert sorted(c.acquired for c in claims) == [False, True]
        token = next(c.record.claim_id for c in claims if c.acquired)
        assert token and (await ledger.complete(key, claim_id=token)).status == ExecutionStatus.COMPLETED
        return
    if scenario == "inherited":
        assert (await ledger.acquire(key)).acquired
        assert not (await asyncio.create_task(compete())).acquired
        assert (await ledger.complete(key)).status == ExecutionStatus.COMPLETED
    else:
        first = await ledger.acquire(key)
        await ledger.fail(key, "retry")
        assert await ledger.prune(retention_days=1, before=datetime.now(UTC) + timedelta(days=2)) == 1
        winner = await asyncio.create_task(ledger.acquire(key))
        assert winner.acquired and winner.record.claim_id != first.record.claim_id
        await late_write()
        assert (await ledger.complete(key, claim_id=winner.record.claim_id)).status == ExecutionStatus.COMPLETED


@pytest.mark.parametrize("operation", ["complete", "fail", "recreate"])
@pytest.mark.parametrize("write_failure", [False, True])
async def test_cancelled_terminal_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str, write_failure: bool
) -> None:
    ledger = _locked(tmp_path)
    key = "cancel"
    context = Context()
    claim = await asyncio.create_task(ledger.acquire(key), context=context)
    if operation == "recreate":
        ledger._path(key).unlink()
    started, resume = threading.Event(), threading.Event()

    def paused_write(path: Path, text: str) -> None:
        started.set()
        assert resume.wait(10)
        if write_failure:
            raise OSError("injected terminal failure")
        atomic_write_text(path, text)

    monkeypatch.setattr(ledger_mod, "atomic_write_text", paused_write)
    terminal = ledger.fail(key, "failed") if operation == "fail" else ledger.complete(key, recreate_if_missing=True)
    task = asyncio.create_task(terminal, context=context)
    try:
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
    finally:
        resume.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    saved = await ledger.get(key)
    snapshot = context.run(ledger_mod._CLAIMS.get)
    if write_failure:
        assert saved == (None if operation == "recreate" else claim.record)
        assert snapshot
    else:
        assert saved is not None
        assert saved.status == (ExecutionStatus.FAILED if operation == "fail" else ExecutionStatus.COMPLETED)
        assert not snapshot


@pytest.mark.parametrize("renew_first", [True, False])
async def test_heartbeat_and_complete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, renew_first: bool) -> None:
    owner, peer = _locked(tmp_path), _locked(tmp_path)
    first = peer if renew_first else owner
    save = first._save
    acquire_lock = persist._acquire_lock
    paused, resume, contended = asyncio.Event(), asyncio.Event(), threading.Event()

    async def pause_before_save(record: ledger_mod.ExecutionRecord) -> None:
        paused.set()
        await asyncio.wait_for(resume.wait(), 10)
        await save(record)

    def observe_contention(fd: int, timeout: float) -> None:
        try:
            acquire_lock(fd, 0)
        except OSError:
            contended.set()
            acquire_lock(fd, timeout)

    for i in range(_ROUNDS // 2):
        key = f"finish:{i}"
        claim = await owner.acquire(key)
        token = claim.record.claim_id
        assert claim.acquired and token
        paused.clear()
        resume.clear()
        contended.clear()
        with monkeypatch.context() as patch:
            patch.setattr(first, "_save", pause_before_save)
            patch.setattr(persist, "_acquire_lock", observe_contention)
            if renew_first:
                beat = asyncio.create_task(peer.heartbeat(key, lease_seconds=600, claim_id=token))
                await asyncio.wait_for(paused.wait(), 5)
                finish = asyncio.create_task(owner.complete(key))
            else:
                finish = asyncio.create_task(owner.complete(key))
                await asyncio.wait_for(paused.wait(), 5)
                beat = asyncio.create_task(peer.heartbeat(key, lease_seconds=600, claim_id=token))
            try:
                blocked = await asyncio.to_thread(contended.wait, 5)
            finally:
                resume.set()
                renewed, done = await asyncio.gather(beat, finish)
            assert blocked
        if renew_first:
            assert renewed is not None and renewed.claim_id == token
            assert renewed.lease_expires_at != claim.record.lease_expires_at
        else:
            assert renewed is None
        assert done.status == ExecutionStatus.COMPLETED and done.claim_id == token
        assert done.lease_expires_at is None
        assert await _locked(tmp_path).get(key) == done


async def test_inherited_renewer_loses_implicit_access_after_competing(tmp_path: Path) -> None:
    ledger = _locked(tmp_path)
    winner = await ledger.acquire("key")

    async def compete() -> None:
        assert await ledger.heartbeat("key") is not None
        assert not (await ledger.acquire("key")).acquired
        assert await ledger.heartbeat("key") is None

    await asyncio.create_task(compete())
    assert not (await ledger.acquire("key")).acquired
    done = await ledger.complete("key")
    assert done.status == ExecutionStatus.COMPLETED and done.claim_id == winner.record.claim_id


async def test_cancel_all_during_heartbeat_preserves_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger, peer = _locked(tmp_path), _locked(tmp_path)
    claim = await ledger.acquire("key")
    started, resume, finished = threading.Event(), threading.Event(), threading.Event()

    def pause_heartbeat(path: Path, text: str) -> None:
        if json.loads(text)["status"] == "running":
            started.set()
            assert resume.wait(10)
            atomic_write_text(path, text)
            finished.set()
        else:
            atomic_write_text(path, text)

    monkeypatch.setattr(ledger_mod, "atomic_write_text", pause_heartbeat)
    previous = asyncio.all_tasks()
    beat = asyncio.create_task(ledger.heartbeat("key"))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        # 模拟事件循环关闭时同时取消外层续租和本次写入派生的全部任务。
        for task in asyncio.all_tasks() - previous:
            task.cancel()
        early, _ = await asyncio.wait({beat}, timeout=0.1)
        if not early:
            with pytest.raises(OSError):
                async with file_lock(ledger._path("key").with_suffix(".json.lock"), timeout=0):
                    pytest.fail("后台写入尚未结束就释放了文件锁")
        terminal = asyncio.create_task(peer.complete("key", claim_id=claim.record.claim_id))
        if early:
            # 旧实现允许另一实例先写终态，再让被取消的线程覆盖它。
            await asyncio.wait_for(terminal, 5)
    finally:
        resume.set()
        with pytest.raises(asyncio.CancelledError):
            await beat
    assert await asyncio.to_thread(finished.wait, 5)
    done = await terminal
    assert done.status == ExecutionStatus.COMPLETED
    assert await ledger.get("key") == done
    assert not early


@pytest.mark.parametrize("handoff", [False, True])
async def test_pruned_takeover_only_latest_generation_can_restore(tmp_path: Path, handoff: bool) -> None:
    old, current, peer = _locked(tmp_path), _locked(tmp_path), _locked(tmp_path)
    first = await old.acquire("key", lease_seconds=-1)
    winner = await current.acquire("key", lease_seconds=-1)
    assert first.acquired and winner.acquired and winner.record.claim_id
    assert await peer.prune(retention_days=1) == 1
    assert await peer.list_records() == []
    for ledger, token in [(old, None), (peer, first.record.claim_id), (peer, None)]:
        with pytest.raises(LedgerError):
            await ledger.complete("key", recreate_if_missing=True, claim_id=token)
        assert await peer.get("key") is None
    if handoff:
        done = await asyncio.create_task(
            peer.complete("key", recreate_if_missing=True, claim_id=winner.record.claim_id), context=Context()
        )
    else:
        done = await current.complete("key", recreate_if_missing=True)
    assert done.claim_id == winner.record.claim_id and done.status == ExecutionStatus.COMPLETED
    assert (await peer.acquire("key")).reason == "already completed"


async def test_restore_without_history_requires_no_claim(tmp_path: Path) -> None:
    ledger = _locked(tmp_path)
    with pytest.raises(LedgerError):
        await ledger.complete("key", recreate_if_missing=True, claim_id="a" * 32)
    assert (await ledger.complete("key", recreate_if_missing=True)).status == ExecutionStatus.COMPLETED


async def test_missing_credential_owner_updates_blocked_but_takeover_self_heals(tmp_path: Path) -> None:
    """凭证缺失：原持有者更新一律显性拒绝；可接管记录（租约过期）由 acquire 重写凭证自愈。"""
    owner, peer = _locked(tmp_path), _locked(tmp_path)
    claim = await owner.acquire("key", lease_seconds=-1)
    assert claim.acquired and claim.record.claim_id
    path = owner._path("key")
    before = path.read_bytes()
    credential = owner._claim_path("key")
    credential.unlink()

    # 非接管方（含原持有者）显性拒绝：凭证没了无法证明身份。
    with pytest.raises(LedgerError):
        await owner.heartbeat("key")
    with pytest.raises(LedgerError):
        await owner.complete("key")
    with pytest.raises(LedgerError):
        await peer.fail("key", "error", claim_id=claim.record.claim_id)
    assert path.read_bytes() == before
    assert not credential.exists()

    # 可接管的记录放行重取：acquire 重写凭证完成自愈，旧代次失去授权。
    healed = await peer.acquire("key")
    assert healed.acquired and healed.record.claim_id != claim.record.claim_id
    assert credential.read_text(encoding="utf-8") == peer._credential("key", healed.record.claim_id)
    blocked = await owner.acquire("key")
    assert not blocked.acquired and blocked.reason == "lease active"


async def test_missing_credential_completed_record_stays_idempotent(tmp_path: Path) -> None:
    """凭证缺失（非损坏）的 COMPLETED 记录自证终态：acquire 幂等命中，不抛错锁死幂等键。"""
    ledger = _locked(tmp_path)
    peer = _locked(tmp_path)
    await ledger.acquire("key")
    await ledger.complete("key")
    credential = ledger._claim_path("key")
    credential.unlink()
    hit = await peer.acquire("key")
    assert not hit.acquired and hit.reason == "already completed"


async def test_damaged_credential_blocks_takeover_unless_record_retryable(tmp_path: Path) -> None:
    """凭证损坏：在途记录拒绝接管且原样保留；可接管记录放行重取自愈。"""
    ledger = _locked(tmp_path)
    peer = _locked(tmp_path)
    await ledger.acquire("key")  # 默认租约未过期
    credential = ledger._claim_path("key")
    credential.write_bytes(b"{")
    with pytest.raises(LedgerError):
        await peer.acquire("key")
    assert credential.read_bytes() == b"{"

    await ledger.acquire("key2", lease_seconds=-1)
    credential2 = ledger._claim_path("key2")
    credential2.write_text(ledger._credential("key2", "0" * 32).partition(":")[0] + ":deadbeef", encoding="utf-8")
    healed = await peer.acquire("key2")
    assert healed.acquired
    assert credential2.read_text(encoding="utf-8") == peer._credential("key2", healed.record.claim_id)


async def test_prune_rechecks_missing_credential_before_unbound_restore(tmp_path: Path) -> None:
    owner, peer = _locked(tmp_path), _locked(tmp_path)
    await owner.acquire("key", lease_seconds=-1)
    path = owner._path("key")
    before = path.read_bytes()
    cutoff = datetime.now(tz=UTC).replace(tzinfo=None) - timedelta(days=1)
    candidates = ledger_mod._find_stale_paths([path], cutoff)
    assert candidates == [path]

    credential = owner._claim_path("key")
    credential.unlink()
    assert ledger_mod._delete_stale(candidates, cutoff) == 0
    assert await peer.prune(retention_days=1) == 0
    with pytest.raises(LedgerError):
        await peer.complete("key", recreate_if_missing=True)
    assert path.read_bytes() == before
    assert not credential.exists()


@pytest.mark.parametrize("damage", ["credential", "record", "wrong_key"])
async def test_damaged_history_never_initializes(tmp_path: Path, damage: str) -> None:
    ledger = _locked(tmp_path)
    await ledger.acquire("key")
    path = ledger._path("key")
    credential = ledger._claim_path("key")
    if damage == "record":
        path.write_bytes(b"{")
    elif damage == "wrong_key":
        await ledger.acquire("other")
        credential.write_bytes(ledger._claim_path("other").read_bytes())
    else:
        credential.write_bytes(b"{")
    before = path.read_bytes(), credential.read_bytes()
    with pytest.raises(LedgerError):
        await ledger.acquire("key")
    with pytest.raises(LedgerError):
        await ledger.complete("key", recreate_if_missing=True)
    assert (path.read_bytes(), credential.read_bytes()) == before
    if damage != "record":
        path.unlink()
        with pytest.raises(LedgerError):
            await ledger.complete("key", recreate_if_missing=True)
        assert not path.exists()


@pytest.mark.parametrize("fail_first", [True, False])
async def test_partial_takeover_never_authorizes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_first: bool
) -> None:
    owner, peer = _locked(tmp_path), _locked(tmp_path)
    old = await owner.acquire("key", lease_seconds=-1)
    writes = []

    def fail_write(path: Path, text: str) -> None:
        writes.append(path)
        if fail_first or path == owner._path("key"):
            raise OSError("write fault")
        atomic_write_text(path, text)

    with monkeypatch.context() as patcher:
        patcher.setattr(ledger_mod, "atomic_write_text", fail_write)
        with pytest.raises(OSError, match="write fault"):
            await peer.acquire("key")
    assert writes == [owner._claim_path("key")] + ([] if fail_first else [owner._path("key")])
    assert (peer._identity, "key") not in ledger_mod._CLAIMS.get()
    assert await owner.get("key") == old.record
    if fail_first:
        assert (await owner.complete("key")).status == ExecutionStatus.COMPLETED
    else:
        with pytest.raises(LedgerError):
            await owner.complete("key")
        assert await peer.prune(retention_days=1) == 1
        with pytest.raises(LedgerError):
            await owner.complete("key", recreate_if_missing=True)
        assert (await peer.acquire("key")).acquired


async def test_cancel_credential_write_holds_lock_and_fences_old_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, peer = _locked(tmp_path), _locked(tmp_path)
    await owner.acquire("key", lease_seconds=-1)
    started, resume = threading.Event(), threading.Event()

    def paused_write(path: Path, text: str) -> None:
        assert path == peer._claim_path("key")
        started.set()
        assert resume.wait(10)
        atomic_write_text(path, text)

    monkeypatch.setattr(ledger_mod, "atomic_write_text", paused_write)
    context = Context()
    task = asyncio.create_task(peer.acquire("key"), context=context)
    try:
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        assert not (await asyncio.wait({task}, timeout=0.1))[0]
        with pytest.raises(OSError):
            async with file_lock(peer._path("key").with_suffix(".json.lock"), timeout=0):
                pytest.fail("credential write released lock early")
    finally:
        resume.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not context.run(ledger_mod._CLAIMS.get)
    with pytest.raises(LedgerError):
        await owner.heartbeat("key")


@pytest.mark.parametrize("status", ["completed", "failed"])
async def test_prune_retires_terminal_claim(tmp_path: Path, status: str) -> None:
    ledger = _locked(tmp_path)
    token = (await ledger.acquire("key")).record.claim_id
    if status == "completed":
        await ledger.complete("key")
    else:
        await ledger.fail("key", "failed")
    assert await ledger.prune(retention_days=1, before=datetime.now(UTC) + timedelta(days=2)) == 1
    assert not ledger._claim_path("key").exists()
    with pytest.raises(LedgerError):
        await ledger.complete("key", recreate_if_missing=True, claim_id=token)


async def test_orphan_claim_grace_and_recheck(tmp_path: Path) -> None:
    ledger = _locked(tmp_path)
    claim = ledger._claim_path("key")
    token = (await ledger.acquire("key", lease_seconds=-1)).record.claim_id
    os.utime(claim, (1, 1))
    assert await ledger.prune(retention_days=1) == 1
    assert claim.exists() and claim.stat().st_mtime > 1
    assert await ledger.prune(retention_days=1) == 0
    assert claim.exists()
    os.utime(claim, (1, 1))
    async with file_lock(ledger._path("key").with_suffix(".json.lock")):
        await ledger.prune(retention_days=1)
        assert claim.exists()
    await ledger.prune(retention_days=1)
    assert not claim.exists()
    with pytest.raises(LedgerError):
        await ledger.complete("key", recreate_if_missing=True, claim_id=token)
    assert (await ledger.acquire("key")).acquired
    ledger_mod._reap_orphan_claims([claim], float("inf"))
    assert claim.exists()
