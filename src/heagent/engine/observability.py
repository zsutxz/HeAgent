"""运行时事件总线与轻量观察者（observability）。

本模块属于 ``engine/`` 运行时治理层（见 ``docs/frame/engine.md`` 4.12）。``EventBus`` 在进程内
发布结构化的 :class:`EngineEvent`（工具执行 started / completed / failed / blocked、迭代
事件等），并以有界 ``deque`` 保留近期事件供查询。``LoggingObserver`` 是默认观察者，把事件
镜像到标准日志。

设计：观察者异常被捕获并记录（``logger.exception``），**不影响**总线对其他观察者的派发，
也不打断主循环——可观测性故障不得中断 agent 运行。
"""

from __future__ import annotations

import logging
import time
from collections import deque
from typing import TYPE_CHECKING, Any, Protocol

from pydantic import BaseModel, Field

from heagent.engine.context import iso_now
from heagent.pub.safe_logging import redact_mapping, redact_secrets, safe_log

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

logger = logging.getLogger(__name__)


def elapsed_ms(started: float) -> int:
    """``perf_counter`` 起点 → 整数毫秒（下取整，非负）：run / 工具 / 门事件的统一耗时换算。"""
    return max(int((time.perf_counter() - started) * 1000), 0)


def _emit_step_event(
    emit: Callable[..., None] | None,
    kind: str,
    *,
    step: Any,
    story: Any,
    duration_ms: int = 0,
    error_kind: str = "",
    **extra: Any,
) -> None:
    """工作流观测事件的**唯一**隔离包装（Phase 5 C1；A27 统一）：emit-None 早退 + try/except
    + ``safe_log`` 忽略——可观测性不得改变业务控制流。

    ``step`` / ``story`` 是鸭子契约（引擎侧传 ``WorkflowStepResource`` / ``StorySpec``，CLI
    质量门传宿主对象）：属性访问故障与 emit 异常同在隔离内，绝不传播进业务流，payload
    构造因此也在隔离内。``duration_ms`` / ``error_kind`` 进 details，由传输层
    ``from_engine_event`` 提升到 RunEvent 顶层（EngineEvent 模型与 GUI 消费面不动）。
    ``**extra`` 的取值在调用方实参处求值——调用方只应传自有类型化模型字段或字面量。
    """
    if emit is None:
        return
    try:
        payload: dict[str, Any] = {
            "step": step.name,
            "story": story.id if story is not None else "",
            "duration_ms": duration_ms,
            "error_kind": error_kind,
            **extra,
        }
        emit(kind, details=payload)
    except Exception:  # noqa: BLE001 - 观测失败仅告警
        safe_log(logger, logging.WARNING, "workflow step event %r emit failed; ignored", kind, exc_info=True)


class EngineEvent(BaseModel):
    """loop engine 发出的结构化运行时事件。"""

    event_type: str
    timestamp: str = Field(default_factory=iso_now)
    # 关联 run_id（顶层无则留空）。
    run_id: str = ""
    # 关联迭代轮次。
    iteration: int = 0
    # 关联工具名（非工具事件留空）。
    tool_name: str = ""
    # 该工具调用的「作用对象」摘要（读写的文件 / 执行的命令 / 委派的子 Agent 角色）。
    # 独立成字段而非塞进 ``details``：日志按段渲染 ``target=…``，运维不必在 dict 里翻找；
    # 空串表示不适用（非工具事件）。
    target: str = ""
    # 自由扩展字段（如 mode / sandbox_profile / content_length / error）。
    details: dict[str, Any] = Field(default_factory=dict)


class EventObserver(Protocol):
    """引擎事件的观察者接口（结构化鸭子类型）。

    实现须知：
        ``handle`` 由 ``EventBus.emit`` 在调用方协程中**同步派发**、不另起 task。
        自定义观察者的 ``handle`` **不得**做阻塞 I/O 或耗时 CPU 计算——阻塞会直接
        拖慢 agent 主循环。默认 ``LoggingObserver`` 的 ``handle`` 仅调 ``logger.log``，
        是安全的（P1-3 协议约束标注）。
    """

    def handle(self, event: EngineEvent) -> None:
        """消费一个事件。

        该方法被 ``EventBus.emit`` 在当前协程上下文中同步调用；**不得阻塞**。
        """


class LoggingObserver:
    """默认观察者：把事件镜像到 logger（默认 INFO 级），并对载荷做启发式脱敏。

    两处刻意选择：

    - **脱敏而非截断**：``target`` 对 ``shell`` 是**不截断**的完整命令
      （:data:`~heagent.tools.call_summary._NO_TRUNCATE_TOOLS`，审查需要原文），
      故这里按凭证**形态**掩码（:func:`~heagent.pub.safe_logging.redact_secrets`），
      既不丢命令结构，也不把 ``API_KEY=…`` / ``sk-…`` 写进日志文件。
    - **故障隔离**：走 :func:`~heagent.pub.safe_logging.safe_log`——日志设施故障
      只该降级成「少一条日志」，不得让 ``EventBus.emit`` 的调用方失败。

    ⚠ 脱敏是启发式，**非安全边界**；``<root>/.heagent/runs/`` 的 run 快照与 rollout
    按设计保存完整 prompt（见 ``safe_logging`` 模块 docstring）。
    """

    def __init__(self, *, level: int = logging.INFO) -> None:
        self._level = level

    def handle(self, event: EngineEvent) -> None:
        """把一条事件镜像成一行日志（脱敏后），并吞掉日志设施自身的故障。

        与协议条款同口径：本方法在 ``emit`` 的调用协程里同步跑，不得阻塞；走
        ``safe_log`` 意味着日志写失败只会少一行，绝不把异常抛回业务控制流。
        """
        safe_log(
            logger,
            self._level,
            "engine event=%s run=%s iteration=%s tool=%s target=%s details=%s",
            event.event_type,
            event.run_id or "-",
            event.iteration,
            event.tool_name or "-",
            redact_secrets(event.target) or "-",
            redact_mapping(event.details),
        )


class EventBus:
    """进程内事件总线，带界保留近期事件。"""

    def __init__(
        self,
        observers: Iterable[EventObserver] | None = None,
        *,
        retain: int = 200,
    ) -> None:
        # 观察者列表；emit 时按序同步派发。
        self._observers = list(observers or [])
        # 有界缓冲：仅保留最近 retain 条事件，避免内存无限增长。
        self._events: deque[EngineEvent] = deque(maxlen=retain)

    def subscribe(self, observer: EventObserver) -> None:
        """为后续事件注册一个观察者。"""
        self._observers.append(observer)

    def emit(self, event: EngineEvent) -> None:
        """把一个已构建的事件发布给全部观察者。

        观察者抛出的异常被捕获并记录，不影响其他观察者，也不向调用方传播。
        """
        self._events.append(event)
        for observer in self._observers:
            try:
                observer.handle(event)
            except Exception:
                safe_log(
                    logger,
                    logging.ERROR,
                    "Event observer failed for event '%s'",
                    event.event_type,
                    exc_info=True,
                )

    def publish(
        self,
        event_type: str,
        *,
        run_id: str = "",
        iteration: int = 0,
        tool_name: str = "",
        target: str = "",
        details: dict[str, Any] | None = None,
    ) -> EngineEvent:
        """一步构建并发送一个事件（EngineContainer.events.publish 的常用入口）。"""
        event = EngineEvent(
            event_type=event_type,
            run_id=run_id,
            iteration=iteration,
            tool_name=tool_name,
            target=target,
            details=details or {},
        )
        self.emit(event)
        return event

    @property
    def recent_events(self) -> list[EngineEvent]:
        """返回内存中保留的近期事件列表（拷贝）。"""
        return list(self._events)
