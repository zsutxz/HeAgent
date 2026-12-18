"""调度 / 长时任务的幂等与租约账本（ledger）。

本模块属于 ``engine/`` 运行时治理层（见 ``docs/frame/engine.md`` 4.12）。``ExecutionLedger`` 以
**幂等键**为粒度防止同一工作被重复执行，并把进行中的执行以**租约**（lease）占位，避免并发
重复。记录写到 ``<data_root>/ledger/<sha1(key)>.json``。

两类使用场景：

- **AgentLoop._execute_one**（P4）：key = ``run_id:call.id``。在 window_reset（上下文压缩）
  后模型可能重发相同 ``tool_call.id``；账本使 COMPLETED 的调用短路返回缓存、避免重复执行。
  工具在途期间由 ``agent/tool_execution._renew_ledger_lease`` 周期续租——工具可跑数分钟
  （``shell`` 超时上限），固定租约不足以覆盖，续租是「未过期 RUNNING 即真在途」的前提。
- **cron 调度**：key = ``cron:{job_id}:{分钟时间戳}``，经 acquire / complete / fail 防同一
  逻辑分钟的 job 被重复执行（租约靠 ``lease_seconds`` 设足覆盖执行）。``heartbeat`` 亦可
  由上层长时 job_runner 周期调用续租（同工具在途续租的用法）。

在途续租与 audit-only 记账的配对原语（:func:`renew_lease_while_active` /
:class:`LedgerAudit`，A28）在本模块单点定义：``agent/tool_execution`` 的工具在途续租与
``ToolExecutor.execute`` 的 audit-only 模式都落在这里，不再各持一份
acquire→execute→complete/fail 配对拷贝。

过期记录由 :meth:`prune` 按保留期自动清理（``EngineContainer.prune_ledger_once`` 在全新 run
启动时触发）：保留期外的终态死记录（``COMPLETED``/``FAILED``）与过期孤儿 ``RUNNING`` 才删，
未过期 ``RUNNING``（在途）保留；保留期内不清理。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
import weakref
from contextlib import asynccontextmanager, nullcontext, suppress
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

from heagent.engine.context import iso_now
from heagent.pub.exceptions import LedgerError
from heagent.pub.persist import (
    atomic_write_text,
    file_lock,
    load_json_model,
    prune_stamp_path,
    reap_dangling_locks,
    retire_lock,
    scan_dir,
    stamp_is_recent,
    touch_prune_stamp,
)
from heagent.pub.safe_logging import safe_log
from heagent.pub.workspace import WorkspacePaths

logger = logging.getLogger(__name__)

# ── prune 进度日志间隔 ───────────────────────────────────────────
_PRUNE_PROGRESS_INTERVAL = 500  # 每处理 500 个文件打一次 info 日志


# 写时复制，子任务继承创建时的代次。未继承或已淘汰的键没有隐式写权限。
_CLAIM_LIMIT = 4096
_Slot = tuple[object, str]
_ClaimSnapshot = MappingProxyType[_Slot, tuple[str, weakref.ReferenceType[asyncio.Task[Any]]]]
_CLAIMS: ContextVar[_ClaimSnapshot] = ContextVar("ledger_claims", default=MappingProxyType({}))


class ExecutionStatus(StrEnum):
    """账本中记录的执行状态。"""

    RUNNING = "running"  # 进行中（持有租约）
    COMPLETED = "completed"  # 已成功完成（幂等短路依据）
    FAILED = "failed"  # 已失败


class ExecutionRecord(BaseModel):
    """以幂等键索引的持久化执行记录。"""

    # 幂等键（业务侧给出，如 ``run_id:call.id``）。
    key: str
    # 作用域分组（如 cron job 名）；用于 list_records 排序。
    scope: str = ""
    status: ExecutionStatus = ExecutionStatus.RUNNING
    # 关联的 run_id（便于跨表查询）。
    run_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    started_at: str = Field(default_factory=iso_now)
    updated_at: str = Field(default_factory=iso_now)
    # 完成时间（COMPLETED / FAILED 时置）。
    finished_at: str | None = None
    # 租约过期时间；RUNNING 期间有效，完成后清空。
    lease_expires_at: str | None = None
    # 每次成功占用生成独立代次，旧记录缺失时沿用原协议。
    claim_id: str | None = None
    # 失败原因（FAILED 时置）。
    error: str | None = None


class LedgerClaim(BaseModel):
    """尝试获取一个幂等键的结果。"""

    # 是否成功占用（True = 调用方可执行；False = 已完成或租约活跃，应短路）。
    acquired: bool
    # 未占用时的原因（如 "already completed" / "lease active"）。
    reason: str = ""
    record: ExecutionRecord


# ── 日期比较辅助 ─────────────────────────────────────────────────
# 存储的时间戳来源混杂：``iso_now()``（engine/context.py）实为 naive **本地**时间（与
# lease/prune 判定用的 naive UTC 混基准，UTC+8 下保留期偏 ±8h——已知偏差挂账
# audit-2026-11-27 G9）；另测试/外部可能用 ``.isoformat()`` 输出 aware（带 +00:00）。
# Python 禁止 naive 与 aware 直接比较（TypeError）——统一 strip tzinfo 后再比。


def _parse_iso_to_naive(raw: str) -> datetime:
    """``datetime.fromisoformat`` → naive UTC（strip 现有 tzinfo）。"""
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt


# ── 账本 ─────────────────────────────────────────────────────────


def _lease_deadline(lease_seconds: int) -> str:
    """租约到期时刻（ISO，naive UTC，**微秒精度**）。

    精度必须到微秒：判定侧（``_is_lease_active`` / ``_is_path_stale``）拿微秒精度的
    ``datetime.now(tz=UTC)`` 比较；若这里按秒截断，记录的实际有效期就变成「到下一个整秒边界
    为止」——最多 1s、最少 0s。1s 量级租约（``_LEDGER_LEASE_SECONDS=1`` 的测试场景）下等于把
    窗口吃掉一半以上，续租稍晚即被判成「过期 RUNNING 孤儿」而删掉（实测：整套测试约半数概率红）。
    生产 120s 租约下截断虽只占 <1%，语义同样是错的——记录报的到期时刻比实际早。
    """
    return (datetime.now(tz=UTC) + timedelta(seconds=lease_seconds)).isoformat(timespec="microseconds")


class ExecutionLedger:
    """JSON 文件后端、防重复执行的幂等账本。

    新记录以成功获取时的代次校验写入。失去持有权时 complete / fail 返回当前记录，
    heartbeat 返回 None。旧记录没有代次，直到下一次成功获取前保持原有语义。
    成功获取的任务及随后继承其上下文的任务可隐式回写。子任务获取不会授权父任务，
    包括 gather / wait_for 的调用方。未继承代次的调用方须先核对 acquired，再在每次
    写入时传入获胜方的 record.claim_id。失败结果也包含当前代次，不能将其用作授权。
    """

    def __init__(self, base_dir: str | None = None) -> None:
        # 账本根目录；缺省 = 当前项目运行态数据根下的 ledger/（``WorkspacePaths.ledger``），按需在 _save() 时创建。
        self._base = Path(base_dir) if base_dir is not None else WorkspacePaths.from_root(Path.cwd()).ledger
        # 进程内互斥：串行化 acquire/complete/fail/heartbeat 的「读-改-写」，避免并发
        # 同 key（如 LLM 重发 dup tool_call.id 经 gather）的 TOCTOU 互斥失效。
        # 仅进程内有效；跨进程共享同一 ledger 目录须 OS 级文件锁兜底。
        self._lock = asyncio.Lock()
        # 跨进程文件锁开关（经 EngineContainer.enable_file_locks 注入）。
        self._enable_locks: bool = False
        self._identity = object()

    def _remember(self, key: str, claim_id: str) -> None:
        task = asyncio.current_task()
        if task is None:
            return
        claims = dict(_CLAIMS.get())
        slot = (self._identity, key)
        claims.pop(slot, None)
        if len(claims) >= _CLAIM_LIMIT:
            del claims[next(iter(claims))]
        claims[slot] = (claim_id, weakref.ref(task))
        _CLAIMS.set(MappingProxyType(claims))

    def _bound_claim(self, key: str, claim_id: str | None) -> str | None:
        if claim_id is not None:
            return claim_id
        binding = _CLAIMS.get().get((self._identity, key))
        return binding[0] if binding else None

    def _owns(self, record: ExecutionRecord, claim_id: str | None) -> bool:
        return self._bound_claim(record.key, claim_id) == record.claim_id

    def _release(self, key: str) -> None:
        snapshot = _CLAIMS.get()
        slot = (self._identity, key)
        if slot in snapshot:
            remaining = dict(snapshot)
            del remaining[slot]
            _CLAIMS.set(MappingProxyType(remaining))

    def _reject_competitor(self, record: ExecutionRecord) -> None:
        # 本任务重复查询自己的占用仍可完成。子任务主动竞争失败则撤销继承的权限。
        binding = _CLAIMS.get().get((self._identity, record.key))
        if binding and (binding[0] != record.claim_id or binding[1]() is not asyncio.current_task()):
            self._release(record.key)

    # ── 公开 API ─────────────────────────────────────────────────

    async def acquire(
        self,
        key: str,
        *,
        scope: str = "",
        lease_seconds: int = 120,
        metadata: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> LedgerClaim:
        """尝试占用一个幂等键。

        短路规则（返回 acquired=False）：
        - 该键已 COMPLETED → ``already completed``（幂等命中，不应重复执行）；
        - 该键 RUNNING 且租约未过期 → ``lease active``（并发重复，应放弃）。

        否则（无记录 / 已失败 / 租约已过期）→ 置 RUNNING、设新租约、返回 acquired=True。
        """
        async with self._mutation(key):
            existing, _ = await asyncio.to_thread(self._read_for_update, key, acquiring=True)
            if existing is not None:
                if existing.status == ExecutionStatus.COMPLETED:
                    self._release(key)
                    return LedgerClaim(acquired=False, reason="already completed", record=existing)
                if existing.status == ExecutionStatus.RUNNING and self._is_lease_active(existing):
                    self._reject_competitor(existing)
                    return LedgerClaim(acquired=False, reason="lease active", record=existing)
                record = existing.model_copy(deep=True)
            else:
                record = ExecutionRecord(key=key, scope=scope)

            now = iso_now()
            record.scope = scope
            record.status = ExecutionStatus.RUNNING
            record.run_id = run_id
            claim_id = uuid4().hex
            record.claim_id = claim_id
            record.started_at = now
            record.updated_at = now
            record.finished_at = None
            record.error = None
            record.metadata = dict(metadata or {})
            record.lease_expires_at = _lease_deadline(lease_seconds)
            # 先隔离旧代。第二次写入失败或取消也不得回滚凭证、重新授权旧持有者。
            await self._write(self._claim_path(key), self._credential(key, claim_id))
            await self._save(record)
            self._remember(key, claim_id)
            return LedgerClaim(acquired=True, record=record)

    async def complete(
        self,
        key: str,
        *,
        metadata: dict[str, Any] | None = None,
        recreate_if_missing: bool = False,
        claim_id: str | None = None,
    ) -> ExecutionRecord:
        """标记一个键为 COMPLETED（幂等短路的最终态）。

        仅在记录已存在且状态为 RUNNING 时操作（P1-8 修复：防止误调 complete("wrong_key")
        凭空创建记录，导致该 key 被永久阻塞）——**该严格语义是默认行为**。

        ``recreate_if_missing=True`` 时开一档**容错完成**，仅供工具调用这条链路使用
        （``agent/tool_execution._record_ledger_outcome``）：记录若在工具在途期间被别的
        进程 prune 掉（长时调用跑超租约、crash 后租约过期被清），就按「本次执行确实完成了」
        重建为 COMPLETED——否则模型重发同一 ``tool_call.id`` 时会**重复执行有副作用的工具**，
        幂等缓存的意义就没了。同为已 COMPLETED 的记录也算幂等命中（不报错）。
        两种容错都可在日志中观察到（重建记 warning，已 COMPLETED 幂等命中记 debug）。
        """
        async with self._mutation(key):
            record, generation = await asyncio.to_thread(self._read_for_update, key)
            if record is None:
                if not recreate_if_missing:
                    raise LedgerError(await self._missing_record_message("complete", key))
                if self._bound_claim(key, claim_id) != generation:
                    raise LedgerError(f"Cannot recreate key {key!r}: claim mismatch")
                now = iso_now()
                logger.warning(
                    "ledger record %r vanished before completion; recreating as COMPLETED to keep idempotency",
                    key,
                )
                record = ExecutionRecord(
                    key=key,
                    claim_id=generation,
                    status=ExecutionStatus.COMPLETED,
                    metadata=dict(metadata or {}),
                    started_at=now,
                    updated_at=now,
                    finished_at=now,
                )
                await self._save(record)
                return record
            if record.status == ExecutionStatus.COMPLETED and recreate_if_missing:
                logger.debug("ledger record %r already COMPLETED; treating as idempotent", key)
                return record
            if record.status != ExecutionStatus.RUNNING:
                raise RuntimeError(f"Cannot complete key {key!r}: current status is {record.status.value}")
            if not self._owns(record, claim_id):
                return record
            record.status = ExecutionStatus.COMPLETED
            record.updated_at = iso_now()
            record.finished_at = record.updated_at
            record.lease_expires_at = None
            if metadata is not None:
                record.metadata = dict(metadata)
            await self._save(record)
            return record

    async def acknowledge_cleanup(self, key: str, *, claim_id: str) -> None:
        """外部清理完成后，允许按保留期回收该代的完成记录。"""
        async with self._mutation(key):
            record, _ = await asyncio.to_thread(self._read_for_update, key)
            if record is None or record.status != ExecutionStatus.COMPLETED or record.claim_id != claim_id:
                return
            if record.metadata.pop("cleanup_pending", None) is not None:
                await self._save(record)

    async def fail(
        self, key: str, error: str, *, metadata: dict[str, Any] | None = None, claim_id: str | None = None
    ) -> ExecutionRecord:
        """标记一个键为 FAILED 并记录错误（FAILED 可被后续 acquire 重新占用）。

        已完成时原样返回，避免迟到的失败覆盖成功结果；不存在则抛错（P1-8 修复：防止凭空创建记录）。
        """
        async with self._mutation(key):
            record, _ = await asyncio.to_thread(self._read_for_update, key)
            if record is None:
                raise LedgerError(await self._missing_record_message("fail", key))
            if record.status == ExecutionStatus.COMPLETED or not self._owns(record, claim_id):
                return record
            record.status = ExecutionStatus.FAILED
            record.updated_at = iso_now()
            record.finished_at = record.updated_at
            record.lease_expires_at = None
            record.error = error
            if metadata is not None:
                record.metadata = dict(metadata)
            await self._save(record)
            return record

    async def heartbeat(
        self, key: str, *, lease_seconds: int = 120, claim_id: str | None = None
    ) -> ExecutionRecord | None:
        """为进行中的记录续租；非 RUNNING（已完成 / 失败 / 不存在）返回 None。

        唯一调用方是工具在途续租（``agent/tool_execution._renew_ledger_lease``）：返回
        ``None`` 即「无需再续租」（记录已终态或被 prune 清掉），调用方应停止续租但不能
        据此判定工具失败——账本只是幂等缓存。
        """
        async with self._mutation(key):
            record, _ = await asyncio.to_thread(self._read_for_update, key)
            if record is None or record.status != ExecutionStatus.RUNNING or not self._owns(record, claim_id):
                return None
            record.updated_at = iso_now()
            record.lease_expires_at = _lease_deadline(lease_seconds)
            await self._save(record)
            return record

    async def get(self, key: str) -> ExecutionRecord | None:
        """按幂等键加载一条记录；不存在或损坏则返回 None。"""
        return await asyncio.to_thread(load_json_model, self._path(key), ExecutionRecord)

    async def _missing_record_message(self, action: str, key: str) -> str:
        """``complete``/``fail`` 找不到记录时的错误文案——区分「真不存在」与「存在但读不出来」。

        后者（文件在、但 JSON 损坏 / 被截断）报成 ``non-existent key`` 会把一条
        可诊断的 I/O 事故伪装成「键写错了」。文件存在即如实说明。
        """
        exists = await asyncio.to_thread(self._path(key).exists)
        if exists:
            return f"Cannot {action} key {key!r}: record exists but is unreadable (corrupt JSON?)"
        return f"Cannot {action} non-existent key: {key!r}"

    async def list_records(self) -> list[ExecutionRecord]:
        """返回全部已知记录（按 (scope, key) 排序）；损坏文件跳过不中断。

        P1-23 加固：逐文件 try/except + >500 条时输出进度日志（防假死）。
        """
        if not await asyncio.to_thread(self._base.exists):
            return []
        paths = await asyncio.to_thread(lambda: list(self._base.glob("*.json")))
        total = len(paths)
        records: list[ExecutionRecord] = []
        for i, path in enumerate(paths):
            if i > 0 and i % _PRUNE_PROGRESS_INTERVAL == 0:
                logger.info("list_records: scanned %d/%d files, %d valid so far", i, total, len(records))
            try:
                record = await asyncio.to_thread(load_json_model, path, ExecutionRecord)
            except Exception:
                logger.debug("list_records: unhandled error on %s; skipping", path, exc_info=True)
                continue
            if record is not None:
                records.append(record)
        if total >= _PRUNE_PROGRESS_INTERVAL:
            logger.info("list_records: done — %d valid out of %d files", len(records), total)
        return sorted(records, key=lambda r: (r.scope, r.key))

    # ── 内部 ─────────────────────────────────────────────────────

    @asynccontextmanager
    async def _mutation(self, key: str) -> AsyncIterator[None]:
        """实例锁在外，按键的文件锁覆盖从读取到原子替换的全过程。"""
        guard = file_lock(self._path(key).with_suffix(".json.lock")) if self._enable_locks else nullcontext()
        async with self._lock, guard:
            yield

    def _claim_path(self, key: str) -> Path:
        # 终态凭证与记录一起回收，运行中记录被清理后仍可在保留期内补写。
        return self._path(key).with_suffix(".claim")

    @staticmethod
    def _credential(key: str, claim_id: str) -> str:
        checksum = hashlib.sha256(f"{key}\0{claim_id}".encode()).hexdigest()
        return f"{claim_id}:{checksum}"

    def _read_for_update(self, key: str, *, acquiring: bool = False) -> tuple[ExecutionRecord | None, str | None]:
        """持锁严格读取。只有文件确实缺失才允许按无历史处理。"""
        credential_error: Exception | None = None
        try:
            text = self._claim_path(key).read_text(encoding="utf-8")
        except FileNotFoundError:
            generation = None
        except (OSError, ValueError) as exc:
            # 凭证读不出：先按无凭证继续读记录，能不能放行由记录自身状态裁决。
            generation, credential_error = None, exc
        else:
            generation = text.partition(":")[0]
            if not re.fullmatch(r"[0-9a-f]{32}", generation) or text != self._credential(key, generation):
                generation, credential_error = None, LedgerError(f"Invalid ledger credential for {key!r}")

        try:
            record = ExecutionRecord.model_validate_json(self._path(key).read_bytes())
        except FileNotFoundError:
            if credential_error is not None:
                raise LedgerError(f"Invalid ledger credential for {key!r}") from credential_error
            return None, generation
        except (OSError, ValueError) as exc:
            raise LedgerError(f"Cannot update key {key!r}: record exists but is unreadable (corrupt JSON?)") from exc
        if record.key != key:
            raise LedgerError(f"Ledger record key mismatch for {key!r}")
        if generation is None and record.claim_id is not None:
            retryable = record.status == ExecutionStatus.FAILED or (
                record.status == ExecutionStatus.RUNNING and not self._is_lease_active(record)
            )
            # 凭证缺失（非损坏）的 COMPLETED 记录自证终态：信任记录返回幂等命中，
            # 不让备份/迁移漏拷凭证把已完成的幂等键永久锁死。
            trusted = record.status == ExecutionStatus.COMPLETED and credential_error is None
            if not acquiring or not (retryable or trusted):
                if credential_error is not None:
                    raise LedgerError(f"Invalid ledger credential for {key!r}") from credential_error
                raise LedgerError(f"Missing ledger credential for {key!r}")
        if generation is not None and generation != record.claim_id:
            # 凭证替换后进程可能在写记录之前退出。仅允许重新获取本来就可接管的记录。
            retryable = record.status == ExecutionStatus.FAILED or (
                record.status == ExecutionStatus.RUNNING and not self._is_lease_active(record)
            )
            if not acquiring or not retryable:
                raise LedgerError(f"Ledger generation mismatch for {key!r}")
        return record, generation

    async def _save(self, record: ExecutionRecord) -> None:
        """把一条记录原子写到磁盘（tmp + os.replace，防崩溃留半截）。"""
        payload = record.model_dump(mode="json")
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        terminal = record.key if record.status != ExecutionStatus.RUNNING else None
        await self._write(self._path(record.key), text, release_key=terminal)

    async def _write(self, path: Path, text: str, *, release_key: str | None = None) -> None:
        # 外层已负责互斥，不重复取锁。取消续租不会停止写线程，须等它退出再放锁。
        # 直接持有执行器 Future。关闭循环时会取消所有 Task，to_thread 的包装任务
        # 即使已取消，工作线程也可能仍在替换文件。保留 to_thread 的上下文传播。
        write = asyncio.get_running_loop().run_in_executor(None, copy_context().run, atomic_write_text, path, text)
        try:
            await asyncio.shield(write)
        except asyncio.CancelledError:
            # 清理期间仍可能再次收到取消请求，wait 不向执行器传播取消。
            while not write.done():
                with suppress(asyncio.CancelledError):
                    await asyncio.wait({write})
            if not write.cancelled():
                if (error := write.exception()) is not None:
                    logger.warning("Ledger write failed during cancellation", exc_info=error)
                elif release_key is not None:
                    self._release(release_key)
            raise
        if release_key is not None:
            self._release(release_key)

    def _path(self, key: str) -> Path:
        """幂等键 → 文件路径：用 sha1(key) 命名，规避 key 中的路径分隔符 / 特殊字符。"""
        # usedforsecurity=False：本哈希只用于「幂等键 → 文件名」的命名（非安全用途），
        # 如实标注可让 Bandit B324 放行，并规避 FIPS 模式下 SHA1 被禁导致的落盘失败。
        digest = hashlib.sha1(key.encode("utf-8"), usedforsecurity=False).hexdigest()
        return self._base / f"{digest}.json"

    @staticmethod
    def _is_lease_active(record: ExecutionRecord) -> bool:
        """租约是否仍有效（RUNNING 且租约未过期）。

        比对前统一经 ``_parse_iso_to_naive`` 去 tzinfo——存储来源混用 naive/aware，
        Python 禁止混比（TypeError）。
        """
        if not record.lease_expires_at:
            return True  # 无租约视为永久有效
        return _parse_iso_to_naive(record.lease_expires_at) > datetime.now(tz=UTC).replace(tzinfo=None)

    # ── prune（轻量文件路径直走，不 load 全量 Pydantic）─────────

    async def prune(self, *, retention_days: int, before: datetime | None = None, min_interval_seconds: int = 0) -> int:
        """删除过期记录，返回删除数。``retention_days <= 0`` 时直接返回 0（禁用清理）。

        ``min_interval_seconds > 0`` 时加一层**跨进程节流**（见 ``persist.stamp_is_recent``）：
        距上次清理不足该间隔直接返回 0，避免每次 CLI 启动重扫万级目录。

        删除：``COMPLETED``/``FAILED`` 中 ``finished_at`` 早于 cutoff 的终态死记录，
        一次性任务仍待同步成功状态时保留完成记录。终态凭证随记录回收，过期运行记录
        的凭证从清理时起再保留一个保留期，以允许最后一个持有者补写结果。
        另清理 ``RUNNING`` 且租约已过期的孤儿。**在途记录能存活的前提是有调用方周期续租**
        （``agent/tool_execution._renew_ledger_lease`` 覆盖工具在途；无续租的长任务
        跑超 ``lease_seconds`` 后仍会被判为孤儿——这是有意取舍，见 :meth:`heartbeat`）。
        保留：未过期 ``RUNNING``（在途，防误删导致重复执行副作用工具）。

        P1-23：不经 ``list_records``（逐条 Pydantic ``model_validate``），
        用轻量 ``json.loads`` 判定过期性。有代次但缺少独立凭证的记录始终保留。
        单条 JSON 解析 / 删除失败不中断整批。

        万级文件性能：扫描、判定、删除各占**一次**线程跳转
        （``persist.scan_dir`` + ``_is_path_stale`` + ``_delete_stale``）；单次 prune 约
        1s 量级（2 万条实测）。
        """
        if retention_days <= 0:
            return 0
        stamp = prune_stamp_path(self._base)
        if await asyncio.to_thread(stamp_is_recent, stamp, min_interval_seconds):
            return 0
        cutoff = before if before is not None else datetime.now(tz=UTC) - timedelta(days=retention_days)
        cutoff_naive = cutoff.replace(tzinfo=None)

        if not await asyncio.to_thread(self._base.exists):
            return 0
        entries = await asyncio.to_thread(scan_dir, self._base)
        paths = [e.path for e in entries if not e.is_dir and e.path.name.endswith(".json")]
        total = len(paths)

        # 判定与删除各占**一次**线程跳转（不在事件循环里阻塞、也不逐条起线程）：
        # 逐条 `await asyncio.to_thread(...)` 在万级文件下仅线程跳转就要数秒（实测 2 万条 9.7s），
        # 且 `read_text` 直接放在协程里会阻塞整个事件循环。
        stale = await asyncio.to_thread(_find_stale_paths, paths, cutoff_naive)
        async with self._lock:
            deleted = await asyncio.to_thread(_delete_stale, stale, cutoff_naive)
        # 用实际保留期计算孤立凭证的恢复窗口。before 只控制记录筛选。
        expiry = time.time() - retention_days * 86_400
        records = set(paths)
        orphans = [
            e.path
            for e in entries
            if not e.is_dir
            and e.mtime <= expiry
            and re.fullmatch(r"[0-9a-f]{40}\.claim", e.path.name)
            and e.path.with_suffix(".json") not in records
        ]
        if orphans:
            async with self._lock:
                await asyncio.to_thread(_reap_orphan_claims, orphans, expiry)
        # 无主锁的第二条回收通道（L6b）：记录已不在、锁自身也超过保留期的 ``.json.lock``。
        # 没有这一步，``_retire_record`` 里锁 unlink 失败（Windows 共享冲突）留下的锁文件
        # **永远不再被任何一次扫描命中**——候选只由记录驱动，记录已经没了。
        reaped = await asyncio.to_thread(reap_dangling_locks, self._base, min_age_seconds=retention_days * 86_400)
        if reaped:
            logger.debug("ledger prune: reaped %d dangling lock file(s)", reaped)
        await asyncio.to_thread(touch_prune_stamp, stamp)
        if total >= _PRUNE_PROGRESS_INTERVAL:
            logger.info("ledger prune: done — deleted %d stale of %d files", deleted, total)
        return deleted


# ── 在途续租 + audit-only 记账（engine 自有的配对原语）─────────────────


async def renew_lease_while_active(
    ledger: ExecutionLedger,
    key: str,
    *,
    lease_seconds: int = 120,
    interval_seconds: float = 40,
    on_tick: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """执行在途期间周期续租，直到被调用方取消（或记录已消失 / 已终态）。

    租约过期后任何进程的 ``prune`` 都会把 ``RUNNING`` 记录当孤儿删掉（「租约过期 =
    真孤儿」的 prune 前提），故长时执行必须保活。尽力而为：``heartbeat`` 返回 ``None``
    （已终态 / 被清）或续租 I/O 故障都只记 warning、不抛错——保不住记账键绝不能打断
    正在跑的执行。间隔取租约的 1/3，保证单个心跳周期内的时钟抖动 / 事件循环排队不会
    让租约在两次续期之间过期；实现刻意用 ``asyncio.sleep`` 循环（间隔远大于单次落盘
    耗时，无漂移累积之忧）。

    ``on_tick`` 是**可选附带动作**：每次续租成功后调用一次，供调用方把「还在干活」这条事实
    同步到别处（生产用它刷新 run 快照心跳，见 ``RunStore.heartbeat``）。它与续租互不牵连——
    附带动作抛错只记 debug 后继续下一轮，保活仍是本函数唯一的职责。

    调用方：``agent/tool_execution``（工具在途，同名缝包装 ``_renew_ledger_lease`` 是
    既有测试缝）与 :class:`LedgerAudit`（engine 自有审计在途）。
    """
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            record = await ledger.heartbeat(key, lease_seconds=lease_seconds)
        except Exception:
            # 注意 CancelledError 是 BaseException，不会被这里吞掉——取消续租任务
            # （调用方的 finally）仍按取消语义退出。
            safe_log(logger, logging.WARNING, "Ledger lease renewal failed for %s; will retry", key, exc_info=True)
            continue
        if record is None:
            # 记录已被清理（或已终态）：续租已无意义，退出让回写路径去报告。
            safe_log(logger, logging.WARNING, "Ledger record %s vanished while the execution was in flight", key)
            return
        if on_tick is not None:
            try:
                await on_tick()
            except Exception:
                # 附带动作（如刷新 run 心跳）失败只降级该信号，不打断续租。
                safe_log(logger, logging.DEBUG, "Lease renewal side action failed for %s", key, exc_info=True)


@dataclass(slots=True)
class LedgerAudit:
    """audit-only 记账规格（A28）：acquire → 在途续租 → complete/fail，**不做幂等去重**。

    与 ``agent/tool_execution`` 的幂等闸门（缓存命中会短路执行）不同，audit-only 的
    acquire 结果**从不**改变执行：命中「already completed」也照常执行，只是不改写那条
    记录——审计是旁路，重跑是显性请求。所有台账故障只记 warning，绝不影响执行结果
    （观测不得改变业务控制流）。落点是 ``ToolExecutor.execute(audit=...)``：配对序列归
    engine 所有，入口层只构造本规格（scope / 键 / 元数据），不再手写 acquire→execute→
    complete/fail（A28 收敛第三份拷贝）。
    """

    ledger: ExecutionLedger
    # 幂等键（如 ``goal-verify:{call.id}``，含唯一 id 即天然不去重）。
    key: str
    scope: str = ""
    # 初始租约长度：须覆盖执行的本地上界（续租只是在途保活，不是静态超时的替代）。
    lease_seconds: int = 120
    # acquire 时的初始 metadata（审计主键，如 {"command": ...}）。
    metadata: dict[str, Any] = field(default_factory=dict)
    # 执行结果的审计派生（如 outcome 分类）。complete 的 metadata = 初始 metadata +
    # 本回调产物 + duration_ms（complete 是整体替换语义，见 :meth:`ExecutionLedger.complete`）。
    result_metadata: Callable[[Any], dict[str, Any]] | None = None
    # 在途续租间隔；缺省取租约的 1/3（与工具在途续租同一抖动容忍口径）。
    renew_interval_seconds: float | None = None

    async def run(self, execute: Callable[[], Awaitable[Any]]) -> Any:
        """罩住一次执行：抢到键则续租在途并回写终态，抢不到 / 台账故障都只裸执行。"""
        try:
            claim = await self.ledger.acquire(
                self.key, scope=self.scope, lease_seconds=self.lease_seconds, metadata=self.metadata
            )
        except Exception:
            safe_log(logger, logging.WARNING, "ledger audit acquire failed; ignored", exc_info=True)
            return await execute()
        if not claim.acquired:
            return await execute()
        interval = self.renew_interval_seconds if self.renew_interval_seconds is not None else self.lease_seconds / 3
        renew = asyncio.create_task(
            renew_lease_while_active(self.ledger, self.key, lease_seconds=self.lease_seconds, interval_seconds=interval)
        )
        started = time.perf_counter()
        try:
            result = await execute()
            await self._complete(result, elapsed_seconds=time.perf_counter() - started)
            return result
        except BaseException as exc:
            await self._fail(str(exc) or type(exc).__name__)
            raise
        finally:
            # 续租取消放在回写**之后**（回写期间记录仍需保持有效租约）；取消 / 异常 /
            # 正常返回都走到这里，不留常驻心跳任务。
            renew.cancel()
            with suppress(asyncio.CancelledError):
                await renew

    async def _complete(self, result: Any, *, elapsed_seconds: float) -> None:
        try:
            metadata = dict(self.metadata)
            if self.result_metadata is not None:
                metadata.update(self.result_metadata(result))
            metadata["duration_ms"] = int(elapsed_seconds * 1000)
            await self.ledger.complete(self.key, metadata=metadata)
        except Exception:
            safe_log(logger, logging.WARNING, "ledger audit complete failed; ignored", exc_info=True)

    async def _fail(self, error: str) -> None:
        try:
            await self.ledger.fail(self.key, error)
        except Exception:
            safe_log(logger, logging.WARNING, "ledger audit fail failed; ignored", exc_info=True)


def _find_stale_paths(paths: list[Path], cutoff_naive: datetime) -> list[Path]:
    """在线程中批量判定可删除的 ledger 路径。"""
    total = len(paths)
    return [path for i, path in enumerate(paths) if _is_path_stale(path, cutoff_naive, index=i, total=total)]


def _is_path_stale(path: Path, cutoff_naive: datetime, *, index: int = 0, total: int = 0) -> bool:
    """轻量判定一个 ledger 文件是否过期可删（**同步**，由 :meth:`ExecutionLedger.prune` 批量调用）。

    不实例化 ``ExecutionRecord``——只做 ``json.loads`` 取必需字段。JSON 解析 / 日期解析
    失败视为不可删（保守保留）。``cutoff_naive`` 已去除 tzinfo，可直接比较。
    设计成同步函数是为了让它整批跑在**一个**工作线程里（逐条 ``to_thread`` 的跳转成本
    在万级文件下远高于解析本身）。

    KeyboardInterrupt 透传——中断清理应立即停止，不应被当作「保留文件」处理。
    """
    if index > 0 and index % _PRUNE_PROGRESS_INTERVAL == 0:
        logger.info("ledger prune: scanned %d/%d files", index, total)
    data = _read_prune_candidate(path)
    return data is not None and _is_stale(data, cutoff_naive)


def _read_prune_candidate(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        # 凭证丢失时，记录是仅存的代次证据。扫描和锁内复核都必须保留它。
        if not isinstance(data, dict):
            return None
        if data.get("claim_id") is not None and not path.with_suffix(".claim").is_file():
            return None
    except (KeyboardInterrupt, GeneratorExit):
        # 中断/取消时透传，不当作解析失败
        raise
    except (OSError, ValueError, json.JSONDecodeError):
        return None

    return data


def _is_stale(data: dict[str, Any], cutoff_naive: datetime) -> bool:
    status = data.get("status", "")
    if status == "running":
        lease_raw = data.get("lease_expires_at")
        if not lease_raw:
            # 无租约 RUNNING 不再永久存活（G9·2）：按 updated_at 过保留期即判孤儿。
            # 「在途必有续租」前提下，无租约在途记录只可能是崩在 acquire 与首续租之间的残骸
            # （或前租约机制时代的存量）；合法在途记录都有周期续租的活租约。
            updated_raw = data.get("updated_at")
            if not updated_raw:
                return False
            try:
                return _parse_iso_to_naive(updated_raw) <= cutoff_naive
            except (ValueError, TypeError):
                return False
        try:
            now_naive = datetime.now(tz=UTC).replace(tzinfo=None)
            return _parse_iso_to_naive(lease_raw) <= now_naive
        except (ValueError, TypeError):
            return False

    if status in ("completed", "failed"):
        metadata = data.get("metadata")
        if status == "completed" and isinstance(metadata, dict) and metadata.get("cleanup_pending") == "once":
            return False
        finished_raw = data.get("finished_at")
        if not finished_raw:
            return False
        try:
            return _parse_iso_to_naive(finished_raw) <= cutoff_naive
        except (ValueError, TypeError):
            return False

    # 未知 status → 保守保留
    return False


def _reap_orphan_claims(paths: list[Path], expiry: float) -> None:
    """持同一把记录锁复核，避免误删刚接管或已恢复的凭证。"""
    for path in paths:

        def retire(claim: Path = path) -> bool:
            try:
                claim.with_suffix(".json").stat()
            except FileNotFoundError:
                if claim.stat().st_mtime <= expiry:
                    claim.unlink()
                return True
            return False

        try:
            retire_lock(path.with_suffix(".json.lock"), retire)
        except OSError:
            logger.debug("ledger prune: keeping claim %s", path, exc_info=True)


def _delete_stale(paths: list[Path], cutoff_naive: datetime) -> int:
    """批量删除判定过期的 ledger 记录（**同步**，批量调用），返回删除数。

    每条记录走 :func:`~heagent.pub.persist.retire_lock`：**先非阻塞拿锁、拿到才删记录与配套
    ``.lock``**。这是项目里回收锁文件的唯一合法形态（``store.py`` / 两个迁移脚本同口径）——
    「扫描出候选」到「执行 unlink」之间若插入一个正在续租 / 回写的执行者，无证明的 unlink 会让
    「持有者锁着旧 inode」与「下一个写入者 open 出同路径新文件」同时成立，互斥从那一刻失效，
    而且恰好失效在「这条键还有人在用」的时刻（2026-12-08 审查 M4：本函数是全库最后一条没持锁
    的回收路径）。拿不到锁（被持有 / 唯一锁文件不可用）⇒ **这条记录整条留下**，下一轮再来。
    """
    deleted = 0
    for path in paths:
        if _retire_record(path, cutoff_naive):
            deleted += 1
    return deleted


def _retire_record(path: Path, cutoff_naive: datetime) -> bool:
    """持锁回收**一条**过期 ledger 记录及其配套 ``.lock``；返回「记录是否真被本函数删掉」。

    扫描后已续租或完成的记录保留；其余情况与 ``RunStore._retire_run`` 对齐：

    - 记录删掉了 ⇒ ``True``（锁一并回收）；
    - 记录在判定与 unlink 之间被别人删掉（``FileNotFoundError``）⇒ 返回 ``False``，但**仍批准
      回收锁本身**：记录既然没了，这把锁就是无主的，借这次已取到的锁顺手退役（否则要等
      ``reap_dangling_locks`` 的年龄门槛，白留一轮）；
    - 记录 unlink 失败 / 锁被持有 / 锁文件不可用 ⇒ ``False`` 且锁原样留下——记录还在，
      它的锁不许删。

    锁文件不存在时会由 ``retire_lock`` 顺手建一个再退役（``os.open(O_CREAT)``）：这是刻意的，
    「先看存在再决定要不要拿锁」本身就把竞态窗口放了回来（另一进程此刻正建锁加锁）。
    """
    lock_path = path.with_suffix(".json.lock")
    deleted = False

    def retire() -> bool:
        nonlocal deleted
        try:
            # 扫描只提供候选，执行者可能在取锁前已经续租、重新占用或完成。
            data = _read_prune_candidate(path)
            if data is None or not _is_stale(data, cutoff_naive):
                path.stat()  # 已消失时走下方无主锁回收分支。
                return False
            claim = path.with_suffix(".claim")
            terminal = data.get("status") in ("completed", "failed")
            if not terminal and data.get("claim_id") is not None:
                # 长任务的凭证可能早已超过保留期。从清理记录时重新计算补写窗口。
                try:
                    os.utime(claim, None)
                except FileNotFoundError:
                    return False
            path.unlink()
            if terminal and data.get("claim_id") is not None:
                # suppress 具名：记录已删（上一步 unlink 成功），凭证此时若因并发持有或权限
                # 删不掉，仅是残留文件不破坏状态正确性——不应让整个回收因删凭证失败而报错。
                with suppress(OSError):
                    claim.unlink(missing_ok=True)
        except FileNotFoundError:
            # 竞态下已被别人删：记录已不在 ⇒ 锁无主，批准回收锁（不计入本函数的删除数）。
            return True
        except OSError:
            logger.debug("ledger prune: unlink failed on %s; continuing", path, exc_info=True)
            return False
        deleted = True
        return True

    try:
        retire_lock(lock_path, retire)
    except OSError:
        # 拿不到锁 = 此刻有人在用这条键（历史记录本不该有持有者，但探针不能靠推断）；
        # 也可能是 Windows 上「先关 fd 再 unlink」那一步被共享冲突挡下。两种都按「这条留下」收口。
        logger.debug("ledger prune: lock %s is held or unusable; keeping its record", lock_path, exc_info=True)
        return False
    return deleted
