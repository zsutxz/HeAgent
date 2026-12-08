"""``ExecutionLedger.prune`` 的锁回收口径（2026-12-08 审查 M4 / L6b）。

两条判据各钉一件事：

- **M4**：删记录前必须先**持有那把锁**（``persist.retire_lock``，非阻塞）。此前本路径是「先 unlink
  记录、再裸 unlink 锁」——全库最后一条没持锁的回收路径。失效形态（POSIX）：执行者租约续期迟到
  > ``lease_seconds`` ⇒ 别的进程判定真孤儿 → 在「判定与删除」之间执行者正好进了锁临界区 ⇒ 执行者
  锁在幽灵 inode 上、第三个进程对同一 key 合法取到新文件 ⇒ 双持锁、读改写互覆。
- **L6b**：记录删掉之后，配套 ``.lock`` 若 unlink 失败（Windows 共享冲突）就是**永久泄漏**——
  候选只由记录驱动，记录已经没了；故 ``prune`` 末尾补一遍 ``reap_dangling_locks``（按锁自身年龄 +
  非阻塞加锁证明无主）。

证伪方向：把 ``_delete_stale`` 退回「裸 unlink 记录 + ``lock_path.unlink(missing_ok=True)``」⇒
第一条判据里被持有的记录会被删掉、``prune`` 记 1（断言转红）。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import TYPE_CHECKING

from heagent.engine import ledger as ledger_mod
from heagent.engine.ledger import ExecutionLedger
from heagent.pub.persist import file_lock, retire_lock

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest


def _age(path: Path, *, days: float = 30) -> None:
    """把 mtime/atime 回拨（prune 的过期判定与锁年龄门槛都看 mtime）。"""
    stamp = time.time() - days * 86_400
    os.utime(path, (stamp, stamp))


def _expired_record(ledger: ExecutionLedger, key: str) -> tuple[Path, Path]:
    """种一条早已终态的 ledger 记录 + 配套锁；返回（记录路径, 锁路径）。"""
    record = ledger._path(key)  # noqa: SLF001 - 被断言的是落盘布局本身
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(
        json.dumps({"key": key, "status": "completed", "finished_at": "2020-01-01T00:00:00"}),
        encoding="utf-8",
    )
    lock = record.with_name(record.name + ".lock")
    lock.write_bytes(b"")
    _age(record)
    _age(lock)
    return record, lock


def _never_retire() -> bool:
    """``retire_lock`` 的判定回调：恒不批准（探锁专用，绝不删任何东西）。"""
    return False


def _lock_is_held(path: Path) -> bool:
    """同步非阻塞探锁（``file_lock(timeout=0)`` 的同步等价物），拿不到即 ``True``。

    借 ``retire_lock`` 的取锁动作而不是自己 open+flock：探针与被测代码必须用**同一把锁的同一套
    原语**，否则「拿不到」可能只是探针自己的用法不对。回调恒 ``False`` ⇒ 这条锁一个字节都不删。
    """
    try:
        retire_lock(path, _never_retire)
    except OSError:
        return True
    return False


class TestPruneOwnsTheLock:
    async def test_a_held_record_is_left_alone(self, tmp_path: Path) -> None:
        """锁被持有（有执行者在用这个键）⇒ 记录整条留下，``prune`` 记 0。

        这是 M4 的核心：判定与 unlink 必须落在同一个临界区里，「此刻没人持有」不能靠推断。
        """
        ledger = ExecutionLedger(base_dir=str(tmp_path / "ledger"))
        record, lock = _expired_record(ledger, "run-1:call-1")

        async with file_lock(lock, timeout=0):
            assert await ledger.prune(retention_days=7) == 0
            assert record.exists(), "锁被持有期间记录绝不能被删（现场可能正在被读改写）"
            assert lock.exists()

        assert await ledger.prune(retention_days=7) == 1
        assert not record.exists()
        assert not lock.exists(), "记录与配套锁一起退役，不留无主锁"

    async def test_the_record_is_unlinked_while_the_lock_is_held(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """删记录的那一刻锁必须**正被回收方持有**（探针式会在删之前放锁）。

        反证方向：把回收动作退回「先 ``retire()`` 后补锁」（或干脆裸 unlink）⇒ 探测这一刻能拿到锁
        ⇒ 记 ``False``、断言转红。用真实 ``retire_lock`` 包一层记录型回调，量的正是判定/删除那一刻。
        """
        ledger = ExecutionLedger(base_dir=str(tmp_path / "ledger"))
        record, _lock = _expired_record(ledger, "run-1:call-2")

        real_retire_lock = ledger_mod.retire_lock
        held_at_retire: list[bool] = []

        def _spy_retire_lock(path: Path, retire: Callable[[], bool]) -> bool:
            def _wrapped() -> bool:
                held_at_retire.append(_lock_is_held(path))
                return retire()

            return real_retire_lock(path, _wrapped)

        monkeypatch.setattr(ledger_mod, "retire_lock", _spy_retire_lock)

        assert await ledger.prune(retention_days=7) == 1

        assert held_at_retire == [True], "删记录必须在持锁状态下进行（裸 unlink 会让互斥当场失效）"
        assert not record.exists()


class TestOrphanLockSweep:
    async def test_a_dangling_ledger_lock_is_reaped_once_it_is_old_enough(self, tmp_path: Path) -> None:
        """记录已不在的 ``.json.lock`` 由 ``reap_dangling_locks`` 收尾（L6b 的第二条通道）。

        没有这一遍，``_retire_record`` 里锁 unlink 失败（Windows 共享冲突）留下的锁文件永远不再被
        任何扫描命中——候选只由记录驱动。证伪方向：去掉 ``prune`` 里那次 ``reap_dangling_locks``
        ⇒ 锁永久留下、``prune`` 记 0。
        """
        ledger = ExecutionLedger(base_dir=str(tmp_path / "ledger"))
        base = tmp_path / "ledger"
        base.mkdir(parents=True, exist_ok=True)
        orphan = base / "deadbeef.json.lock"
        orphan.write_bytes(b"")
        _age(orphan)

        assert await ledger.prune(retention_days=7) == 0  # 没有记录可删
        assert not orphan.exists(), "过期无主锁必须被回收，否则永久泄漏"

    async def test_a_fresh_dangling_lock_is_kept(self, tmp_path: Path) -> None:
        """太年轻的无主锁保留：写方可能刚建锁、记录还没落盘（年龄门槛是唯一的时间证据）。"""
        ledger = ExecutionLedger(base_dir=str(tmp_path / "ledger"))
        base = tmp_path / "ledger"
        base.mkdir(parents=True, exist_ok=True)
        orphan = base / "feedface.json.lock"
        orphan.write_bytes(b"")

        assert await ledger.prune(retention_days=7) == 0
        assert orphan.exists()
