"""Run 级「无进展」看门狗（P4，配置键 ``run_idle_timeout_seconds``，默认 ``0`` = 关）。

**它答什么**：一次 run 卡住时，盘上三条既有信号都判不出来 —— ``updated_at`` 只在轮边界刷新、
``.alive`` 心跳只覆盖工具在途、执行权锁只说明「有人在跑」。provider 调用挂死时三条全静默，
用户只能等到 ``run_stale_idle_hours``（默认 6h）的陈旧兜底。本模块把「多久没进展」变成 run 内
的**主动**判据：阈值内没有任何进展点 ⇒ 走既有 ``on_run_failed`` 收尾成 FAILED，错误文本
``idle timeout after <N>s (no progress)``。

**进展点由调用方刷**（非流式 ``run_lifecycle.execute_run`` / 流式 ``stream_runtime.stream_run``）：
每轮 LLM 调用前、assistant 回复落上下文后、工具批次前后、以及**每个流式 chunk**。

**在途工具区间不计静默**（:meth:`IdleWatchdog.hold`）：工具合法地可以跑数分钟（``shell`` 的
``timeout`` 可到分钟级），把它算成「无进展」就是误杀。代价是**挂死的工具**不归 P4 管 ——
那条路由 ledger 的 120s 租约（``tool_execution._renew_ledger_lease``，在途续租、过期即孤儿）
与 ``run_stale_idle_hours`` 的 6h 陈旧兜底负责，P4 **不取代**它们（E86 R5 的边界）。

**默认关 = 零开销**：阈值 ``<= 0`` 时 :meth:`IdleWatchdog.start` 直接返回、不建任务 ⇒
不占事件循环、不打日志、不进 ``asyncio.all_tasks()``。

**取消语义**：命中阈值时本模块只做两件事 —— 写 ``RunContext.metadata["idle_timeout_seconds"]``、
``task.cancel()`` 掉 run 任务。把它转成 FAILED 的是 run 体的 ``except asyncio.CancelledError`` 分支
（见 :func:`idle_timeout_error_from`）：那里用**既有** ``on_run_failed`` 收尾，不新造失败路径。
``record_user_cancel`` 不会误写 ``metadata["cancelled"]``——它先看 ``loop.user_cancel_requested``，
而看门狗从不置该位（``agent/cancel_runtime.py`` 的 docstring 已把这一档写明）。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING

from heagent.pub.safe_logging import safe_log

if TYPE_CHECKING:
    from collections.abc import Iterator

    from heagent.engine import RunContext

#: 记录器名沿用 ``heagent.agent.run_lifecycle``：P4 的告警与失败收尾在日志面属同一族
#: （``logs/heagent-*.log`` 的 ``[heagent.agent.run_lifecycle]`` 前缀与 caplog 过滤面）。
logger = logging.getLogger("heagent.agent.run_lifecycle")

#: 命中阈值时写进 ``RunContext.metadata`` 的键（值 = 阈值秒数，审计面据此看出「是哪条判据停的」）。
IDLE_TIMEOUT_METADATA_KEY = "idle_timeout_seconds"

#: 静默期告警节拍：每多少秒一条 WARNING（R5「每分钟一条」）。测试可注入更短的值。
DEFAULT_WARNING_INTERVAL_SECONDS = 60.0

#: 看门狗自检节拍的上/下界：阈值很短（测试里的 0.5s）时要能及时反应，阈值很长（小时级）时也别空转。
_MIN_TICK_SECONDS = 0.02
_MAX_TICK_SECONDS = 1.0


class IdleTimeoutError(RuntimeError):
    """「无进展超时」——错误文本即 ``idle timeout after <N>s (no progress)``。"""


def idle_timeout_message(seconds: float) -> str:
    """失败文本的**唯一**构造点（判据 ``grep "idle timeout after"`` 与文档引用同一句话）。"""
    return f"idle timeout after {seconds:g}s (no progress)"


class IdleWatchdog:
    """一次 run 的无进展看门狗（一条 asyncio 任务；阈值 ``<= 0`` 时**不建**任务）。"""

    def __init__(
        self,
        run_context: RunContext,
        *,
        timeout: float | None = None,
        warning_interval: float = DEFAULT_WARNING_INTERVAL_SECONDS,
    ) -> None:
        """``timeout=None`` ⇒ 起跑时读 ``settings.run_idle_timeout_seconds``（生产路径）。"""
        self.run_context = run_context
        self._timeout_arg = timeout
        self._timeout = 0.0
        self._warning_interval = max(warning_interval, 0.0)
        self._task: asyncio.Task[None] | None = None
        self._run_task: asyncio.Task[object] | None = None
        self._fired = False
        self._last_progress = 0.0
        self._last_warning = 0.0
        self._holds = 0

    # ── 生命周期 ──

    def start(self) -> None:
        """建任务（阈值 ``<= 0`` ⇒ 什么都不做：零任务、零日志、零开销）。幂等。

        **先清掉 ``metadata`` 上的残留标记**：``resume()`` 从盘上快照重建 context 时会连同上一次尝试留下的
        ``idle_timeout_seconds`` 一起恢复 —— 不清的话，本次 run 里用户按 Ctrl+C 会被
        :meth:`timeout_error` 的同名判断误读成「看门狗击杀」，取消变成 idle timeout 失败。
        """
        if self._task is not None:
            return
        self.run_context.metadata.pop(IDLE_TIMEOUT_METADATA_KEY, None)
        timeout = self._timeout_arg if self._timeout_arg is not None else _configured_timeout()
        if timeout <= 0:
            return
        self._timeout = timeout
        now = time.monotonic()
        self._last_progress = now
        self._last_warning = now
        self._run_task = asyncio.current_task()
        self._task = asyncio.create_task(self._watch(), name=f"idle-watchdog:{self.run_context.run_id}")

    async def stop(self) -> None:
        """取消并等待任务结束（幂等；run 体 ``finally`` 的固定调用点）。"""
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    @property
    def task(self) -> asyncio.Task[None] | None:
        """当前监控任务；``None`` = 未启动或已停（「默认 0 零任务」判据看它）。"""
        return self._task

    @property
    def timeout(self) -> float:
        """生效阈值（0 = 关）。"""
        return self._timeout

    @property
    def fired(self) -> bool:
        """本次 run 是否已被看门狗判过超时（内存态，**不**读盘上 metadata）。"""
        return self._fired

    def timeout_error(self) -> IdleTimeoutError | None:
        """本实例是否亲手判过超时；是 ⇒ 返回待抛的异常，否 ⇒ ``None``。

        run 体的 ``except asyncio.CancelledError`` 分支据此把「看门狗击杀」与「用户取消」分开：
        看门狗档走既有 ``on_run_failed``，用户档照旧 ``record_user_cancel``。

        **判据是内存态的 ``fired`` 而不是 ``metadata`` 上的键**：键会随快照持久化并在 ``resume()`` 时
        被恢复，拿它当判据会让「续跑一条曾被看门狗击杀的 run、之后用户自己取消」被误记成 idle timeout
        失败（用户取消标记 ``metadata["cancelled"]`` 丢失 ⇒ 自动续跑会把它续起来）。
        """
        if not self._fired:
            return None
        return IdleTimeoutError(idle_timeout_message(self._timeout))

    # ── 进展点 ──

    def touch(self) -> None:
        """记一次进展（同步、无锁；事件循环单线程，单赋值即原子）。"""
        self._last_progress = time.monotonic()

    @contextmanager
    def hold(self) -> Iterator[None]:
        """在途区间：期间不计静默（长工具不误杀），退出时重置起点。

        用计数而非布尔：工具批次内并发执行，且未来可能嵌套（子 Agent）。异常也走 ``finally``
        复位，不会让一次失败的调用把看门狗永久挂成「不计时」。
        """
        self._holds += 1
        try:
            yield
        finally:
            self._holds -= 1
            self.touch()

    # ── 监控循环 ──

    async def _watch(self) -> None:
        tick = min(max(self._timeout / 4.0, _MIN_TICK_SECONDS), _MAX_TICK_SECONDS)
        if self._warning_interval > 0:
            # 自检节拍不得比告警节拍还粗：否则「每分钟一条 WARNING」会退化成「每 tick 才查一次」，
            # 注入短节拍（测试 / 极小阈值）时整条告警都不会出现。
            tick = min(tick, max(self._warning_interval / 2.0, _MIN_TICK_SECONDS))
        while True:
            await asyncio.sleep(tick)
            now = time.monotonic()
            if self._holds > 0:
                self._last_progress = now  # 在途工具：合法长耗时，不算静默
                continue
            idle = now - self._last_progress
            if idle >= self._timeout:
                self._fire(idle)
                return
            if self._warning_interval > 0 and now - self._last_warning >= self._warning_interval:
                self._last_warning = now
                safe_log(
                    logger,
                    logging.WARNING,
                    "idle watchdog: run '%s' has made no progress for %.1fs (timeout %.1fs)",
                    self.run_context.run_id,
                    idle,
                    self._timeout,
                )

    def _fire(self, idle: float) -> None:
        """超阈值：写标记 + 取消 run 任务（转 FAILED 的责任在 run 体的取消分支）。"""
        self._fired = True
        self.run_context.metadata[IDLE_TIMEOUT_METADATA_KEY] = self._timeout
        safe_log(
            logger,
            logging.WARNING,
            "idle watchdog: run '%s' idle for %.1fs (timeout %.1fs) — failing the run",
            self.run_context.run_id,
            idle,
            self._timeout,
        )
        task = self._run_task
        if task is not None and not task.done():
            task.cancel()


def _configured_timeout() -> float:
    """读阈值（进程级缓存的 settings；``.env`` 改完必须重启进程才生效）。"""
    from heagent.config import get_settings

    try:
        return float(get_settings().run_idle_timeout_seconds)
    except (TypeError, ValueError):  # 配置层已校验，这里只兜「被别处塞进坏值」的极端情形
        return 0.0
