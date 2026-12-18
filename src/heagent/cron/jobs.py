"""CronJob 模型与持久化 — 定时任务的定义和 JSON 文件存储。

遵循与 SessionStore 相同的 JSON 持久化模式。
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, ValidationError

from heagent.pub.persist import atomic_update_text
from heagent.pub.workspace import WorkspacePaths

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)


class CronRunStatus(StrEnum):
    """``CronJob.last_status`` 的**落盘值域**。

    只描述「一次执行到哪一步」，不描述「有没有到过」：从未执行是 ``last_status is None``，
    展示侧的完整状态（never / unknown 等）由 :mod:`heagent.cron.status` 依时间戳派生，不回写本字段。
    """

    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    # 任务体已执行完，但台账完成确认失败（complete 抛错或确认不匹配）——不是进程中断。
    UNCONFIRMED = "unconfirmed"


class CronJob(BaseModel):
    """定时任务定义。

    所有执行状态字段都是**可选**：旧版 ``jobs.json`` 缺这些键时照常加载（缺 = 未记录），
    新版文件被旧版读取时多出的键被忽略（pydantic 默认 ``extra="ignore"``）。
    """

    id: str  # 唯一标识符
    prompt: str  # 要执行的任务提示词
    cron: str  # 5-field cron 表达式
    recurring: bool = True  # True=循环，False=一次性
    created: str  # ISO 时间戳
    last_run: str | None = None  # 上次执行**结束**时间（UTC ISO）
    enabled: bool = True
    # ``CronRunStatus`` 的值；用 ``str`` 而非枚举类型是为了容错——未知取值（手改/未来版本）
    # 只让「状态展示」降级成 unknown，不得让整条 job 被当成损坏条目丢弃。
    last_status: str | None = None  # 兼容旧读者：有活动运行时为 running
    active_runs: dict[str, str] = Field(default_factory=dict)  # run_id → UTC 最近活动时间（开始或成功续租）
    last_completed_status: str | None = None  # 最近完成的成功或失败，与 last_run 对应
    last_started: str | None = None  # 最近一次执行**开始**时间（UTC ISO，判「卡住的 running」）
    last_success: str | None = None  # 最近一次成功时间（UTC ISO）
    last_error: str | None = None  # 最近一次失败的「异常类型: 首行消息」（成功即清空）

    @property
    def completed_status(self) -> str | None:
        """兼容仅通过 last_status 记录成功和失败的旧文件。"""
        raw = (self.last_completed_status or self.last_status or "").strip()
        return raw if raw in (CronRunStatus.SUCCESS, CronRunStatus.FAILED) else None


class JobStoreError(ValueError):
    """JobStore 写路径的显性失败出口：jobs.json 解析不了时拒绝改写（fail-closed）。

    读路径照旧 fail-soft（跳坏条目 + 损坏计数）；写路径绝不在自己解析不了的内容上改写
    ——否则「损坏 ⇒ 空表」被整文件覆盖：一次语法错误 = add() 静默清空全部任务（审计 C1）。
    """


class JobStore:
    """JSON 文件持久化的定时任务存储。"""

    def __init__(self, path: str | None = None) -> None:
        self._path = Path(path) if path is not None else WorkspacePaths.from_root(Path.cwd()).cron_file
        self._corruption_count: int = 0  # 最近一次 _load_all 跳过的损坏条目数

    @property
    def corruption_count(self) -> int:
        """最近一次加载时跳过的损坏/非法条目数（供 cron_list 等工具展示提示）。"""
        return self._corruption_count

    def add(self, job: CronJob) -> None:
        """添加一个定时任务（写路径 fail-closed：见 :meth:`_decode_or_raise`）。"""

        def rewrite(raw: str) -> tuple[str, None]:
            jobs = self._decode_or_raise(raw)
            jobs.append(job)
            return self._encode(jobs), None

        atomic_update_text(self._path, rewrite)

    def remove(self, job_id: str) -> bool:
        """删除指定任务。返回是否成功删除。"""

        found = False

        def rewrite(raw: str) -> tuple[str, None]:
            nonlocal found
            jobs = self._decode_or_raise(raw)
            kept = [j for j in jobs if j.id != job_id]
            found = len(kept) < len(jobs)
            return self._encode(kept), None

        atomic_update_text(self._path, rewrite)
        return found

    def list_jobs(self) -> list[CronJob]:
        """返回所有任务。"""
        return self._load_all()

    def get(self, job_id: str) -> CronJob | None:
        """按 ID 查找任务。"""
        for job in self._load_all():
            if job.id == job_id:
                return job
        return None

    def update(self, job_id: str, **fields: object) -> bool:
        """更新指定任务的字段。返回是否找到并更新。"""

        return self._modify(job_id, lambda job: job.model_copy(update=fields))

    def _modify(self, job_id: str, change: Callable[[CronJob], CronJob | None]) -> bool:
        """在同一把文件锁内读取最新记录、变更并写回。"""

        def rewrite(raw: str) -> tuple[str, bool]:
            jobs = self._decode_or_raise(raw)
            for i, job in enumerate(jobs):
                if job.id == job_id:
                    updated = change(job)
                    if updated is None:
                        return raw, False
                    jobs[i] = updated
                    return self._encode(jobs), True
            return raw or "[]", False

        return atomic_update_text(self._path, rewrite)

    def start_run(self, job_id: str, run_id: str) -> bool:
        """登记本轮，保留此前完成的结果（包括旧格式的终态）。"""

        def start(job: CronJob) -> CronJob | None:
            # 调度扫描与登记之间任务可能已停用，或已成功但尚未删除。
            if not job.enabled or (not job.recurring and job.completed_status == CronRunStatus.SUCCESS):
                return None
            now = _iso_now()
            job.active_runs = live_runs(job, datetime.fromisoformat(now))
            if run_id not in job.active_runs:
                job.active_runs[run_id] = now
                job.last_started = now
            job.last_completed_status = job.completed_status
            job.last_status = CronRunStatus.RUNNING.value
            return job

        return self._modify(job_id, start)

    def mark_once_completed(self, job_id: str, finished_at: str | None) -> bool:
        """从已完成的台账恢复一次性任务，确保删除失败也不会再次调度。"""

        def mark(job: CronJob) -> CronJob | None:
            if job.recurring:
                return None
            job.last_completed_status = job.last_status = CronRunStatus.SUCCESS.value
            job.last_run = job.last_success = finished_at
            job.active_runs.clear()
            job.last_error = None
            return job

        return self._modify(job_id, mark)

    def touch_run(self, job_id: str, run_id: str) -> bool:
        """成功续租后只刷新仍在集合中的本轮，迟到的心跳不能重新登记。"""

        def touch(job: CronJob) -> CronJob | None:
            if run_id not in job.active_runs:
                return None
            job.active_runs[run_id] = _iso_now()
            return job

        return self._modify(job_id, touch)

    def finish_run(self, job_id: str, run_id: str, outcome: CronRunStatus, *, error: str | None = None) -> bool:
        """按锁内完成顺序记录结果。中断只撤销本轮，重复收尾不覆盖其他轮次。"""
        if outcome == CronRunStatus.RUNNING:
            raise ValueError("expected a terminal cron status")

        def finish(job: CronJob) -> CronJob:
            if run_id not in job.active_runs:
                return job
            del job.active_runs[run_id]
            if not job.recurring and outcome == CronRunStatus.SUCCESS:
                # 代次已由台账确认，旧租约的迟到收尾不能覆盖本次成功。
                job.active_runs.clear()
            now = _iso_now()
            job.active_runs = live_runs(job, datetime.fromisoformat(now))
            job.last_status = CronRunStatus.RUNNING.value if job.active_runs else outcome.value
            if outcome == CronRunStatus.UNCONFIRMED:
                # 本轮终结但不计入完成簿记：last_status 落 unconfirmed，原因进 last_error。
                job.last_run = now
                job.last_error = error
            elif outcome != CronRunStatus.INTERRUPTED:
                job.last_completed_status = outcome.value
                job.last_run = now
                job.last_error = error if outcome == CronRunStatus.FAILED else None
                if outcome == CronRunStatus.SUCCESS:
                    job.last_success = now
            return job

        return self._modify(job_id, finish)

    def create_job(self, prompt: str, cron: str, *, recurring: bool = True) -> CronJob:
        """工厂方法：创建新 CronJob 实例。"""
        return CronJob(
            id=uuid.uuid4().hex[:8],
            prompt=prompt,
            cron=cron,
            recurring=recurring,
            created=_iso_now(),
        )

    # ── 内部方法 ──

    def _load_all(self) -> list[CronJob]:
        """从 JSON 文件加载所有任务。

        损坏的 JSON 或字段不匹配的条目会被跳过并记录警告——避免整个 tick 因一条
        损坏数据而跳过所有 job（参见 scheduler._check_and_execute 的调用链）。

        P0-3：累加 _corruption_count 供 cron_list 等工具向用户提示损坏条目数。
        """
        self._corruption_count = 0  # 每次加载重置计数
        if not self._path.exists():
            return []
        try:
            raw = self._path.read_text(encoding="utf-8")
        except OSError:
            logger.warning("Failed to read cron jobs file; returning empty list", exc_info=True)
            return []
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("Corrupted cron jobs JSON; returning empty list", exc_info=True)
            self._corruption_count = -1  # 特殊值：整个文件损坏
            return []
        if not isinstance(data, list):
            logger.warning("Cron jobs JSON is not a list; returning empty list")
            self._corruption_count = -1
            return []
        jobs: list[CronJob] = []
        for j in data:
            if not isinstance(j, dict):
                # 顶层是列表但元素不是对象（手改文件 / 写坏的 JSON）：按损坏条目计数，
                # 不当成致命错误——否则一次读状态就把整个 jobs 面拖崩。
                logger.warning("Skipping non-object cron job entry: %r", j)
                self._corruption_count += 1
                continue
            try:
                jobs.append(CronJob(**j))
            except ValidationError:
                logger.warning("Skipping invalid cron job entry: %s", j)
                self._corruption_count += 1
        return jobs

    def _decode_or_raise(self, raw: str) -> list[CronJob]:
        """写路径口径：fail-closed——绝不在自己解析不了的内容上做「解码 → 改 → 编码」写回。

        读路径（``list_jobs``/``get``）保持 fail-soft（跳坏条目 + 损坏计数）不变；写路径若
        复用 fail-soft，「损坏 ⇒ 空表」会被整文件覆盖：语法错误 = add() 静默清空全部任务，
        调度器写 last_status 与 add 并发时新任务被旧快照覆盖（审计 C1）。读到脏数据宁可让
        这次写响亮失败（JobStoreError），也不清空用户的任务表。``pub/projects.py`` 同款先例
        （``_decode_or_raise`` + ``atomic_update_text`` 跨进程锁）。
        """
        if not raw:
            return []
        try:
            data = json.loads(raw)
            if not isinstance(data, list):
                raise ValueError("jobs.json root must be a list")
            return [CronJob(**j) for j in data]
        except (json.JSONDecodeError, TypeError, ValidationError, ValueError) as exc:
            raise JobStoreError(
                "cron jobs file is unreadable; refusing to overwrite it (fix or delete jobs.json first)"
            ) from exc

    @staticmethod
    def _encode(jobs: list[CronJob]) -> str:
        return json.dumps([j.model_dump() for j in jobs], ensure_ascii=False, indent=2)


# 立场：可调项才进 Settings。本值同时是展示判定（status.interrupted）与活动 run 判定
# （live_runs，scheduler 据此保留/删除 jobs.json 条目）的共享判据，刻意留模块常量——
# 调小会误判/误删活动任务，不属于暴露给用户的配置面。
RUNNING_STALE_AFTER = timedelta(hours=6)


def parse_utc(raw: str | None) -> datetime | None:
    """解析 ``jobs.json`` 里的 UTC naive ISO 字符串；空值或格式不符返回 ``None``。

    格式不符只影响状态推导（降级成 unknown），不当成损坏数据——手改文件不该让整条 job 消失。
    """
    if not raw:
        return None
    try:
        stamp = datetime.fromisoformat(raw)
        return stamp.astimezone(UTC).replace(tzinfo=None) if stamp.tzinfo else stamp
    except ValueError:
        logger.warning("Unparsable UTC timestamp in cron job record: %r", raw)
        return None


def live_runs(job: CronJob, utc_now: datetime) -> dict[str, str]:
    """逐轮判龄，避免新一轮开始使过期记录重新活跃。"""
    return {
        run_id: raw
        for run_id, raw in job.active_runs.items()
        if (activity := parse_utc(raw)) is not None and utc_now - activity <= RUNNING_STALE_AFTER
    }


def _iso_now() -> str:
    """当前时间的 UTC ISO-8601 格式字符串（无时区后缀，秒精度）。

    P0-1 修复：此前 jobs.py 用本地时间（time.strftime）、scheduler.py 用 UTC
    （datetime.now(tz=UTC)），同一 job 的 created 和 last_run 差 8 小时且均无
    时区标记，格式相同无法区分语义。现统一为 UTC 单一真源，调度器从本模块导入。
    """
    return datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%S")
