"""进程内运行服务：运行生命周期、名额、看门狗与 SSE 事件源。

:class:`HttpRunService` 是运行名额（按项目各自生效 + 可选服务级总额）、每 run 独立 executor、
无项目会话投影与时限看门狗的唯一所有者。
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import Counter, OrderedDict
from typing import TYPE_CHECKING, Any

from heagent.network.event_stream_hub import WsRegistry
from heagent.network.http_protocol import (
    GENERIC_ERROR_MESSAGE,
    SSE_HEARTBEAT_SECONDS,
    HttpErrorCode,
    HttpRunConflictError,
    RunDetailResponse,
    RunEventKind,
    RunStatus,
    RunStatusCounts,
    SessionMessage,
    SessionResponse,
    clip_text,
    cursor_out_of_window,
    replay_then_follow,
    sanitize_message,
)
from heagent.network.ws_protocol import WS_RUNS_FRAME_MAX_ENTRIES, WsRunEntry, WsRunsFrame
from heagent.network.ws_submission_cache import SubmissionCache, SubmissionKey
from heagent.pub.exceptions import ProviderError
from heagent.pub.safe_logging import safe_log

from .records import RunEventPublisher, _RunRecord, deadline_message

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

    from heagent.network.http_protocol import RunEventPayload, RunOutcome

    from .config import HttpServerConfig

    # 入口层交回的可调用对象：把 prompt 跑成 Agent 运行，并通过 publisher 推事件。
    #
    # ``network/`` 只认这个形状，不认 ``AgentLoop``——传输层不构造 Agent，治理链由既有
    # Agent 路径负责；实现见入口层 ``cli.http.HttpAgentHandler``。
    RunExecutor = Callable[[str, "RunEventPublisher"], Awaitable[RunOutcome]]

logger = logging.getLogger("heagent.network.http_server")

# 跨 run 全局 WS 订阅总额：per-run 限额之外的第二道同步闸，防止空闲订阅耗尽 fd。
_MAX_TOTAL_WS_SUBSCRIPTIONS = 128

__all__ = ["HttpRunService"]

#: 终态事件类型（与 ``_RunRecord`` 的终态转换一一对应）。
_TERMINAL_EVENT_KINDS: frozenset[RunEventKind] = frozenset(
    {RunEventKind.DONE, RunEventKind.ERROR, RunEventKind.CANCELLED, RunEventKind.TIMED_OUT}
)


def _client_error_message(exc: BaseException) -> str:
    """把运行异常收敛成有界、脱敏的客户端文案；协议边界不外泄异常类型、traceback 或路径。"""
    message = getattr(exc, "message", None)
    if isinstance(message, str) and message.strip():
        return sanitize_message(message)
    return GENERIC_ERROR_MESSAGE


class HttpRunService:
    """进程内运行记录、在途名额与无项目会话投影的唯一所有者。

    三条不变量：
    - 非等待式名额：按项目作用域计数（``project_id=None`` 归无项目档），满即 ``run_conflict``，在 ``finally`` 归还；
    - 每 run 独立 executor：服务层不持有 ``AgentLoop``，仅复制该运行产出的模型与用量；
    - 会话投影单路径：仅 ``COMPLETED`` 的无项目运行追加 prompt 与最终回答。
    """

    def __init__(
        self,
        config: HttpServerConfig,
        executor: RunExecutor,
        *,
        session_id: str | None = None,
    ) -> None:
        self.config = config
        self.session_id = session_id or uuid.uuid4().hex
        self._executor = executor
        self._runs: OrderedDict[str, _RunRecord] = OrderedDict()
        self._run_tasks: dict[str, asyncio.Task[None]] = {}
        self._active: set[str] = set()
        self._messages: list[SessionMessage] = []
        self._current_run_id: str | None = None
        self._closing = False
        self._ws_registry = WsRegistry(log_prefix="http", stream_label="run_id")
        # 启动工作区径的提交幂等窗口，键域 ("", request_id)，与项目径 (project_id, request_id) 不重叠。
        self._submissions = SubmissionCache()
        self._ws_slots = _MAX_TOTAL_WS_SUBSCRIPTIONS

    # ── 查询 ──

    @property
    def active_runs(self) -> int:
        """当前占用在途名额的运行数。"""
        return len(self._active)

    @property
    def run_records(self) -> int:
        """当前保留的运行记录数（含在途与终态，受 ``run_history_size`` 约束）。"""
        return len(self._runs)

    @property
    def ws_connections(self) -> int:
        """``/api/runs/{run_id}/ws`` 当前登记的连接数（不含 SSE 订阅者）。"""
        return self._ws_registry.connection_count

    def run_status_counts(self) -> RunStatusCounts:
        """保留窗口内运行记录按状态分布（与 :attr:`run_records` 同源）。"""
        tally = Counter(record.status for record in self._runs.values())
        return RunStatusCounts(
            running=tally[RunStatus.RUNNING],
            completed=tally[RunStatus.COMPLETED],
            failed=tally[RunStatus.FAILED],
            cancelled=tally[RunStatus.CANCELLED],
            timed_out=tally[RunStatus.TIMED_OUT],
        )

    def try_acquire_ws_slot(self) -> bool:
        """取一枚跨 run 全局 WS 订阅槽（同步临界段，满即拒）。"""
        if self._ws_slots <= 0:
            return False
        self._ws_slots -= 1
        return True

    def release_ws_slot(self) -> None:
        """归还全局订阅槽（上限钳位防重复归还溢出）。"""
        self._ws_slots = min(_MAX_TOTAL_WS_SUBSCRIPTIONS, self._ws_slots + 1)

    def run(self, run_id: str) -> _RunRecord | None:
        """按 id 取运行记录；已淘汰或不存在时返回 ``None``。"""
        return self._runs.get(run_id)

    def run_detail(self, run_id: str) -> RunDetailResponse | None:
        """``GET /api/runs/{run_id}`` 纯读投影（状态 + 终态答案/原因）；无记录回 ``None``。"""
        record = self._runs.get(run_id)
        if record is None:
            return None
        answer = record.outcome.answer if record.outcome is not None else ""
        error = (record.error_message or "") if record.is_terminal else ""
        if record.is_terminal and not error:
            error = self._terminal_message(record)
        return RunDetailResponse(
            run_id=record.run_id,
            status=record.status,
            answer=clip_text(answer) if record.status is RunStatus.COMPLETED else "",
            error=clip_text(error),
            error_code=record.events[-1].error_code if record.events else None,
            live=True,
        )

    def _terminal_message(self, record: _RunRecord) -> str:
        """从终态事件提取说明文字（``cancelled`` / ``timed_out`` 的文案所在）；没有则空串。"""
        for payload in reversed(record.events):
            if payload.kind in _TERMINAL_EVENT_KINDS and payload.message:
                return payload.message
        return ""

    def list_runs(self) -> WsRunsFrame:
        """保留窗内 run 列表投影（新→旧，最多 ``WS_RUNS_FRAME_MAX_ENTRIES`` 条）。"""
        entries: list[WsRunEntry] = []
        for run_id in reversed(self._runs):
            if len(entries) == WS_RUNS_FRAME_MAX_ENTRIES:
                break
            record = self._runs[run_id]
            entries.append(WsRunEntry(run_id=record.run_id, status=record.status))
        return WsRunsFrame(runs=entries)

    def session_snapshot(self) -> SessionResponse:
        """``GET /api/session`` 投影：会话 id、当前/最近运行状态与已完成对话历史。"""
        current = self._runs.get(self._current_run_id) if self._current_run_id is not None else None
        return SessionResponse(
            session_id=self.session_id,
            run_id=current.run_id if current is not None else None,
            status=current.status if current is not None else None,
            messages=list(self._messages),
        )

    # ── 生命周期 ──

    def reopen(self) -> None:
        """清除关停标记（由 :meth:`HttpServer.start` 在启动成功后调用，允许同实例重启）。"""
        self._closing = False

    async def start_run(
        self,
        prompt: str,
        *,
        executor: RunExecutor | None = None,
        project_id: str | None = None,
        session_id: str | None = None,
        request_id: str | None = None,
    ) -> _RunRecord:
        """创建并启动一次运行；名额已满或正在关闭时抛 :class:`HttpRunConflictError`。

        传入 ``request_id`` 时在键域 ``("", request_id)`` 上走 ``SubmissionCache`` 幂等窗口
        （在途合流、成功重放、失败与取消均清槽）。
        """
        if request_id is None:
            return await self._start_run_now(prompt, executor=executor, project_id=project_id, session_id=session_id)
        key: SubmissionKey = ("", request_id)
        future, owner = self._submissions.reserve(key)
        if not owner:
            return await asyncio.shield(future)
        try:
            record = await self._start_run_now(prompt, executor=executor, project_id=project_id, session_id=session_id)
        except asyncio.CancelledError:
            self._submissions.drop(key, reason="cancelled")
            future.cancel()
            raise
        except Exception as exc:
            self._submissions.drop(key, reason="failed")
            future.set_exception(exc)
            future.exception()
            raise
        if not future.done():
            future.set_result(record)
        return record

    async def _start_run_now(
        self,
        prompt: str,
        *,
        executor: RunExecutor | None = None,
        project_id: str | None = None,
        session_id: str | None = None,
    ) -> _RunRecord:
        """执行真实提交：校验关停与双层名额、创建记录并启动后台任务。"""
        if self._closing:
            raise HttpRunConflictError("server is shutting down")
        if self._inflight_in_scope(project_id) >= self.config.max_inflight_runs:
            raise HttpRunConflictError("another run is already in flight")
        if self.config.max_total_inflight and len(self._active) >= self.config.max_total_inflight:
            raise HttpRunConflictError(
                "server is at its total in-flight limit",
                code=HttpErrorCode.TOTAL_INFLIGHT_LIMIT,
            )
        record = _RunRecord(
            uuid.uuid4().hex,
            prompt,
            buffer_size=self.config.event_buffer_size,
            project_id=project_id,
            session_id=session_id,
        )
        self._store(record)
        self._active.add(record.run_id)
        if project_id is None:
            # 仅无项目归属的运行驱动 /api/session 投影；项目内运行以会话文件为准。
            self._current_run_id = record.run_id
        safe_log(logger, logging.INFO, "http event=run_started run_id=%s", record.run_id)
        task: asyncio.Task[None] = asyncio.create_task(
            self._execute(record, executor or self._executor), name=f"heagent-http-run-{record.run_id}"
        )
        self._run_tasks[record.run_id] = task

        def _on_done(finished: asyncio.Task[None]) -> None:
            self._finalize(finished, record.run_id)

        task.add_done_callback(_on_done)
        return record

    def _inflight_in_scope(self, project_id: str | None) -> int:
        """返回指定项目作用域内的在途运行数（``None`` 为无项目档）。"""
        count = 0
        for run_id in self._active:
            record = self._runs.get(run_id)
            if record is not None and record.project_id == project_id:
                count += 1
        return count

    def has_inflight_run(self, *, project_id: str | None = None, session_id: str | None = None) -> bool:
        """是否存在同时满足给定 ``project_id`` / ``session_id`` 条件（逐项 AND）的在途运行。"""
        for run_id in self._active:
            record = self._runs.get(run_id)
            if record is None:
                continue
            if project_id is not None and record.project_id != project_id:
                continue
            if session_id is not None and record.session_id != session_id:
                continue
            return True
        return False

    def session_run_state(
        self, session_id: str, *, project_id: str | None = None
    ) -> tuple[str | None, RunStatus | None]:
        """返回该会话最近一次运行的 ``(run_id, status)``；无记录返回 ``(None, None)``。"""
        for run_id in reversed(self._runs):
            record = self._runs[run_id]
            if record.session_id != session_id:
                continue
            if project_id is not None and record.project_id != project_id:
                continue
            return record.run_id, record.status
        return None, None

    def _finalize(self, task: asyncio.Task[None], run_id: str) -> None:
        """运行任务 done callback：注销任务、归还名额并兜底「未调度即被取消」的终态。"""
        self._run_tasks.pop(run_id, None)
        self._active.discard(run_id)
        record = self._runs.get(run_id)
        if record is None:
            return
        if record.claim_terminal(RunStatus.CANCELLED):
            record.append(RunEventKind.CANCELLED, message="run cancelled")
            record.close_subscribers()
        safe_log(
            logger,
            logging.INFO if record.status is RunStatus.COMPLETED else logging.WARNING,
            "http event=run_finished run_id=%s status=%s elapsed_ms=%d",
            run_id,
            record.status.value,
            record.elapsed_ms(),
        )

    async def cancel_run(self, run_id: str) -> _RunRecord | None:
        """协作式取消指定运行并在 ``shutdown_timeout`` 内等待其终结（幂等）；未知 run 返回 ``None``。"""
        record = self._runs.get(run_id)
        if record is None:
            return None
        task = self._run_tasks.get(run_id)
        if task is not None and not task.done():
            # 超时落盘期间归因已确定，重复取消只等待结果。
            if not record.deadline_consumed:
                record.user_cancel_requested = True
                # 用户取消 ⇒ 先通知运行栈（``record.on_user_cancel``，即 ``AgentLoop.mark_user_cancelled``），
                # 再取消任务：运行栈的取消分支据此把 ``metadata["cancelled"]`` 落盘，这条 run 从此不被
                # 自动续跑（A81）。钩子在 ``cancel()`` **之前**调是硬要求——晚一步 run 的取消分支已经
                # 跑过去了，标记就写不进去。看门狗超时与服务关停走不到这里 ⇒ 不写标记（裁定：那两个
                # 场景的 run 保持可续，由 sweep + ``already_resumed`` 兜底）。
                if record.on_user_cancel is not None:
                    record.on_user_cancel()
                task.cancel()
            _done, pending = await asyncio.wait({task}, timeout=self.config.shutdown_timeout)
            if pending:
                safe_log(logger, logging.WARNING, "http event=cancel_timeout run_id=%s", run_id)
        return record

    def needs_resync(self, record: _RunRecord, last_event_id: int | None) -> bool:
        """游标是否已落出事件缓冲窗口（算术单源 ``http_protocol.cursor_out_of_window``）。"""
        return cursor_out_of_window(last_event_id, record.oldest_seq)

    def subscriber_count(self, record: _RunRecord) -> int:
        """该运行当前的 SSE 订阅者数（限额判定与测试用）。"""
        return len(record.subscribers)

    def ws_connection_count(self, record: _RunRecord) -> int:
        """该运行当前的 WS 连接数；不计入 SSE subscriber_count。"""
        return len(record.ws_subscribers)

    def register_ws(self, connection_id: str, run_id: str, websocket: Any) -> None:
        """登记已通过独立限额的 WS 连接，供有界关停关闭（委托 :class:`WsRegistry`）。"""
        self._ws_registry.register_ws(connection_id, run_id, websocket)

    def unregister_ws(self, connection_id: str) -> None:
        """移除断线或已关闭的 WS 连接登记。"""
        self._ws_registry.unregister_ws(connection_id)

    async def close_websockets(self) -> None:
        """通知所有已登记连接服务关闭，并在 shutdown_timeout 内完成收尾。"""
        await self._ws_registry.close_websockets(timeout=self.config.shutdown_timeout)

    async def close(self) -> None:
        """停止接收新运行、取消所有在途运行并在 ``shutdown_timeout`` 内有界等待退出。"""
        self._closing = True
        tasks = tuple(self._run_tasks.values())
        for run_id, task in self._run_tasks.items():
            # 已确认超时的执行器已退出，只剩持锁写盘，沿用下方有界等待。
            record = self._runs.get(run_id)
            if record is None or not record.deadline_consumed:
                task.cancel()
        if tasks:
            _done, pending = await asyncio.wait(tasks, timeout=self.config.shutdown_timeout)
            if pending:
                safe_log(logger, logging.WARNING, "http event=run_shutdown_timeout pending=%d", len(pending))
        self._run_tasks.clear()

    # ── 运行执行 ──

    def _deadline_tick(self) -> float | None:
        """看门狗巡检间隔（最小时限的 1/4，夹在 10ms..5s）；三个时限全关时返回 ``None``。"""
        limits = [
            value
            for value in (
                self.config.request_timeout,
                self.config.idle_timeout,
                self.config.tool_inflight_timeout,
            )
            if value > 0
        ]
        if not limits:
            return None
        return min(5.0, max(0.01, min(limits) / 4))

    async def _watch_deadlines(self, record: _RunRecord, task: asyncio.Task[Any], tick: float) -> None:
        """时限看门狗：任一启用的阈值（总时长 / 静默 / 单个在途工具）命中即记录原因并取消运行任务。"""
        while True:
            await asyncio.sleep(tick)
            if record.is_terminal:
                return
            now = time.perf_counter()
            hard = self.config.request_timeout
            if hard > 0 and now - record.created_at >= hard:
                record.deadline_reason = "hard"
                break
            idle = self.config.idle_timeout
            if idle > 0 and record.tools_in_flight == 0 and now - record.last_activity_at >= idle:
                record.deadline_reason = "idle"
                break
            tool_limit = self.config.tool_inflight_timeout
            if (
                tool_limit > 0
                and record.tools_in_flight > 0
                and record.tools_in_flight_since is not None
                and now - record.tools_in_flight_since >= tool_limit
            ):
                record.deadline_reason = "tool"
                break
        if record.is_terminal:
            return
        task.cancel()

    async def _execute(self, record: _RunRecord, executor: RunExecutor) -> None:
        """执行运行并唯一收口终态转换（首个终态获胜）与在途名额归还。"""
        task = asyncio.current_task()
        tick = self._deadline_tick()
        watchdog: asyncio.Task[None] | None = None
        if task is not None and tick is not None:
            watchdog = asyncio.create_task(
                self._watch_deadlines(record, task, tick),
                name=f"heagent-http-deadline-{record.run_id}",
            )
        publisher = RunEventPublisher(record)
        try:
            outcome = await executor(record.prompt, publisher)
        except asyncio.CancelledError:
            # 用户显式 DELETE 优先于看门狗归因，避免被吞掉的看门狗取消污染后续 DELETE。
            if record.user_cancel_requested and not self._closing:
                if record.claim_terminal(RunStatus.CANCELLED):
                    record.append(RunEventKind.CANCELLED, message="run cancelled")
                    record.close_subscribers()
                raise
            reason = record.consume_deadline_reason()
            if reason is not None and not self._closing:
                # 先写盘再公开终态，避免淘汰与 GET 抢在写盘前。
                seconds = {
                    "idle": self.config.idle_timeout,
                    "tool": self.config.tool_inflight_timeout,
                    "hard": self.config.request_timeout,
                }[reason]
                message = deadline_message(reason, seconds)
                try:
                    # 留出关停收尾时间，磁盘异常不应长期占用执行名额。
                    async with asyncio.timeout(self.config.shutdown_timeout / 2):
                        await publisher._record_timeout(reason, seconds)
                except (Exception, asyncio.CancelledError):
                    safe_log(logger, logging.WARNING, "http event=timeout_save_failed run_id=%s", record.run_id)
                if record.claim_terminal(RunStatus.TIMED_OUT):
                    record.append(RunEventKind.TIMED_OUT, message=message)
                    record.close_subscribers()
                return
            if record.claim_terminal(RunStatus.CANCELLED):
                record.append(RunEventKind.CANCELLED, message="run cancelled")
                record.close_subscribers()
            raise
        except Exception as exc:
            safe_log(logger, logging.ERROR, "http event=run_failed run_id=%s", record.run_id, exc_info=True)
            if record.claim_terminal(RunStatus.FAILED):
                upstream = isinstance(exc, ProviderError)
                record.error_message = "AI 服务调用失败，请稍后重试。" if upstream else _client_error_message(exc)
                record.append(
                    RunEventKind.ERROR,
                    message=record.error_message,
                    error_code="ai_server_error" if upstream else None,
                )
                record.close_subscribers()
        else:
            reason = record.consume_deadline_reason()
            if reason is not None and not self._closing:
                safe_log(
                    logger,
                    logging.WARNING,
                    "http event=timeout_ignored run_id=%s reason=%s elapsed_ms=%d",
                    record.run_id,
                    reason,
                    record.elapsed_ms(),
                )
            if record.claim_terminal(RunStatus.COMPLETED):
                record.outcome = outcome
                record.append(
                    RunEventKind.DONE,
                    text=clip_text(outcome.answer),
                    model=outcome.model,
                    usage=outcome.usage,
                )
                record.close_subscribers()
                self._project(record)
        finally:
            publisher._on_timeout = None
            if watchdog is not None:
                watchdog.cancel()
            self._active.discard(record.run_id)

    def _store(self, record: _RunRecord) -> None:
        """存入运行记录；超 ``run_history_size`` 时只淘汰最旧的终态记录，绝不淘汰在途运行。"""
        self._runs[record.run_id] = record
        while len(self._runs) > self.config.run_history_size:
            victim = next((run_id for run_id, rec in self._runs.items() if rec.is_terminal), None)
            if victim is None:
                return
            del self._runs[victim]

    def _project(self, record: _RunRecord) -> None:
        """仅将无项目归属且 ``COMPLETED`` 的运行投影进 ``/api/session`` 历史。"""
        if record.project_id is not None:
            return
        if record.status is not RunStatus.COMPLETED or record.outcome is None:
            return
        self._messages.append(SessionMessage(role="user", text=record.prompt))
        self._messages.append(SessionMessage(role="assistant", text=record.outcome.answer))
        limit = 2 * self.config.run_history_size
        if len(self._messages) > limit:
            del self._messages[: len(self._messages) - limit]

    async def stream_events(
        self,
        record: _RunRecord,
        last_event_id: int | None = None,
        *,
        queue: asyncio.Queue[RunEventPayload | None],
        heartbeat_seconds: float = SSE_HEARTBEAT_SECONDS,
    ) -> AsyncIterator[RunEventPayload | None]:
        """SSE 事件源：先重放缓冲再跟随实时事件，终态后结束（``queue`` 须由调用方预先登记）。"""
        try:
            snapshot, is_terminal = record.take_replay(queue)
            async for payload in replay_then_follow(
                snapshot,
                cursor=last_event_id,
                is_terminal=is_terminal,
                queue=queue,
                heartbeat_seconds=heartbeat_seconds,
            ):
                yield payload
        finally:
            record.remove_sse_subscriber(queue)
