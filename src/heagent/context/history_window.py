"""会话历史的注入窗口：把「读到的全部历史」裁到 prompt 预算内（T-20261208-1 待定①）。

与 :mod:`heagent.context.compressor` 的分工：

- 压缩器按**本 run 的实际用量**折叠上下文（阈值 = ``MAX_CONTEXT_TOKENS`` × 系数），作用于运行中，
  代价是一次摘要调用；
- 本模块只在**续会话的注入点**按 token 预算保留最近若干轮，作用于 run 起步前，不需要模型调用。
  它是「默认径续最近会话」（A1）之后必然要有的那个上限：不加上限，会话越用越长，prompt 单调
  上涨直到撞 provider 的窗口。

三条口径：

- 裁掉的只是**注入**：会话文件仍由 ``SessionStore.save`` 写回全量（调用方把被裁前缀记进
  ``AgentState.history_prefix``，收尾时拼回），存储不因预算变短；
- 裁剪落在**工具事务边界**上：窗口首条不得是 ``TOOL``（它的 assistant ``tool_calls`` 已被裁在
  窗口外，孤立的工具结果会被 provider 拒收）；反之窗口首条是带 ``tool_calls`` 的 assistant 时，
  其结果紧随其后、必在窗口内，无需额外处理；
- ``max_tokens <= 0`` = 不限（逐字旧行为），预算判断用 :func:`heagent.context.tokens.count_tokens`
  的估算值（与压缩阈值同一套口径，含模型校准系数）。
"""

from __future__ import annotations

import logging

from heagent.context.tokens import count_tokens
from heagent.pub.types import Message, Role

logger = logging.getLogger(__name__)


def fit_history_window(messages: list[Message], *, max_tokens: int, model: str | None = None) -> list[Message]:
    """在 token 预算内保留**最近**若干条历史；返回窗口（可能是空列表）。

    从尾部往前累加，超预算即停；随后把窗口首部的孤立 ``TOOL`` 消息剥掉（见模块 docstring 的
    事务边界口径）。整段超预算时返回空列表——等价于「没有历史可注入」，与修复前的行为一致。
    """
    if max_tokens <= 0 or not messages:
        return messages
    total = count_tokens(messages, model=model)
    if total <= max_tokens:
        return messages
    start = len(messages)
    used = 0
    while start > 0:
        cost = count_tokens([messages[start - 1]], model=model)
        if used + cost > max_tokens:
            break
        used += cost
        start -= 1
    while start < len(messages) and messages[start].role is Role.TOOL:
        start += 1
    window = messages[start:]
    if logger.isEnabledFor(logging.DEBUG):
        logger.debug(
            "Session history window: kept %d/%d messages (~%d/~%d tokens, budget %d)",
            len(window),
            len(messages),
            count_tokens(window, model=model),
            total,
            max_tokens,
        )
    return window
