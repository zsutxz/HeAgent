"""持久化辅助：原子写 + 容错读 + 可选的跨进程文件锁。

供 ``ledger`` / ``store`` 共用。原子写避免崩溃中途留下截断 JSON 破坏 resume /
幂等；容错读让单条坏记录不致以 ``JSONDecodeError`` / ``ValidationError`` 中断
整个 run（记 ``logger.error`` 保持可观测——「显性失败」的可观测版本，而非静默吞错）。

V2 新增：可选的跨进程文件锁（``lock=True``），通过 ``.lock`` 文件实现平台自适应
排他锁（POSIX ``fcntl.flock`` / Windows ``msvcrt.locking``），防止多进程并发写
运行态数据时损坏。锁默认关闭以保持单进程场景零开销。

另提供 prune 的**批量 I/O 内核**（``scan_dir`` / ``delete_entries``）：``store`` 与
``ledger`` 两处过期清理共用同一实现，避免「只改一边」漂移；批量语义是性能前提——
万级文件下逐条 ``await asyncio.to_thread(path.stat)`` 的线程跳转成本远超 I/O 本身
（实测 2 万条目的 runs 目录：逐条 4.8s → 批量 ~0.1s）。

``prune_entries_by_mtime`` 是**文件级产物**（sessions / logs / edit-snapshots）回收的唯一序列
（三类产物只差后缀过滤，拆开实现任一处漏改即静默分叉）。store / ledger 的
多集合判定（记录 + 配套锁 + 产物目录）与 ``prune_sandbox_dirs`` 的目录判活语义不同，仍各自
实现——见该函数 docstring 的「不合并的兄弟实现」段。

顶层底层模块（与 types / config 同层），被
engine / tools / context / memory / cron / goal / housekeeping / 入口层共用。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import stat as stat_mod
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")

# ── prune 的批量 I/O 内核（store / ledger 共用）───────────────────


@dataclass(frozen=True)
class DirEntry:
    """目录里的一个条目：路径 / mtime / 是否目录（prune 判定只需这些）。"""

    path: Path
    mtime: float
    is_dir: bool


def scan_dir(base: Path) -> list[DirEntry]:
    """一次 ``os.scandir`` 列出 ``base`` 下全部条目的 mtime（整批只占一次线程跳转）。

    为什么不用 ``base.glob()`` + 逐个 ``Path.stat()``：那是「每个文件一次
    ``await asyncio.to_thread``」，万级文件时线程跳转成为主要成本。``DirEntry.stat()``
    在多数平台上复用目录读取时已取得的 stat，整批只跳一次线程。

    单个条目出错（权限 / 读取过程中被删）只跳过该条目，不中断整批；``base`` 不存在时
    返回空列表（与「无过期项」等价）。
    """
    try:
        with os.scandir(base) as it:
            entries: list[DirEntry] = []
            for entry in it:
                try:
                    stat = entry.stat()
                except OSError:
                    logger.debug("scan_dir: stat failed on %s; skipping", entry.path, exc_info=True)
                    continue
                entries.append(DirEntry(Path(entry.path), stat.st_mtime, entry.is_dir()))
            return entries
    except OSError:
        logger.debug("scan_dir: cannot scan %s; treating as empty", base, exc_info=True)
        return []


def prune_stamp_path(base: Path, *, stamp_root: Path | None = None) -> Path:
    """prune 节流标记的路径：``<stamp_root 或 base 的父目录>/.<base 名>.prune-stamp``。

    默认放在被扫描目录**之外**（父目录），避免它出现在 prune 自己的扫描结果里、也不污染
    ``<root>/.heagent/runs/`` 这类会被外部工具 glob 的目录。``stamp_root`` 用于把标记收进
    运行态数据根 —— 工作区级目标（如 ``logs/``）的父目录就是仓库根，默认落点会在仓库根
    留下一个未跟踪文件（实测踩到：``git status`` 出现 ``.logs.prune-stamp``）。
    """
    root = stamp_root if stamp_root is not None else base.parent
    return root / f".{base.name}.prune-stamp"


def stamp_is_recent(path: Path, min_interval_seconds: int) -> bool:
    """标记文件是否在 ``min_interval_seconds`` 内被写过（``min_interval_seconds <= 0`` 恒 False）。

    标记缺失 / 读取失败一律视为「不新鲜」——宁可多做一次清理，也不要因坏标记永远不清理。
    """
    if min_interval_seconds <= 0:
        return False
    try:
        return (time.time() - path.stat().st_mtime) < min_interval_seconds
    except OSError:
        return False


def touch_prune_stamp(path: Path) -> None:
    """写/刷新节流标记；失败只记 ``debug``（节流是优化，坏掉不能影响 prune 本身）。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(time.time()), encoding="utf-8")
    except OSError:
        logger.debug("touch_prune_stamp: cannot write %s", path, exc_info=True)


def delete_entries(files: Sequence[Path], dirs: Sequence[Path]) -> tuple[int, int]:
    """批量删除文件与目录树，返回 ``(删除的文件数, 删除的目录数)``。

    单条失败（权限 / 竞态 / 目标是目录等）只记 ``debug`` 后继续——prune 是后台清理，
    不能因一条坏记录中断整批。整批只占一次线程跳转。
    """
    deleted_files = 0
    deleted_dirs = 0
    for path in files:
        try:
            path.unlink()
            deleted_files += 1
        except FileNotFoundError:
            logger.debug("delete_entries: %s already gone", path)
        except OSError:
            logger.debug("delete_entries: unlink failed on %s; continuing", path, exc_info=True)
    for path in dirs:
        try:
            shutil.rmtree(path, ignore_errors=False)
            deleted_dirs += 1
        except FileNotFoundError:
            logger.debug("delete_entries: %s already gone", path)
        except OSError:
            logger.debug("delete_entries: rmtree failed on %s; continuing", path, exc_info=True)
    return deleted_files, deleted_dirs


_IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003


def is_link_or_junction(path: Path) -> bool:
    """判断路径是否为符号链接或 Windows NTFS junction（兼容 Python 3.11+）。

    ``Path.is_symlink()`` 在 Windows 上对 NTFS junction 返回 ``False``，会导致目录清理 /
    搬迁 / 沙箱防逃逸路径穿透到工作区之外的真实目录。全仓统一经本原语判链接，严禁在仓内
    源码与脚本里裸调 ``.is_symlink()``（由 ``tests/test_architecture_contracts.py`` 守卫）。
    """
    if path.is_symlink():
        return True
    isjunction = getattr(os.path, "isjunction", None)
    if callable(isjunction):
        return bool(isjunction(path))
    if sys.platform == "win32":
        try:
            st = os.lstat(path)
        except OSError:
            return False
        return bool(
            getattr(st, "st_reparse_tag", 0)
            == getattr(stat_mod, "IO_REPARSE_TAG_MOUNT_POINT", _IO_REPARSE_TAG_MOUNT_POINT)
        )
    return False


def reap_dangling_locks(directory: Path, *, min_age_seconds: float = 0.0, limit: int = 512) -> int:
    """回收**孤儿**锁文件（``<记录>.lock``），返回回收数。

    三条判据**全中**才删：① 同名记录（去掉 ``.lock`` 后的路径）已不存在；② 锁文件自身 mtime 早于
    ``min_age_seconds``；③ **当前无人持有**——用 ``timeout=0`` 的**非阻塞**排他加锁证明，拿不到即跳过
    （沿用 ``persist`` 的立场：不猜测、不凭 mtime 推断持有状态）。扫描与回收数都有上界（``limit``）。

    **残余竞态（如实记录，不是「已修好」）**：Windows 无法在持有句柄时 ``os.unlink``（打开的句柄会让
    unlink 报 ``PermissionError``），故先 close 再 unlink，其间有 µs 级窗口；POSIX 则在持有期内完成
    unlink。两种形态都仍需「写入方已打开旧 inode 但尚未加锁」与「第三个写入方落在同一窗口」同时成立，
    且对象必须是**孤儿** id（记录已被回收、锁年龄超过保留期）才会失效。触发概率极低、后果仅是该 id
    的一次并发写覆盖，故按低危接受；**要彻底消除需改变锁的落点协议**（每目录固定分桶锁，使锁文件数
    恒定、永不需回收），属独立设计决策，见活动台账同条目。
    """
    if not directory.is_dir():
        return 0
    cutoff = time.time() - max(min_age_seconds, 0.0)
    reaped = 0
    for entry in sorted(directory.iterdir()):
        if reaped >= limit:
            break
        name = entry.name
        if not name.endswith(_LOCK_SUFFIX):
            continue
        if is_link_or_junction(entry):
            # 与本项目其它 GC 同一立场（沙箱会话目录 / 编辑快照）：**符号链接 / junction 一律不动、绝不穿透**。
            # 回收 `*_suffix` 类文件时更要如此——删除链接会误伤"别人的"锁，跟随链接还会删到目标。
            logger.debug("Skipping symlink or junction while reaping dangling locks: %s", entry)
            continue
        record = entry.with_name(name[: -len(_LOCK_SUFFIX)])
        try:
            if record.exists() or not entry.is_file() or entry.stat().st_mtime > cutoff:
                continue
            fd = os.open(str(entry), os.O_RDWR)
        except OSError:
            continue

        acquired = False
        try:
            try:
                _acquire_lock(fd, 0.0)
                acquired = True
            except OSError:
                continue  # 有人持有 ⇒ 一定不是孤儿
            if sys.platform == "win32":
                _release_lock(fd)
                acquired = False
                os.close(fd)
                fd = -1
            entry.unlink()
            reaped += 1
        except OSError as exc:
            logger.debug("Unable to reap dangling lock %s: %s", entry, exc)
        finally:
            if acquired:
                _release_lock(fd)
            if fd >= 0:
                os.close(fd)
    return reaped


async def prune_entries_by_mtime(
    base: Path,
    *,
    retention_days: int,
    suffix: str | None = None,
    include_dirs: bool = False,
    min_interval_seconds: int = 0,
    stamp_root: Path | None = None,
) -> int:
    """按 mtime 回收 ``base`` 下的过期条目，返回删除数（``retention_days <= 0`` 时禁用）。

    这是「文件级产物回收」的唯一序列：守卫 → 跨进程节流 → **一次**批量扫描 → cutoff 判定
    → **一次**批量删除 → 打节流标记。sessions / logs / edit-snapshots 三类产物只差「后缀过滤」
    与「是否连目录一起删」，故共用本内核——
    :func:`scan_dir` 的批量 I/O 优化只有这一处落点（且任一处漏改即静默分叉）。

    ``suffix=None`` 不过滤后缀；``include_dirs=True`` 时目录也按 mtime 参与回收（文件与目录
    各计 1）。符号链接不特殊处理（``scan_dir`` 的 ``is_dir()`` 跟随链接），与内核化前各实现
    逐字一致。``stamp_root`` 语义见 :func:`prune_stamp_path`。

    不合并的兄弟实现（语义确属不同，**不是**漏改）：``RunStore.prune`` / ``ExecutionLedger.prune``
    判定的是「记录 + 配套锁 + 产物目录」多集合（后者还要读 JSON 判终态），``prune_sandbox_dirs``
    判活要连带直接子项且拒绝穿透符号链接。
    """
    if retention_days <= 0:
        return 0
    stamp = prune_stamp_path(base, stamp_root=stamp_root)
    if await asyncio.to_thread(stamp_is_recent, stamp, min_interval_seconds):
        return 0
    entries = await asyncio.to_thread(scan_dir, base)
    cutoff = time.time() - retention_days * 86_400
    files = [
        e.path
        for e in entries
        if not e.is_dir and e.mtime < cutoff and (suffix is None or e.path.name.endswith(suffix))
    ]
    dirs = [e.path for e in entries if e.is_dir and e.mtime < cutoff] if include_dirs else []
    deleted_files, deleted_dirs = await asyncio.to_thread(delete_entries, files, dirs)
    await asyncio.to_thread(touch_prune_stamp, stamp)
    return deleted_files + deleted_dirs


# ── 平台自适应文件锁 ──────────────────────────────────────────────

_LOCK_POLL_INTERVAL = 0.1
# 锁文件后缀（<记录>.lock）：写入路径按它建、回收路径按它认。
_LOCK_SUFFIX = ".lock"


def _poll_lock(try_once: Callable[[], None], timeout: float, retry_on: tuple[type[BaseException], ...]) -> None:
    """deadline 轮询拿锁：命中 ``retry_on`` 则睡一个轮询间隔后重试，到点仍失败抛 ``OSError``。"""
    deadline = time.monotonic() + timeout
    while True:
        try:
            try_once()
            return
        except retry_on:
            if time.monotonic() >= deadline:
                raise OSError(f"Failed to acquire file lock within {timeout}s")
            time.sleep(_LOCK_POLL_INTERVAL)


def _acquire_lock_posix(fd: int, timeout: float) -> None:
    """POSIX ``fcntl.flock`` 排他锁。"""
    import fcntl

    fcntl_mod: Any = fcntl  # typeshed 在 win32 上无 flock 属性，统一走 Any 避免平台差异

    def try_once() -> None:
        fcntl_mod.flock(fd, fcntl_mod.LOCK_EX | fcntl_mod.LOCK_NB)

    # 只重试 BlockingIOError（锁被占）；flock 的其他 OSError 原样上抛。
    _poll_lock(try_once, timeout, (BlockingIOError,))


def _acquire_lock_windows(fd: int, timeout: float) -> None:
    """Windows ``msvcrt.locking`` 排他锁。

    需确保文件至少 1 字节（``msvcrt.locking`` 要求非零长度），空文件先写哨兵字节。
    """
    import msvcrt

    # 经 Any 访问：msvcrt 是 Windows 专属模块，Linux 平台（CI 的 mypy 跑在 Ubuntu）
    # typeshed 不暴露其属性——与 :func:`_release_lock_posix` 的 fcntl 同法。
    msvcrt_mod: Any = msvcrt

    # 空文件写哨兵字节（msvcrt.locking 对 0 字节文件行为未定义）
    try:
        cur = os.lseek(fd, 0, os.SEEK_END)
        if cur == 0:
            os.write(fd, b"\x00")
    except OSError:
        pass

    def try_once() -> None:
        msvcrt_mod.locking(fd, msvcrt_mod.LK_NBLCK, 1)

    _poll_lock(try_once, timeout, (OSError,))


def _acquire_lock(fd: int, timeout: float) -> None:
    """平台自适应排他锁。"""
    if sys.platform == "win32":
        _acquire_lock_windows(fd, timeout)
    else:
        _acquire_lock_posix(fd, timeout)


def _release_lock_posix(fd: int) -> None:
    import fcntl

    fcntl_mod: Any = fcntl
    fcntl_mod.flock(fd, fcntl_mod.LOCK_UN)


def _release_lock_windows(fd: int) -> None:
    import msvcrt

    msvcrt_mod: Any = msvcrt  # Linux 平台下 typeshed 不暴露其属性（同 _acquire_lock_windows）
    try:
        msvcrt_mod.locking(fd, msvcrt_mod.LK_UNLCK, 1)
    except OSError:
        pass  # 文件可能已被关闭；静默忽略


def _release_lock(fd: int) -> None:
    """平台自适应释放锁。"""
    if sys.platform == "win32":
        _release_lock_windows(fd)
    else:
        _release_lock_posix(fd)


# ── 原子替换（Windows 读者兼容）──────────────────────────────────

_REPLACE_ATTEMPTS = 5
_REPLACE_BACKOFF = 0.02


def _is_windows_sharing_violation(exc: PermissionError) -> bool:
    """返回 *exc* 是否属于可重试的 Windows 共享/访问冲突。"""
    return sys.platform == "win32" and getattr(exc, "winerror", None) in {5, 32}


def _replace_with_retry(tmp: Path, path: Path) -> None:
    """替换同目录下的临时文件，遇到瞬时的 Windows 共享冲突则重试。"""
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            if not _is_windows_sharing_violation(exc) or attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_BACKOFF * (attempt + 1))


def _write_temp_text(path: Path, text: str) -> Path:
    """把文本写入唯一的临时兄弟文件，避免并发写入者互相顶替。"""
    fd, raw_tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, text=True)
    tmp = Path(raw_tmp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def _write_temp_bytes(path: Path, data: bytes) -> Path:
    """把字节写入唯一的临时兄弟文件，避免并发写入者互相顶替。"""
    fd, raw_tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(raw_tmp)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def _inherit_mode(tmp: Path, path: Path) -> None:
    """让临时文件继承目标文件的权限位（**仅**字节级原语用）。

    ``tempfile.mkstemp`` 建出来的是 ``0600``，而 ``os.replace`` 会用新 inode 顶掉旧文件 ⇒ 若不
    处理，一次原子写就会把用户原本的 ``0644`` 悄悄改成 ``0600``（权限面漂移）。POSIX 上按
    ``stat.S_IMODE`` 位复制；Windows 上 ``os.chmod`` 只能切只读位、真正的 ACL 随目录继承（同目录
    临时文件因此天然继承同一 ACL），故此处无害。
    """
    try:
        mode = path.stat().st_mode
    except OSError:
        return
    try:
        os.chmod(tmp, mode & 0o7777)
    except OSError:
        logger.debug("Cannot inherit permissions of %s", path, exc_info=True)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """原子写**字节**：同目录临时文件 → ``os.replace``（语义与 :func:`atomic_write_text` 同）。

    存在的理由是保真：文本模式会做行尾翻译（``\n`` ↔ ``os.linesep``），而「未修改行的字节不变」
    这类断言只能建立在字节读写之上。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _write_temp_bytes(path, data)
    try:
        _inherit_mode(tmp, path)
        _replace_with_retry(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


# ── 公开 API ─────────────────────────────────────────────────────


def atomic_write_text(
    path: Path,
    text: str,
    *,
    lock: bool = False,
    lock_timeout: float = 5.0,
) -> None:
    """原子写：同目录写临时文件 → ``os.replace`` 原子替换。

    ``os.replace`` 在同目录内为原子 rename（POSIX ``rename(2)`` / Windows
    ``MoveFileEx`` REPLACE_EXISTING 语义），避免 write 中途崩溃留下截断的目标文件。
    临时文件名为 ``<name>.tmp``——注意 ``glob("*.json")`` 不会匹配它。

    Parameters
    ----------
    lock:
        若为 True，写入前获取跨进程排他锁，防止并发写数据损坏。
        默认 False（单进程场景零开销）。
    lock_timeout:
        锁获取超时（秒）。超时抛 ``OSError``。仅在 ``lock=True`` 时有效。
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    lock_fd: int | None = None
    lock_path: Path | None = None

    if lock:
        lock_path = path.with_name(path.name + ".lock")
        lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
        try:
            _acquire_lock(lock_fd, lock_timeout)
        except BaseException:
            os.close(lock_fd)
            raise

    try:
        tmp = _write_temp_text(path, text)
        try:
            _replace_with_retry(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    finally:
        if lock and lock_fd is not None:
            try:
                _release_lock(lock_fd)
            except Exception:
                logger.debug("Failed to release lock on %s", path, exc_info=True)
            finally:
                os.close(lock_fd)
                # 注意：**写入路径刻意不删除** .lock 文件。删除锁文件存在经典竞态——进程 B 可能
                # 正在等待旧 inode 上的锁，进程 C 新建 .lock 并加锁成功，导致 B/C 的互斥失效。
                # 保留（Windows 侧含 1 字节哨兵）锁文件换取跨进程互斥的正确性。回收只走**两条**
                # 明确路径：① 与记录同批回收（runs → engine/store.py；ledger → engine/ledger.py）；
                # ② 孤儿锁回收 :func:`reap_dangling_locks`（同名记录已不存在 + 年龄超限 + 非阻塞
                # 加锁证明无人持有），由 ``SessionStore.prune`` 调用。


def atomic_update_text(path: Path, update: Callable[[str], tuple[str, R]], *, lock_timeout: float = 5.0) -> R:
    """在持有一把跨进程锁的前提下读取、更新并替换文本文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
    try:
        _acquire_lock(lock_fd, lock_timeout)
        try:
            current = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            current = ""
        replacement, result = update(current)
        tmp = _write_temp_text(path, replacement)
        try:
            _replace_with_retry(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        return result
    finally:
        try:
            _release_lock(lock_fd)
        finally:
            os.close(lock_fd)


class RollbackFailedError(Exception):
    """``verify`` 抛错**且回滚也失败**：磁盘上的内容已不是写入前的内容。

    回滚失败**必须**显式暴露而不是降级成一条 ``logger.error``：调用方否则无法区分「已还原」与
    「还原失败」——只能无条件宣称前者（活动台账 A14②：对直接调 API 的
    客户端是假话）。本类型是那条边界的显式出口：

        - ``__cause__``（``raise ... from``）是原来的 ``verify`` 异常；
        - :attr:`rollback_error` 是回滚失败的原因（调用方可据它给出可诊断的文案）。
    """

    def __init__(self, original: BaseException, rollback_error: BaseException) -> None:
        super().__init__(f"rollback failed: {rollback_error}")
        self.original = original
        self.rollback_error = rollback_error


class LockReplacedError(OSError):
    """锁文件在「取到锁」与「用锁」之间被换掉或被删掉（回收方 ``unlink`` 后有人重建 / 无人重建）。

    两种形态归同一个异常，因为对持有者而言是同一件事：手里这把锁锁的**不是当前路径上的锁**。
    新 inode 存在 ⇒ 「被换成另一个 inode」；文件连同 inode 一起没了（``path.stat()`` 抛
    ``FileNotFoundError``）⇒ 「被删掉」。

    继承 ``OSError`` 是刻意的：所有「拿不到锁」的既有处置（fail-closed / 跳过该 run）一字不改。
    单独成类的理由只有归因——「锁被占」与「锁文件被换掉」的成因完全相反（前者是别人正在跑，
    后者恰恰是**没人**在跑、只是回收与取锁撞了车），日志里混成一句会把人指向错的排查方向。
    """


def atomic_update_bytes(
    path: Path,
    update: Callable[[bytes | None], tuple[bytes, R]],
    *,
    verify: Callable[[bytes], None] | None = None,
    lock_timeout: float = 5.0,
) -> R:
    """Read, update, verify, and replace a **binary** file while holding one cross-process lock.

    与 :func:`atomic_update_text` 的三点差异都是「保真写」的硬需求，不是风格选择：

    1. **字节**进出：文本模式会做行尾翻译（``\\n`` ↔ ``os.linesep``），CRLF 的 ``.env`` 在 POSIX 上
       会被改写成 LF、纯 LF 文件在 Windows 上会被改写成 CRLF ⇒ 「未修改行的字节不变」不可能建立在
       会被翻译的读写之上。
    2. ``update`` 收到 ``None`` 表示**文件不存在**（文本版把它折叠成 ``""``，因而无法表达
       「客户端声明文件不存在」这类指纹判据）。
    3. ``verify`` 在**释放锁之前**收到刚写入的字节（可自行重新读盘做回读校验）；它抛错时刚写入的
       内容会被**还原**（文件原本不存在则删除）再把异常原样抛出。回读若放在解锁之后，与他人写入
       的竞态会把「回滚」变成「覆盖对方的修改」——把校验收进同一把锁是这一条的根因修复。
    4. **回滚本身也可能失败**（磁盘满 / 权限 / 只读介质）：那时抛 :class:`RollbackFailedError`
       （``__cause__`` = 原来的 ``verify`` 异常，``rollback_error`` = 回滚失败原因），**不**假装
       还原成功——调用方据此给出如实文案（活动台账 A14②）。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
    try:
        _acquire_lock(lock_fd, lock_timeout)
        try:
            current = path.read_bytes()
        except FileNotFoundError:
            current = None
        replacement, result = update(current)
        tmp = _write_temp_bytes(path, replacement)
        try:
            _inherit_mode(tmp, path)
            _replace_with_retry(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        if verify is not None:
            try:
                verify(replacement)
            except BaseException as verify_exc:
                try:
                    _restore_bytes(path, current)
                except OSError as restore_exc:
                    # 回滚失败**不是**内部细节：盘上已是中间态，调用方必须能如实上报；
                    # 日志照旧留一条，异常走显式的出口类型。
                    logger.error("Rollback failed for %s: %s", path, restore_exc)
                    raise RollbackFailedError(verify_exc, restore_exc) from verify_exc
                raise
        return result
    finally:
        try:
            _release_lock(lock_fd)
        finally:
            os.close(lock_fd)


def _restore_bytes(path: Path, previous: bytes | None) -> None:
    """还原 ``atomic_update_bytes`` 刚写下的内容：有原内容则原子写回，原本不存在则删除。"""
    if previous is None:
        path.unlink(missing_ok=True)
        return
    atomic_write_bytes(path, previous)


async def _wait_lock_worker(worker: asyncio.Future[R], *, on_cancel: Callable[[R], None] | None = None) -> R:
    """取消只打断本次等待。等线程交回 fd 后再清理，并保留首次取消。"""
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError as cancelled:
        # 每次 cancel 都会取消外层 shield，不能直接 await 底层 future。
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                continue
            except Exception:
                break  # 下方统一取回线程异常，包括取消与完成同时发生的情形。
        try:
            result = worker.result()
            if on_cancel is not None:
                on_cancel(result)
        except Exception as exc:
            raise cancelled from exc
        raise


@asynccontextmanager
async def file_lock(path: Path, *, timeout: float = 5.0) -> AsyncIterator[None]:
    """跨进程排他锁上下文管理器（平台自适应 flock / msvcrt.locking）。

    与 :func:`atomic_write_text(lock=True)` 的单文件写锁不同，本原语保护**一段**
    读改写临界区（如 goal 的「读 current 指针 → 推进 → 写 checkpoint / workflow.json /
    brief.md」）——per-file 锁覆盖不了「两个进程从同一状态各自推进后互相覆盖」的竞态。

    锁文件刻意保留不删（同 ``atomic_write_text`` 的 unlink 竞态论证）；advisory 锁随
    进程退出自动释放，crash 不留死锁。打开、获取、释放均在线程池执行。取消时等待当前操作结束
    再关闭 fd，获取阶段可能等到锁超时。未取消时锁超时抛 ``OSError``。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    loop = asyncio.get_running_loop()
    # open 返回前取消时，下面的 try 尚未接管 fd。
    fd = await _wait_lock_worker(
        loop.run_in_executor(None, os.open, str(path), os.O_CREAT | os.O_RDWR), on_cancel=os.close
    )
    try:
        await _wait_lock_worker(loop.run_in_executor(None, _acquire_lock, fd, timeout))
        # 取到锁还不够：POSIX 上等待者可能在我们（或回收方）unlink 之前就打开了旧 inode，
        # 此时手里这把锁锁的是**已被删除的文件**——同一路径下已有别人新建的文件与新的持有者，
        # 两侧同时「持有锁」正是互斥失效的形状。inode 对不上即按失败处理（fail-closed）。
        #
        # 「被换掉」与「被删掉」是同一个事实的两面，必须归同一个异常：前者还有新 inode 可比，
        # 后者连文件都没了（``path.stat()`` 抛 ``FileNotFoundError``）。落回通用 ``OSError`` 会让
        # 调用方把「没人跑、只是被回收方删了锁」误报成「正被另一执行者持有」（归因相反）。
        try:
            current = path.stat()
        except OSError as exc:
            raise LockReplacedError(f"Lock file was removed while acquiring {path}") from exc
        if not os.path.samestat(os.fstat(fd), current):
            raise LockReplacedError(f"Lock file was replaced while acquiring {path}")
    except BaseException:
        os.close(fd)
        raise
    try:
        yield
    finally:
        try:
            await _wait_lock_worker(loop.run_in_executor(None, _release_lock, fd))
        except Exception:
            logger.debug("Failed to release lock on %s", path, exc_info=True)
        finally:
            os.close(fd)


def retire_lock(path: Path, retire: Callable[[], bool]) -> bool:
    """持锁跑一次回收判定，判定通过则连锁文件一起 ``unlink``；返回「这条锁是否被回收」。

    存在的理由：回收锁文件本身要先拿到那把锁。不拿就 unlink，会让「持有者仍锁着旧 inode」与
    「下一个执行者 open 出同路径新文件」同时成立——互斥从那一刻起失效，而且失效在最糟的时刻
    （有 run 正在跑）。

    两条必须守住的口径：

    - **拿不到就抛 ``OSError``，不是返回 ``False``**（``timeout=0``）：调用方是后台 prune / 删除
      路径，没有等一次完整 run 的收益。``False`` 专指「锁拿到了，但 ``retire`` 判定不批准」——
      两者成因相反（有主 / 没主但不该删），调用方必须分开处置：``RunStore._retire_run`` 把异常
      按「一条都不删」收口，迁移脚本把异常记成「这把锁仍被持有」。
    - **判定在锁里做**：``retire`` 回调负责「记录真的过期了吗 / 记录真的没了吗」，它拿到的是
      「此刻没有人持有这把锁」这个事实，所以判定与 unlink 之间不存在窗口。

    平台差异只有一处：POSIX 能在持锁状态下 unlink；Windows 上只要有人打开着文件就删不掉，
    只能先放锁再删——那里由 OS 兜底（删不掉就抛错），成功与否如实返回。``samestat`` 复核放在
    判定之前：open 到 flock 之间文件可能已被换掉（新 inode）或已经被删掉（``path.stat()`` 抛
    ``FileNotFoundError``），两种都说「这次锁的不是当前那个 inode」⇒ 一律不动、返回 ``False``
    （不声称回收：谁删的不确定，少记一次计数无害）。
    """
    fd = os.open(path, os.O_CREAT | os.O_RDWR)
    try:
        _acquire_lock(fd, 0.0)
        try:
            current = path.stat()
        except OSError:
            logger.debug("retire_lock: %s vanished between open and lock; leaving it alone", path)
            return False
        if not os.path.samestat(os.fstat(fd), current):
            logger.debug("retire_lock: %s replaced between open and lock; leaving it alone", path)
            return False
        if not retire():
            return False
        if sys.platform != "win32":
            path.unlink()
            return True
    finally:
        os.close(fd)
    # Windows 拒绝 unlink 仍被任何进程打开着的文件：先关 fd（上面的 finally）再删。
    path.unlink()
    return True


def load_json_model(path: Path, model_cls: type[T]) -> T | None:
    """容错读：``read_text`` → ``json.loads`` → ``model_cls.model_validate``。

    文件缺失（``FileNotFoundError``）静默返回 None——属正常情况（首次 acquire / 尚无记录），
    不计为错误。其余读 / 解析 / 校验失败（``OSError`` / ``ValueError`` / ``JSONDecodeError`` /
    ``ValidationError``）记 ``logger.error`` 并返回 None，不向调用方抛——单条坏记录不应
    中断整个 run。

    ``ValueError`` 覆盖 ``UnicodeDecodeError``（``read_text(encoding="utf-8")`` 在文件编码
    损坏时抛出），此前仅捕获 ``OSError`` 漏掉了该路径（P1-23）。
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.error("Failed to read JSON from %s: %s", path, exc)
        return None
    try:
        return model_cls.model_validate(payload)
    except ValidationError as exc:
        logger.error("Failed to validate %s from %s: %s", model_cls.__name__, path, exc)
        return None
