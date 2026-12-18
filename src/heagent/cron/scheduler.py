"""异步后台 cron 调度器。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from heagent.cron.expr import cron_matches
from heagent.cron.jobs import CronRunStatus
from heagent.cron.status import format_failure
from heagent.engine import EngineContainer, ExecutionStatus
from heagent.pub.task_shutdown import DEFAULT_STOP_TIMEOUT, await_task_stop, retrieve_task_exception

if TYPE_CHECKING:
    from collections.abc import Awaitable

    from heagent.cron.jobs import CronJob, JobStore
    from heagent.engine.context import RunContext

logger = logging.getLogger(__name__)

# JobRunner: agent 层注入的 job 执行协议（prompt + run_context → awaitable）。
# cron 模块不再反向依赖 agent——runner 由 cli.py 实例化时注入。
JobRunner = Callable[[str, "RunContext"], "Awaitable[None]"]


class CronScheduler:
    """Periodic scheduler that runs due cron jobs through an injected JobRunner.

    C-3 修正：cron 不再反向依赖 agent。runner 由上层（cli.py）注入，cron 仅依赖
    engine / 协议类型，保持 DAG 方向一致。
    """

    def __init__(
        self,
        job_store: JobStore,
        *,
        tick_seconds: int = 60,
        engine: EngineContainer | None = None,
        stop_timeout: float = DEFAULT_STOP_TIMEOUT,
        job_runner: JobRunner | None = None,
    ) -> None:
        if stop_timeout <= 0:
            # 非正值会让 _await_stop 的 wait 立即返回（task 仍 pending）→ 不给 cancel 任何收尾
            # 机会即 ERROR 放弃（与 MCP shutdown_timeout<=0 同构误用）。fail-closed。
            raise ValueError(f"stop_timeout 必须为正数（got {stop_timeout}）")
        self._store = job_store
        self._tick_seconds = tick_seconds
        self._stop_timeout = stop_timeout
        self._engine = engine or EngineContainer.default()
        self._job_runner = job_runner
        self._task: asyncio.Task[None] | None = None
        self._job_tasks: set[asyncio.Task[None]] = set()
        self._running = False

    async def start(self) -> None:
        """启动后台调度循环。"""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._tick_loop())
        logger.info("Cron scheduler started (tick=%ds)", self._tick_seconds)

    async def stop(self) -> None:
        """Stop the background scheduler loop gracefully（带硬上界，task 挂死时记 ERROR 放弃）。

        ``_tick_loop`` 卡在 ``_check_and_execute``（``AgentLoop.run`` 内不可中断 await 点）时，
        ``task.cancel()`` 注入的 ``CancelledError`` 可被吞 → task 不退出 → 裸 ``await self._task``
        无限阻塞 ``stop()``（pre-existing LOW-MED，与 MCP ``__aexit__`` 同构；唯一调用方
        ``cli.py`` 交互模式 finally 是进程退出路径，挂死 = 进程退出挂死）。本方法给关停硬上界：
        立即 cancel 后单轮 bounded ``asyncio.wait`` 收尾，task 响应取消则一个 tick 内 done，
        挂死则 ``stop_timeout`` 后记 ERROR 放弃，绝不无限阻塞。
        """
        self._running = False
        if self._task and not self._task.done():
            await self._await_stop(self._task)
        # 在途 job task 一并按同一硬上界收尾（D7）：立即 cancel + bounded wait，挂死记 ERROR 放弃。
        for job_task in list(self._job_tasks):
            await self._await_stop(job_task)
        logger.info("Cron scheduler stopped")

    async def _await_stop(self, task: asyncio.Task[None]) -> None:
        """带硬上界等待 scheduler task 退出；立即 cancel 后单轮 bounded 收尾，绝不无限阻塞。

        保留原「立即 cancel」语义（cron 后台调度停止求快，``_tick_loop`` 多在 ``asyncio.sleep``，
        graceful 窗口等不到自然退出反增延迟；与 MCP ``_await_shutdown`` 的 graceful 优先两轮不同——
        两者核心立场一致：关停必须有上界，解按场景适配）。``asyncio.wait({task}, timeout=)`` 超时
        不自动 cancel、不传播 task 内异常（含 ``CancelledError``），task 响应取消则一个 tick 内
        done、wait 立即返回；挂死则 ``stop_timeout`` 后返回 pending → 记 ERROR 放弃（task 已 cancel），
        并挂 done callback（``_retrieve_task_exception``）取回孤儿 task 终态异常（避免「Task exception
        was never retrieved」），清 ``_task`` 释放引用；余下收尾交事件循环 / OS 进程退出兜底。

        cancel / bounded wait / 超时告警本身实现在 ``heagent.pub.task_shutdown.await_task_stop``
        （与 :class:`~heagent.memory.dream.DreamScheduler` 共用同一内核）。
        """
        if await await_task_stop(task, timeout=self._stop_timeout, owner="Cron scheduler"):
            # 孤儿 task：已 cancel 但窗口内未退出。挂 done callback 取回 exception（标记 retrieved），
            # 避免「Task exception was never retrieved」；清 _task 释放引用，余下收尾交事件循环/GC/OS 进程退出。
            task.add_done_callback(_retrieve_task_exception)
            self._task = None

    async def _tick_loop(self) -> None:
        while self._running:
            try:
                await self._check_and_execute()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Cron tick error")
            await asyncio.sleep(self._tick_seconds)

    async def _check_and_execute(self) -> None:
        """扫描到期 job 并执行；``list_jobs()`` 失败不穿透（仅记日志，等待下次 tick 重试）。

        P0-2 修复：对每条 job 的 ``_matches`` 做 per-job try/except——
        存储中一条坏 cron 表达式不再导致同 tick 后续正常 job 全部跳过。
        """
        now = datetime.now()
        try:
            # store 的读写是同步文件 I/O（含 Windows 替换退避 time.sleep），经 to_thread 卸载，
            # 不阻塞事件循环（对齐 file/search 工具与 WorkflowCheckpointStore 先例）。
            jobs = await asyncio.to_thread(self._store.list_jobs)
        except Exception:
            logger.exception("Failed to load cron jobs; skipping this tick")
            return
        for job in jobs:
            if not job.enabled:
                continue
            # per-job ValueError 保护 —— 非法 cron 表达式仅跳过当前 job
            try:
                if not self._matches(job.cron, now):
                    continue
            except ValueError:
                logger.warning(
                    "Invalid cron expression for job '%s': %s — skipping this tick",
                    job.id,
                    job.cron,
                )
                continue
            # 并发派发（D7）：不再在 tick 循环内 await 串行执行——长 job 阻塞循环会让执行期间
            # 流逝的分钟对其他 job 永久错过（互相饥饿）。循环任务允许跨分钟重叠，
            # 一次性任务跨分钟共用同一份租约。
            task = asyncio.create_task(self._execute_job(job, now=now))
            self._job_tasks.add(task)
            task.add_done_callback(self._on_job_task_done)

    async def _execute_job(self, job: CronJob, *, now: datetime) -> None:
        """在执行台账授予租约时执行一个到期 job（守门 → 执行 → 收尾）。"""
        if self._job_runner is None:
            logger.warning("CronScheduler has no job_runner injected; skipping job '%s'", job.id)
            return
        gated = await self._gate_job(job, now=now)
        if gated is None:
            return
        key, claim_id = gated
        # 与 _gate_job 的 acquire 同口径：租约时长 = 两倍 tick 与 120s 取大。
        lease_seconds = max(self._tick_seconds * 2, 120)
        run_context = self._engine.create_run_context(
            metadata={"kind": "cron", "job_id": job.id},
            workspace_root=str(getattr(self._engine, "workspace_root", "") or ""),
        )
        run_id = run_context.run_id
        metadata = {"job_id": job.id, "cron": job.cron}
        registered = False
        outcome = CronRunStatus.INTERRUPTED
        error = None
        try:
            # 取消 to_thread 的等待不会停止写线程，必须等登记落盘后才能撤销。
            registration = asyncio.create_task(asyncio.to_thread(self._store.start_run, job.id, run_id))
            try:
                registered = await asyncio.shield(registration)
            except asyncio.CancelledError:
                registered = await registration
                raise
            if not registered:
                await self._engine.ledger.fail(key, "Job no longer runnable", claim_id=claim_id)
                return
            self._engine.events.publish(
                "cron_job_started",
                run_id=run_id,
                details={"job_id": job.id, "schedule": job.cron},
            )
            renewal = asyncio.create_task(
                self._renew_lease_while_active(key, lease_seconds, job_id=job.id, run_id=run_id)
            )
            try:
                await self._job_runner(job.prompt, run_context)
            except Exception as exc:
                outcome = CronRunStatus.FAILED
                error = format_failure(exc)
                await self._engine.ledger.fail(key, str(exc), metadata=metadata, claim_id=claim_id)
                self._engine.events.publish(
                    "cron_job_failed",
                    run_id=run_id,
                    details={"job_id": job.id, "error": str(exc)},
                )
                logger.exception("Cron job '%s' execution failed", job.id)
                return
            finally:
                renewal.cancel()
                await asyncio.gather(renewal, return_exceptions=True)

            # 一次性任务先写幂等标记，再记录成功、删除任务。
            completion_metadata = dict(metadata)
            if not job.recurring:
                completion_metadata["cleanup_pending"] = "once"
            unconfirmed, reason = await self._confirm_completion(job, key, claim_id, completion_metadata)
            if unconfirmed is not None:
                outcome, error = unconfirmed, reason
                return
            outcome = CronRunStatus.SUCCESS
        except asyncio.CancelledError:
            try:
                await self._engine.ledger.fail(key, "CancelledError", metadata=metadata, claim_id=claim_id)
            except Exception:
                logger.exception("Failed to release cancelled cron lease '%s'", key)
            raise
        finally:
            if registered:
                await asyncio.to_thread(self._store.finish_run, job.id, run_id, outcome, error=error)

        self._engine.events.publish(
            "cron_job_completed",
            run_id=run_context.run_id,
            details={"job_id": job.id},
        )
        if not job.recurring:
            await self._remove_once(job.id, key, claim_id)
            logger.info("One-shot cron job '%s' removed after execution", job.id)

    async def _gate_job(self, job: CronJob, *, now: datetime) -> tuple[str, str] | None:
        """到期 job 的登记前守门：决定本 tick 是否执行，通过则返回 (key, claim_id)。

        - 一次性任务已完成 ⇒ 清理任务并跳过；
        - 租约拿不到 ⇒ 「成功落账后进程退出」的幂等补清理或 debug 跳过；
        返回 None 表示本 tick 跳过（原因已日志）。
        """
        slot = now.strftime("%Y-%m-%dT%H:%M") if job.recurring else "once"
        key = f"cron:{job.id}:{slot}"
        if not job.recurring and job.completed_status == CronRunStatus.SUCCESS:
            record = await self._engine.ledger.get(key)
            await self._remove_once(job.id, key, record.claim_id if record else None)
            return None
        lease_seconds = max(self._tick_seconds * 2, 120)
        claim = await self._engine.ledger.acquire(
            key,
            scope="cron",
            lease_seconds=lease_seconds,
            metadata={"job_id": job.id, "cron": job.cron},
        )
        if not claim.acquired:
            # 成功落账后进程可能在删除任务前退出，下次命中时只补清理。
            if (
                not job.recurring
                and claim.reason == "already completed"
                and claim.record.status == ExecutionStatus.COMPLETED
            ):
                await asyncio.to_thread(self._store.mark_once_completed, job.id, claim.record.finished_at)
                await self._remove_once(job.id, key, claim.record.claim_id)
            logger.debug("Skipping cron job '%s' (%s)", job.id, claim.reason)
            return None
        claim_id = claim.record.claim_id
        if not claim_id:
            logger.error("Missing claim for cron job '%s'", job.id)
            return None
        return key, claim_id

    async def _confirm_completion(
        self,
        job: CronJob,
        key: str,
        claim_id: str | None,
        completion_metadata: dict[str, Any],
    ) -> tuple[CronRunStatus | None, str | None]:
        """台账完成确认：成功返回 (None, None)；任务体已跑完但确认失败返回 (UNCONFIRMED, 原因)。

        确认失败只是台账写不进（如文件锁超时），不把健康跑完的任务误报成进程中断
        （展示侧映射为 unknown）。
        """
        try:
            completed = await self._engine.ledger.complete(key, metadata=completion_metadata, claim_id=claim_id)
        except Exception as exc:
            logger.exception("Ledger completion failed for cron job '%s'", job.id)
            return CronRunStatus.UNCONFIRMED, f"台账完成确认失败：{format_failure(exc)}"
        if completed.status != ExecutionStatus.COMPLETED or completed.claim_id != claim_id or completed.key != key:
            logger.warning("Completion not confirmed for cron job '%s'", job.id)
            return CronRunStatus.UNCONFIRMED, "台账完成确认不匹配"
        return None, None

    async def _remove_once(self, job_id: str, key: str, claim_id: str | None) -> None:
        # 成功状态已落盘，即使此后台账过期、删除失败，登记时也会拒绝重跑。
        if claim_id:
            await self._engine.ledger.acknowledge_cleanup(key, claim_id=claim_id)
        await asyncio.to_thread(self._store.remove, job_id)

    def _on_job_task_done(self, task: asyncio.Task[None]) -> None:
        """done callback：摘除引用并取回孤儿终态异常（避免「Task exception was never retrieved」）。"""
        self._job_tasks.discard(task)
        _retrieve_task_exception(task)

    async def _renew_lease_while_active(self, key: str, lease_seconds: int, *, job_id: str, run_id: str) -> None:
        """执行期周期续租：终态/被清即停（返回 None 视为无需再续，不判定执行失败）。

        续租间隔取 ``lease_seconds // 3``（120s 租约 → 40s 一续）；续租只是幂等台账的
        心跳，不是执行失败信号——与 ``agent/tool_execution._renew_ledger_lease`` 同口径。
        """
        interval = max(1, lease_seconds // 3)
        while True:
            await asyncio.sleep(interval)
            if await self._engine.ledger.heartbeat(key, lease_seconds=lease_seconds) is None:
                return
            try:
                await asyncio.to_thread(self._store.touch_run, job_id, run_id)
            except Exception:
                # 状态文件写入失败不能阻断后续台账续租。
                logger.exception("Failed to refresh cron job '%s' run '%s'", job_id, run_id)

    @staticmethod
    def _matches(cron_expr: str, dt: datetime) -> bool:
        """Evaluate a 5-field cron expression（薄委托 :func:`heagent.cron.expr.cron_matches`）。

        实现已抽到纯叶子 :mod:`heagent.cron.expr`（解耦 ``memory/dream`` 横向 reach-through）。
        保留此静态方法以维持既有 API 面（``test_cron.py`` + 内部 ``self._matches`` 调用），
        零行为变更。
        """
        return cron_matches(cron_expr, dt)


def _retrieve_task_exception(task: asyncio.Task[None]) -> None:
    """done callback：取回关停超时后孤儿 task 的异常（实现见 ``heagent.pub.task_shutdown``）。

    保留本薄包装而非直接传 ``functools.partial``：``add_done_callback`` 因此拿到签名严格为
    ``(task) -> None`` 的可调用对象，同时保住 ``owner`` 日志前缀；两侧同名薄包装也让
    ``test_cron.py`` / ``test_dream.py`` 继续断言「cron 与 dream 对称」。
    """
    retrieve_task_exception(task, owner="Cron scheduler")
