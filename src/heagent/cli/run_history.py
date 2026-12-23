"""重启后的运行回读（活动台账 A35）：事件回放（rollout JSONL → SSE 负载）与单 run 详情。

问题：网页入口的运行事件缓冲在**进程内**（``http_server.records`` 的 ring buffer）⇒ 进程重启后
``GET /api/runs/<id>/events`` 对旧 run 只能回 404，前端刷新即丢掉整段轨迹。会话历史本已落盘
（``SessionStore``，CLI 与网页共用），缺的只是**事件流**的读侧。

做法（刻意最小，不新做投影持久化架构）：``EVENTS_ROLLOUT_ENABLED=true`` 时引擎事件已逐行落
``<root>/.heagent/runs/<run_id>/rollout.jsonl``，这里复用既有的
:func:`heagent.events.sink.read_rollout` 读回，再映射成传输层既有的 ``RunEventPayload``。

**回放是粗粒度的，且刻意如实说明**：rollout 的 ``tool_call_completed`` 只记 ``content_length``，
不含工具输出原文 ⇒ 回放里工具结果统一标注「输出未记入 rollout」；流式文本增量同样没有落盘，
``assistant_message`` 以一条 ``done`` 交付完整答案。

同一个缺口的第二面是**详情**：客户端重连后往往只想知道「这条 run 成没成、答案是什么」，
不必为一次终态查询建一条事件流。:func:`load_run_detail` 因此先读引擎快照
（``<root>/.heagent/runs/<run_id>.json``：状态 + ``final_answer``），快照被保留期清掉时再退到 rollout
（只有终态事件，答案来自 ``assistant_message``）。

**两处都读不出就回 ``None``**（端点回 404）——不按 prompt / 时间戳去模糊匹配「看起来像的那条」：
猜错一次就是给用户看别人的回答。

分工：本模块在**入口层**（``cli/``）——它同时认识 ``events`` / ``engine``（运行栈）与
``network`` 的负载模型，而 ``network/`` 自身不得导入运行栈（架构硬约束）。
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from heagent.agent.auto_resume import CANCELLED_METADATA_KEY
from heagent.engine.context import RUN_ID_PATTERN
from heagent.engine.store import RunSnapshot
from heagent.events.protocol import ASSISTANT_MESSAGE_KIND
from heagent.events.sink import read_rollout
from heagent.network.http_protocol import (
    RunDetailResponse,
    RunEventKind,
    RunEventPayload,
    RunStatus,
    clip_text,
    sanitize_message,
)
from heagent.network.http_server.records import deadline_message
from heagent.pub.persist import file_lock
from heagent.pub.safe_logging import safe_log
from heagent.pub.workspace import WorkspacePaths

if TYPE_CHECKING:
    from heagent.engine.store import RunStore
    from heagent.events.protocol import RunEvent

logger = logging.getLogger(__name__)

#: run_id 只允许安全字符：它会拼进路径，必须挡住 ``..`` / 分隔符 / 绝对路径。模式取自 ``RunContext`` 的
#: 字段校验（单一真源）：写得出快照的 id 才读得回来。
_RUN_ID_PATTERN = re.compile(RUN_ID_PATTERN)

#: rollout 尾部缺终态时补的那条说明。它是回放层的话术，不是 run 的失败原因——详情的 rollout 退路
#: （:func:`load_run_detail`）靠它认出合成行，不把它当成 ``error`` 透出。
_MISSING_TERMINAL_NOTE = "history replay: the rollout ends without a terminal event"

#: 回放中工具结果的固定说明（rollout 不记工具输出原文，如实标注而非留空）。
_UNRECORDED_OUTPUT = "(工具输出未记入 rollout：回放只保留调用、状态与最终答案)"

#: 视为「流已收敛」的终态类型；rollout 尾部缺终态时补一条 cancelled 说明（否则客户端等不到收尾）。
_TERMINAL_KINDS = frozenset({RunEventKind.DONE, RunEventKind.ERROR, RunEventKind.CANCELLED, RunEventKind.TIMED_OUT})

#: 一条回放最多交付的事件数（防止超大 rollout 撑爆单次响应；截断记 warning）。
_MAX_REPLAY_EVENTS = 2000

RunHistorySource = Callable[[str], "list[RunEventPayload] | None"]

#: 单 run 详情的盘上来源（``build_http_app(detail=...)`` 的形状）：进程内没有该 run 时回填状态与
#: 终态答案，让客户端在服务端重启 / 记录淘汰后仍能按手里的 run_id 拿到结果。
RunDetailSource = Callable[[str], "RunDetailResponse | None"]

#: 盘上回读函数的返回类型参数（详情与事件回放共用一套「主根 → 注册项目根」查找）。
T = TypeVar("T")

#: 引擎快照状态 → 传输层状态。引擎只有三档（运行 / 完成 / 失败）：取消与超时是**传输层**的终态，
#: 引擎快照里不存在，因此映射表就这三项；将来引擎加档而这里漏加会退化成 ``failed``（宁可说「结束得
#: 不体面」也不谎报 completed）。
_SNAPSHOT_STATUS: dict[str, RunStatus] = {
    "running": RunStatus.RUNNING,
    "completed": RunStatus.COMPLETED,
    "failed": RunStatus.FAILED,
}

#: rollout 终态事件 → 传输层状态（快照缺失时的退路：rollout 里没有状态字段，只有终态事件类型）。
_ROLLOUT_TERMINAL: dict[RunEventKind, RunStatus] = {
    RunEventKind.DONE: RunStatus.COMPLETED,
    RunEventKind.ERROR: RunStatus.FAILED,
    RunEventKind.CANCELLED: RunStatus.CANCELLED,
    RunEventKind.TIMED_OUT: RunStatus.TIMED_OUT,
}


def rollout_path(root: Path, run_id: str) -> Path | None:
    """``<root>/.heagent/runs/<run_id>/rollout.jsonl``；run_id 不安全或路径越界时返回 ``None``。"""
    if not _RUN_ID_PATTERN.match(run_id):
        return None
    base = WorkspacePaths.from_root(root).runs
    candidate = base / run_id / "rollout.jsonl"
    try:
        resolved = candidate.resolve()
        if not resolved.is_relative_to(base.resolve()):
            return None
    except OSError:
        return None
    return resolved


def _to_payload(event: RunEvent) -> RunEventPayload | None:
    """把一条引擎事件映射成 SSE 负载；回放不表达的事件返回 ``None``（跳过）。"""
    # seq 由调用方统一重编号（rollout 里的 seq 是 sink 内序号，历史文件可能为 0/重复）。
    if event.kind == "tool_call_started":
        return RunEventPayload(
            kind=RunEventKind.TOOL_CALL, seq=1, tool_name=event.tool, tool_target=clip_text(event.target)
        )
    if event.kind == "tool_call_completed":
        return RunEventPayload(
            kind=RunEventKind.TOOL_RESULT,
            seq=1,
            tool_name=event.tool,
            tool_output=_UNRECORDED_OUTPUT,
            tool_error=False,
        )
    if event.kind in ("tool_call_failed", "tool_call_blocked"):
        reason = str(event.details.get("error") or event.details.get("reason") or event.kind)
        return RunEventPayload(
            kind=RunEventKind.TOOL_RESULT,
            seq=1,
            tool_name=event.tool,
            tool_output=clip_text(reason),
            tool_error=True,
        )
    if event.kind == ASSISTANT_MESSAGE_KIND:
        model = event.details.get("model")
        return RunEventPayload(
            kind=RunEventKind.DONE,
            seq=1,
            text=clip_text(str(event.details.get("content", ""))),
            model=str(model) if isinstance(model, str) and model else None,
        )
    if event.kind in ("run_failed", "cron_job_failed"):
        message = str(event.details.get("error") or "run failed")
        return RunEventPayload(kind=RunEventKind.ERROR, seq=1, message=clip_text(message))
    return None


def _last_terminal_index(payloads: list[RunEventPayload]) -> int:
    """反向扫描最后一条终态事件的下标；无终态返回 ``-1``。

    终态判定必须看**全量**序列的尾部反向扫描，不能看「截断后的末条」：保头截断会把超长 run 的
    真实终态行丢掉，只看末条会把已完成的 run 误判成「无终态」。
    """
    for index in range(len(payloads) - 1, -1, -1):
        if payloads[index].kind in _TERMINAL_KINDS:
            return index
    return -1


def load_run_history(root: Path, run_id: str) -> list[RunEventPayload] | None:
    """读回一次运行的历史事件；文件不存在 / 读不出任何可回放事件时返回 ``None``。"""
    path = rollout_path(root, run_id)
    if path is None or not path.is_file():
        return None
    try:
        events = read_rollout(path)
    except OSError:
        logger.warning("run history replay: unable to read rollout %s", path, exc_info=True)
        return None
    payloads: list[RunEventPayload] = []
    for event in events:
        if event.run_id and event.run_id != run_id:
            continue
        mapped = _to_payload(event)
        if mapped is None:
            continue
        payloads.append(mapped.model_copy(update={"seq": len(payloads) + 1}))
    if not payloads:
        return None
    # 终态判定看**全量** payload 的尾部反向扫描：保头截断会吃掉超长 run 的真实终态行，
    # 只看截断后的末条会把已完成的 run 谎报成 cancelled。截断时把真实终态**钉在尾部**
    # （seq 重编号到最终位置）；全量确无终态（真崩溃）才补合成 CANCELLED。
    terminal_index = _last_terminal_index(payloads)
    terminal = payloads[terminal_index] if terminal_index >= 0 else None
    if len(payloads) > _MAX_REPLAY_EVENTS:
        logger.warning("run history replay: %s has %d events, truncated to %d", path, len(payloads), _MAX_REPLAY_EVENTS)
        payloads = payloads[:_MAX_REPLAY_EVENTS]
        if terminal is not None and terminal_index >= _MAX_REPLAY_EVENTS:
            payloads[-1] = terminal.model_copy(update={"seq": _MAX_REPLAY_EVENTS})
    if terminal is None:
        # 崩溃/中断的 run 在 rollout 里没有终态行：补一条显式说明，别让客户端等一条永不结束的流。
        payloads.append(
            RunEventPayload(
                kind=RunEventKind.CANCELLED,
                seq=len(payloads) + 1,
                message=_MISSING_TERMINAL_NOTE,
            )
        )
    return payloads


def _rollout_error(root: Path, run_id: str) -> str:
    """失败快照缺 ``error`` 时的原因回退：rollout 反向扫描最后一条 ERROR 事件的 ``message``。

    只认 ERROR（``run_failed`` 的映射）——合成 CANCELLED 的「无终态」说明是回放基础设施的话术，
    不是 run 的失败原因，不冒充。rollout 缺失 / 无 ERROR ⇒ 空串（不编造原因）。
    """
    payloads = load_run_history(root, run_id)
    if not payloads:
        return ""
    for index in range(len(payloads) - 1, -1, -1):
        if payloads[index].kind is RunEventKind.ERROR:
            return payloads[index].message
    return ""


def _client_safe_error(message: str) -> str:
    """盘上错误文案的读侧出口：与内存径同一脱敏（单行、有界、掩码宿主绝对路径），空串保持为空。

    快照与 rollout 存的是 ``str(exc)`` 原文。回退链靠「空串」判断要不要往下取原因，所以
    fallback 必须是空串——换成通用文案会让回退链误以为已经有原因。
    """
    return clip_text(sanitize_message(message, fallback=""))


def _snapshot_path(root: Path, run_id: str) -> Path | None:
    """``<root>/.heagent/runs/<run_id>.json``；run_id 不安全或路径越界时返回 ``None``。

    与 :func:`rollout_path` 同一道守卫（run_id 会拼进路径）：两处都从 :data:`_RUN_ID_PATTERN` 起步，
    不给「另一条读路径忘了校验」留口子。
    """
    if not _RUN_ID_PATTERN.match(run_id):
        return None
    base = WorkspacePaths.from_root(root).runs
    candidate = base / f"{run_id}.json"
    try:
        resolved = candidate.resolve()
        if not resolved.is_relative_to(base.resolve()):
            return None
    except OSError:
        return None
    return resolved


_TIMEOUT_KEY = "http_timeout"


def _belongs_to(snapshot: RunSnapshot, root: Path, run_id: str) -> bool:
    context = snapshot.context
    if context.run_id != run_id:
        return False
    # 旧快照缺工作区字段时沿用文件所在根，不能把模型补出的当前目录当成原项目。
    owner = context.state_root or (context.workspace_root if "workspace_root" in context.model_fields_set else None)
    return owner is None or Path(owner) == root


def _valid_timeout(reason: object, seconds: object) -> bool:
    return reason in ("hard", "idle", "tool") and isinstance(seconds, float) and math.isfinite(seconds) and seconds > 0


async def record_run_timeout(store: RunStore, root: Path, run_id: str, reason: str, seconds: float) -> None:
    """执行器已释放执行权。重新持锁复核快照，避免覆盖续跑或陈旧收尾写入的结果。"""
    if not _RUN_ID_PATTERN.fullmatch(run_id) or not _valid_timeout(reason, seconds):
        return
    async with file_lock(store.execution_lock_path(run_id), timeout=0):
        snapshot = await store.load(run_id)
        if snapshot is None or not _belongs_to(snapshot, root, run_id) or snapshot.context.status != "running":
            return
        metadata = snapshot.context.metadata
        if _snapshot_result(snapshot)[0] is not RunStatus.RUNNING:
            return
        if "workspace_root" not in snapshot.context.model_fields_set:
            snapshot.context.workspace_root = str(root)
        # 保留引擎状态、updated_at 和自动续跑资格。用原 ID 排除子运行继承的元数据。
        metadata[_TIMEOUT_KEY] = {"run_id": run_id, "reason": reason, "seconds": seconds}
        await store.save(snapshot)


def _snapshot_result(snapshot: RunSnapshot) -> tuple[RunStatus, str]:
    context = snapshot.context
    status = _SNAPSHOT_STATUS.get(str(context.status), RunStatus.FAILED)
    if status is RunStatus.RUNNING or (
        status is RunStatus.FAILED and context.metadata.get("stale_closed_run_id") == context.run_id
    ):
        metadata = context.metadata
        if metadata.get(CANCELLED_METADATA_KEY) is True:
            return RunStatus.CANCELLED, "run cancelled"
        timeout = metadata.get(_TIMEOUT_KEY)
        if (
            isinstance(timeout, dict)
            and timeout.get("run_id") == context.run_id
            and _valid_timeout(timeout.get("reason"), timeout.get("seconds"))
        ):
            return RunStatus.TIMED_OUT, deadline_message(timeout["reason"], timeout["seconds"])
    return status, (snapshot.error or "") if status is not RunStatus.COMPLETED else ""


def load_run_detail(root: Path, run_id: str, *, replay_end_is_cancel: bool = True) -> RunDetailResponse | None:
    """按盘上产物回填一次运行的详情；两处都读不出时返回 ``None``（端点回 ``unknown_run``）。

    读侧两级，**先精确后粗粒度**：

    1. 引擎快照 ``<root>/.heagent/runs/<run_id>.json``：有 ``status`` / ``final_answer`` / ``error``——
       回答重启后「这条 run 到底成没成、成的话答案是什么」。
    2. rollout ``<root>/.heagent/runs/<run_id>/rollout.jsonl``（需 ``EVENTS_ROLLOUT_ENABLED=true``）：
       只有终态事件，答案来自 ``assistant_message`` 的 content。快照被保留期清掉、rollout 还在时
       仍能给出答案。

    两者都没有 ⇒ ``None``。**不猜**：不按 prompt / 时间戳去模糊匹配「看起来像的那条」。
    """
    path = _snapshot_path(root, run_id)
    if path is not None and path.is_file():
        try:
            # 快照是跨进程产物：走 ``RunSnapshot`` 校验，字段漂移在这里显性失败而不是把半个 dict
            # 透给客户端。
            snapshot = RunSnapshot.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            safe_log(logger, logging.WARNING, "run detail: unreadable snapshot %s", path, exc_info=True)
            snapshot = None
        if snapshot is not None:
            if not _belongs_to(snapshot, root, run_id):
                return None
            status, error = _snapshot_result(snapshot)
            if status is RunStatus.FAILED and not error:
                # 快照把 error 写空（如 ``None``）而盘上 rollout 有真实原因时回退补齐；rollout 也
                # 读不出 ⇒ 保持空串——宁可诚实留空也不给假原因（不编造）。
                error = _rollout_error(root, run_id)
            error = _client_safe_error(error)
            return RunDetailResponse(
                run_id=run_id,
                status=status,
                answer=clip_text(snapshot.final_answer or "") if status is RunStatus.COMPLETED else "",
                error=error,
                live=False,
            )
    payloads = load_run_history(root, run_id)
    if not payloads:
        return None
    # 不吃「截断重放的末条」：反向扫描最后一条真实终态——超长已完成 run 的回退不再谎报 cancelled。
    last = payloads[_last_terminal_index(payloads)]
    terminal = _ROLLOUT_TERMINAL.get(last.kind)
    if terminal is None:
        return None
    # 合成 CANCELLED 行带的是回放层的说明（见 ``_MISSING_TERMINAL_NOTE``），不是 run 的失败原因，不冒充
    # ——与 :func:`_rollout_error` 同一立场。
    synthetic = last.kind is RunEventKind.CANCELLED and last.message == _MISSING_TERMINAL_NOTE
    if synthetic and not replay_end_is_cancel:
        terminal = RunStatus.RUNNING
    return RunDetailResponse(
        run_id=run_id,
        status=terminal,
        answer=last.text if terminal is RunStatus.COMPLETED else "",
        error=_client_safe_error(last.message) if terminal is not RunStatus.COMPLETED and not synthetic else "",
        live=False,
    )


def _first_hit(
    load_one: Callable[[Path, str], T | None],
    root: Path,
    extra_roots: Callable[[], list[Path]] | None,
    run_id: str,
) -> T | None:
    """主根优先；未命中再按序试 ``extra_roots()``，先命中先赢。

    ``extra_roots`` 是第二层查找域（项目级 run 落在**注册项目自己的根**下，服务启动工作区根查询不到）。
    callable 在**查询时**才调用——注册表增删项目即读即生效。``None`` ⇒ 单根行为保持。
    """
    hit = load_one(root, run_id)
    if hit is not None or extra_roots is None:
        return hit
    for extra_root in extra_roots():
        hit = load_one(extra_root, run_id)
        if hit is not None:
            return hit
    return None


def run_detail_source(
    root: Path,
    extra_roots: Callable[[], list[Path]] | None = None,
) -> RunDetailSource:
    """把项目根绑定成注入用的详情来源（``build_http_app(detail=...)`` 的形状）；``extra_roots`` 见 :func:`_first_hit`。"""

    # 保留旧回放调用方的合成结束语义。HTTP 详情只认有证据的取消。
    load_one = partial(load_run_detail, replay_end_is_cancel=False)

    def load(run_id: str) -> RunDetailResponse | None:
        return _first_hit(load_one, root, extra_roots, run_id)

    return load


def run_history_source(
    root: Path,
    extra_roots: Callable[[], list[Path]] | None = None,
) -> RunHistorySource:
    """把项目根绑定成注入用的回放来源（``build_http_app(history=...)`` 的形状）；``extra_roots`` 与详情源同义。"""

    def load(run_id: str) -> list[RunEventPayload] | None:
        return _first_hit(load_run_history, root, extra_roots, run_id)

    return load
