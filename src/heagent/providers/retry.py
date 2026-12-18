"""错误分类与差异化重试策略。

将 Provider 调用错误分为四类：
  - RATE_LIMITED (429): 限流，不重试（需等待限流窗口重置）
  - AUTH_FAILED (401/403): 认证失败，不重试（需修正密钥）
  - TRANSIENT (5xx/超时): 临时错误，使用指数退避 + 随机抖动重试
  - NON_TRANSIENT (其他): 非临时错误，不重试

本模块同时是「哪类错误值得换一个 provider / 换一把密钥」判据的**唯一来源**。三个消费方立场
不同，且各有理由——**不要合并成一套**：

  - ``ProviderChain``（固定回退列表）：RATE_LIMITED / AUTH_FAILED / TRANSIENT 回退，即
    「非 NON_TRANSIENT 都回退」。列表里的 provider 各自持有有效密钥，认证失败换一家就能救
    （``tests/providers/test_chain.py`` 有专测）。
  - ``RoutingProvider``（池内换档）：RATE_LIMITED / TRANSIENT 外加
    404 model 不可用（:func:`is_pool_fallback_error`）。池内换档会**静默改掉用户选定的模型**，
    认证失败属配置问题、坏请求换档也不会好，不该偷偷换；404 死档位是唯一例外——换兄弟档位正是解。
  - ``KeyRotatingProvider``（换同一 provider 的密钥）：RATE_LIMITED / AUTH_FAILED。换密钥
    正是认证失败的解。**404「模型不可用」刻意不在这一档**（2026-12-08 用户裁定，审计 L12）：
    换密钥治不了「这个账号组里没开通这个模型」，那是池内换档的活（见上条），混进来只会把
    「该换档」误当「该换 key」，白打一次同 provider。
  - ``SwitchableProvider`` **不做自动回退**（2026-12-17 用户裁定）：只按用户选择（``/provider``）
    工作；指定 provider 连不上时由 ``AgentLoop`` 经 :func:`call_with_connect_retry` /
    :func:`stream_with_connect_retry` 等一段时间后重试**同一个** provider，不静默换 vendor。
"""

from __future__ import annotations

import asyncio
import logging
import random
from enum import StrEnum
from typing import TYPE_CHECKING, NoReturn, TypeVar

from heagent.pub.exceptions import (
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

logger = logging.getLogger(__name__)

_ResultT = TypeVar("_ResultT")
_ChunkT = TypeVar("_ChunkT")

#: 连接失败重试判据的消息关键词（无 HTTP 状态码的连接层失败；见 :func:`is_connection_failure`）。
_CONNECTION_ERROR_KEYWORDS: tuple[str, ...] = (
    "connection",
    "connect",
    "timed out",
    "timeout",
    "unreachable",
    "disconnected",
    "reset by peer",
    "broken pipe",
    "name or service not known",
    "nodename nor servname",
    "getaddrinfo",
    "network",
)
#: 网关/请求超时状态码同样按「连不上」处理（上游已接收请求但没回响应）。
_CONNECTION_ERROR_STATUSES: frozenset[int] = frozenset({408, 504, 524})

# HTTP 状态 → 错误类别的判据字面量（分类唯一来源，见模块 docstring）。
_HTTP_REQUEST_TIMEOUT = 408
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_NOT_FOUND = 404
_HTTP_SERVER_ERROR_MIN = 500
_HTTP_SERVER_ERROR_MAX = 599
_HTTP_GATEWAY_TIMEOUT = 504

#: 「该模型/档位不可用」的中文方言（one-api / new-api 系中转站对未开通模型的标准回执）。
#: 与英文四短语同义，单列一张表：中文措辞里没有 "model" 子串，混进英文判断会被 ``"model" in lowered``
#: 这道前置条件整体挡掉（2026-12-08 审查 L11）。
_MODEL_UNAVAILABLE_CJK: tuple[str, ...] = (
    "无可用渠道",
    "模型不存在",
    "不支持该模型",
    "模型未开通",
)


class ErrorCategory(StrEnum):
    """错误分类枚举。"""

    RATE_LIMITED = "rate_limited"  # 限流错误（429）
    AUTH_FAILED = "auth_failed"  # 认证失败（401/403）
    TRANSIENT = "transient"  # 临时错误（5xx/超时）→ 可重试
    NON_TRANSIENT = "non_transient"  # 非临时错误 → 不重试


def _classify(status: int | None, message: str) -> ErrorCategory:
    """根据状态码和消息文本分类错误的纯函数（供 classify_error/classify_exception 共享）。

    分类优先级：429 > 401/403 > 5xx > 其他（默认 NON_TRANSIENT）
    """
    msg = message.lower()

    if status is not None and status > 0:
        if status == _HTTP_TOO_MANY_REQUESTS:
            return ErrorCategory.RATE_LIMITED
        if status in (401, 403):
            return ErrorCategory.AUTH_FAILED
        if _HTTP_SERVER_ERROR_MIN <= status <= _HTTP_SERVER_ERROR_MAX:
            return ErrorCategory.TRANSIENT
        return ErrorCategory.NON_TRANSIENT

    # 限流：429 状态码或消息中包含 rate/429
    if status == _HTTP_TOO_MANY_REQUESTS or "rate" in msg or "429" in msg:
        return ErrorCategory.RATE_LIMITED
    # 认证失败：401/403 状态码或消息中包含 auth/401/forbidden
    if status in (401, 403) or "auth" in msg or "401" in msg or "forbidden" in msg:
        return ErrorCategory.AUTH_FAILED
    # 临时错误：5xx 状态码或超时/连接/过载关键词。
    # OpenAI SDK 的 APITimeoutError.message="Request timed out."（含 "timed out" 不含 "timeout"）、
    # APIConnectionError.message="Connection error."——须同时覆盖，否则单 provider 配置下这类典型
    # 瞬时错误会被误判为 NON_TRANSIENT 而不重试、ProviderChain 也不回退（违反 spec I/O 矩阵）。
    if (
        status in (503, 502, 500)
        or "timeout" in msg
        or "timed out" in msg
        or "connection" in msg
        or "503" in msg
        or "overload" in msg
    ):
        return ErrorCategory.TRANSIENT
    # 默认归为非临时错误
    return ErrorCategory.NON_TRANSIENT


def _extract_status_message(error: Exception) -> tuple[int | None, str]:
    """从任意异常中 duck-type 提取状态码与消息。

    兼容 HeAgent ProviderError（.status_code/.message）与 OpenAI/Anthropic SDK 的
    APIStatusError（.status_code/.message），以及任意 Exception（str()）。
    """
    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(error, "status", None)
    message = getattr(error, "message", None) or str(error)
    return status, message


def wrap_provider_error(error: Exception) -> ProviderError:
    """将任意异常（含原始 SDK 异常）包装为 ProviderError，保留状态码。

    供 provider 源头（OpenAI/Anthropic）统一包装 SDK 抛出的 APIStatusError /
    APIConnectionError / APITimeoutError 等异常，使下游 KeyRotatingProvider /
    retry 中间件 / ProviderChain 始终面对 HeAgentError 体系内的异常——避免裸 SDK
    异常穿透导致密钥轮换/retry 死代码与非框架异常崩溃。

    状态码与消息提取复用 _extract_status_message（duck-type status_code/status/
    message），保证 chain._raise_provider_error 与 provider 包装行为一致（DRY 单一来源）。

    只保证「是 ProviderError」，不分细分类型——需要细分（认证 / 限流 / 超时）的
    raise 点用 :func:`raise_provider_error`。
    """
    status, message = _extract_status_message(error)
    return ProviderError(message, status_code=status)


def _is_timeout(status: int | None, message: str) -> bool:
    """超时判据（与 :func:`_classify` 的 TRANSIENT 分支同一批关键词，取交集子集）。

    连接类错误（``APIConnectionError``）刻意不算超时：换 provider 有意义，等一等没有。
    """
    if status in (_HTTP_REQUEST_TIMEOUT, _HTTP_GATEWAY_TIMEOUT):
        return True
    msg = message.lower()
    return "timed out" in msg or "timeout" in msg


def raise_provider_error(error: Exception) -> NoReturn:
    """抛出**最精确**的 Provider 异常（认证 / 限流 / 超时 / 其余通用）并保留 cause 链。

    provider 源头与回退层共用这一个 raise 入口，因此「哪类错误带哪个错误码」只在这里
    判定（判据仍是 :func:`_classify`，与回退策略看到的类别同一份）。已经是 ProviderError
    的原样上抛——不二次包装（双层包装会污染 ``__cause__`` 判据）。
    """
    if isinstance(error, ProviderError):
        raise error
    status, message = _extract_status_message(error)
    category = _classify(status, message)
    if category is ErrorCategory.AUTH_FAILED:
        raise ProviderAuthError(message, status_code=status) from error
    if category is ErrorCategory.RATE_LIMITED:
        raise ProviderRateLimitError(message, status_code=status) from error
    if _is_timeout(status, message):
        raise ProviderTimeoutError(message, status_code=status) from error
    raise ProviderError(message, status_code=status) from error


def classify_error(error: ProviderError) -> ErrorCategory:
    """分类 Provider 错误（委托 classify_exception，保留独立签名供类型 narrowing 与测试引用）。

    分类优先级：429 > 401 > 5xx > 其他
    """
    return classify_exception(error)


def classify_exception(error: Exception) -> ErrorCategory:
    """对任意异常（含原始 SDK 异常，非 ProviderError）进行分类。

    供 ProviderChain 决定是否回退：仅 RATE_LIMITED/AUTH_FAILED/TRANSIENT 可回退，
    NON_TRANSIENT（400/422 等客户端错误）不应回退——切换 Provider 不会令坏请求变好。
    """
    return _classify(*_extract_status_message(error))


def is_connection_failure(error: Exception) -> bool:
    """连接失败（连不上 / 超时）判据：命中即等待固定间隔后重试**同一** provider。

    与 ``TRANSIENT`` 刻意收窄不同：5xx 是上游已响应（归既有瞬时指数退避），这里只认
    「没连上」——无 HTTP 状态码的连接层错误（SDK 的 APIConnectionError / APITimeoutError /
    DNS 失败等），以及 408/504/524 网关超时。
    """
    status, message = _extract_status_message(error)
    if status in _CONNECTION_ERROR_STATUSES:
        return True
    if status is not None and status > 0:
        return False
    lowered = message.lower()
    return any(keyword in lowered for keyword in _CONNECTION_ERROR_KEYWORDS)


def is_pool_fallback_error(error: Exception) -> bool:
    """池内换档是否值得：RATE_LIMITED / TRANSIENT 外加 404 model 不可用触发回退。

    ``RoutingProvider``（声明式路由池）用本判据决定是否换到兄弟档位——换档会静默改掉
    用户选定的模型，故 AUTH_FAILED（配置问题）与其余 NON_TRANSIENT（坏请求）都不回退。
    唯一例外是 404 且消息指明 model 不可用——该档位已死，换兄弟档位正是解。
    ``SwitchableProvider`` **不再自动回退**（见模块 docstring），不在本判据的消费方之列。

    与另两方**有意不同**（见模块 docstring 策略矩阵）：``ProviderChain`` 与 ``KeyRotatingProvider``
    都回退 AUTH_FAILED——前者换一家 provider 就能救，后者换一把密钥正是解。
    """
    status, message = _extract_status_message(error)
    lowered = message.lower()
    # 措辞集是「model 不可用」的方言表，每条都来自真实端点：OpenAI 兼容 / 分组白名单 / 中转站。
    # "no route" 来自中转站对**该模型名没开通线路**的 404（"no route available for the requested
    # model"）——与另三种同义；漏掉的方言会让死档位连一次兄弟档位都不试，整个 run 直接失败。
    #
    # 中文方言单列（2026-12-08 审查 L11）：国内 one-api / new-api 系对「该分组没开通此模型」回
    # 「当前分组 default 下对于模型 gpt-4o 无可用渠道」——整串既不含 "model" 也不含英文那四短语，
    # 原文条件下一条都不命中 ⇒ 落 NON_TRANSIENT、死档位不换档。中文措辞本身已足够专指「模型不可用」，
    # 故**不再**额外要求 "model" 子串；外层的 ``status == 404`` 仍是一道门（回 503 的情况由
    # TRANSIENT 分支兜住，不走这里）。
    model_unavailable = status == _HTTP_NOT_FOUND and (
        (
            "model" in lowered
            and (
                "not supported" in lowered
                or "not found" in lowered
                or "does not exist" in lowered
                or "no route" in lowered
            )
        )
        or any(phrase in message for phrase in _MODEL_UNAVAILABLE_CJK)
    )
    return model_unavailable or classify_exception(error) in (ErrorCategory.RATE_LIMITED, ErrorCategory.TRANSIENT)


async def retry_with_backoff(
    fn: Callable[[], Awaitable[object]],
    *,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
) -> object:
    """对异步函数执行指数退避重试（仅针对 TRANSIENT 错误）。

    退避策略：delay = min(base_delay * 2^attempt + random_jitter, max_delay)
    随机抖动（0~1秒）防止多个客户端同时重试造成惊群效应。

    参数：
        fn: 要重试的异步函数
        max_attempts: 最大尝试次数
        base_delay: 基础延迟（秒）
        max_delay: 最大延迟上限（秒）
    返回：
        fn() 的成功返回值
    异常：
        非临时错误立即抛出；重试耗尽后抛出最后一次错误
    """
    last_error: Exception | None = None

    for attempt in range(max_attempts):
        try:
            return await fn()
        except ProviderError as e:
            category = classify_error(e)
            # 只有临时错误才重试，其他类型立即抛出
            if category != ErrorCategory.TRANSIENT:
                raise
            last_error = e
            # 最后一次不等待，直接进入下一次循环抛出
            if attempt < max_attempts - 1:
                # 抖动只用于分散重试时刻，不承担密码学用途。
                delay = min(base_delay * (2**attempt) + random.uniform(0, 1), max_delay)  # nosec B311
                await asyncio.sleep(delay)

    raise last_error or ProviderError("Retry exhausted")


async def _pause_before_retry(error: Exception, *, delay: float, label: str) -> None:
    """连接失败重试前的共享等待点：告警措辞与休眠单源，防两处循环措辞漂移。

    ``retry_with_backoff`` 刻意不用本点——它是有限次数 + 指数退避 + TRANSIENT 判据，
    与连接失败重试（无限 + 固定间隔）形状不同，不共享循环核。
    """
    logger.warning(
        "%s connection failed (%s); retrying in %gs",
        label,
        classify_exception(error).value,
        delay,
    )
    await asyncio.sleep(delay)


async def call_with_connect_retry(
    fn: Callable[[], Awaitable[_ResultT]],
    *,
    delay: float = 180.0,
    label: str = "provider",
) -> _ResultT:
    """连接失败时等 ``delay`` 秒再重试同一调用，直到成功（其他错误原样上抛）。

    无限重试是刻意的：指定 provider 连不上时不换 vendor，等三分钟再试；取消
    （``asyncio.CancelledError``）可随时打断等待（它不是 ``Exception`` 子类，不在此捕获）。
    """
    while True:
        try:
            return await fn()
        except Exception as error:  # noqa: BLE001 — 只重试连接失败，其余原样上抛
            if not is_connection_failure(error):
                raise
            await _pause_before_retry(error, delay=delay, label=label)


async def stream_with_connect_retry(
    factory: Callable[[], AsyncIterator[_ChunkT]],
    *,
    delay: float = 180.0,
    label: str = "provider",
) -> AsyncIterator[_ChunkT]:
    """流式调用的连接失败重试：仅在**尚未下发任何 chunk** 时重试（防重复前缀）。"""
    while True:
        delivered = False
        try:
            async for chunk in factory():
                delivered = True
                yield chunk
            return
        except Exception as error:  # noqa: BLE001 — 只重试连接失败，其余原样上抛
            if delivered or not is_connection_failure(error):
                raise
            await _pause_before_retry(error, delay=delay, label=f"{label} stream")
