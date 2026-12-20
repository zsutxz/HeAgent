"""可切换 Provider — 运行时在多个 LLM provider 之间**手动**切换。

``SwitchableProvider`` 只保留手动切换：用户通过 ``/provider`` 命令主动选择 provider。
**不自动回退**（2026-12-17 用户裁定）：指定 provider 失败时不会静默换到池中另一个 vendor，
连接失败后的等待重试由 ``AgentLoop``（``call_with_connect_retry`` /
``stream_with_connect_retry``）对**同一个** provider 执行。

每个命名 provider 持有独立的实例（含各自 API key、base_url、model），切换即时生效，
不会丢失未完成的上下文。
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from heagent.providers.base import BaseProvider, ProviderMetadata, ProviderSummary
from heagent.providers.metadata_cache import ProviderMetadataCache
from heagent.pub.exceptions import ConfigurationError

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from heagent.pub.types import Message, ProviderResponse, ToolSchema

logger = logging.getLogger(__name__)


class SwitchableProvider:
    """持有多个命名 provider 并可运行时手动切换（不做自动回退）。

    实现了 ``BaseProvider`` 协议，对 ``AgentLoop`` 完全透明——它只看到「一个 provider」，
    切换发生在内部委托层。

    示例：
        sp = SwitchableProvider({
            "deepseek": OpenAIProvider(api_key="sk-xxx", model="deepseek-v4-pro", base_url="..."),
            "kimi":     OpenAIProvider(api_key="sk-yyy", model="kimi-k3", base_url="..."),
        }, default="deepseek")

        await sp.send(messages)          # 使用 deepseek
        await sp.switch("kimi")
        await sp.send(messages)          # 现在使用 kimi
    """

    def __init__(
        self,
        providers: dict[str, BaseProvider],
        *,
        default: str,
        metadata_cache: ProviderMetadataCache | None = None,
    ) -> None:
        """初始化可切换 provider 池。

        Args:
            providers: ``{名称: provider 实例}`` 的字典，名称即 ``/provider <name>`` 中的 name。
            default: 初始活跃 provider 的名称，必须在 providers 中存在。
            metadata_cache: 可选的元数据缓存实例（调容量 / 共享观测面用）；None 则自建默认容量。
        """
        if not providers:
            raise ConfigurationError("SwitchableProvider requires at least one provider")
        if default not in providers:
            raise ConfigurationError(f"Default provider {default!r} not in provider pool")
        self._providers = dict(providers)
        self._active: str = default
        # 防并发 switch/send/stream 对 _active 的竞态修改。
        self._lock = asyncio.Lock()
        self._metadata_cache = metadata_cache if metadata_cache is not None else ProviderMetadataCache()

    # ── 公共 API ──

    @property
    def active(self) -> str:
        """当前活跃的 provider 名称。"""
        return self._active

    @property
    def names(self) -> list[str]:
        """按注册顺序返回池中所有 provider 的名称列表。"""
        return list(self._providers.keys())

    @property
    def current(self) -> BaseProvider:
        """当前活跃的 provider 实例（只读观测用；等价于内部 ``_current``）。

        供 CLI/观测层解包嵌套 provider（如池内某条目是 ``RoutingProvider``）使用，
        避免外部直接触碰 ``_providers`` 私有字典。
        """
        return self._providers[self._active]

    @property
    def providers(self) -> dict[str, BaseProvider]:
        """``{名称: provider 实例}`` 的只读副本（观测/调试用，返回副本防外部篡改池结构）。

        与 ``info()``（仅元数据摘要）互补：本属性暴露实例本身，供类型检查
        （如判断池内是否含 ``RoutingProvider``）与嵌套解包。
        """
        return dict(self._providers)

    @property
    def metadata_cache(self) -> ProviderMetadataCache:
        """元数据缓存实例（观测面：``hits`` / ``misses`` / ``hit_rate``）。"""
        return self._metadata_cache

    def _set_active(self, name: str) -> None:
        """写 ``_active`` 的**唯一入口**：值真的变了才失效元数据缓存。

        漏掉这里的失效会让 ``get_metadata()`` 继续返回上一个 active 的名字与模型，
        而状态行/``/provider`` 列表正是读它；因此所有活跃指针写入都必须走本方法。
        """
        if self._active != name:
            self._active = name
            self._metadata_cache.invalidate(self)

    async def switch(self, name: str) -> None:
        """切换到指定名称的 provider。

        持锁写入，确保与 ``send()`` / ``stream()`` 的 active 快照不产生竞态。

        Raises:
            ValueError: 名称不存在。
        """
        if name not in self._providers:
            raise ConfigurationError(
                f"Unknown provider {name!r}. Available: {', '.join(sorted(self._providers.keys()))}"
            )
        async with self._lock:
            old = self._active
            self._set_active(name)
        logger.info("Provider switched: %s → %s", old, name)

    def info(self) -> dict[str, ProviderSummary]:
        """返回所有 provider 的元数据摘要，用于 ``/provider`` 列表展示。"""
        result: dict[str, ProviderSummary] = {}
        for name, p in self._providers.items():
            meta = p.get_metadata()
            result[name] = ProviderSummary(
                model=meta.model,
                streaming=meta.supports_streaming,
                tools=meta.supports_tools,
                active=name == self._active,
            )
        return result

    # ── BaseProvider 协议实现：只委托当前 active，不做自动回退 ──

    async def send(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSchema] | None = None,
    ) -> ProviderResponse:
        """发送请求：只走当前 active provider，失败原样上抛（不切换池中其他 provider）。

        连接失败后的等待重试在 ``AgentLoop``（``call_with_connect_retry``）执行——它对
        同一个 provider 重试，不会静默换 vendor；其余错误按既有链路（middleware 重试等）处置。
        """
        # 锁内快照 active 与 provider 实例，网络 I/O 不持锁。
        async with self._lock:
            provider = self._providers[self._active]
        return await provider.send(messages, tools=tools)

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSchema] | None = None,
    ) -> AsyncIterator[ProviderResponse]:
        """流式请求：只走当前 active provider，失败原样上抛（不切换池中其他 provider）。"""
        # 锁内读取 active 与获取 provider 实例，释放锁后迭代——
        # 避免长时间持锁串行化并发 consumer。
        async with self._lock:
            provider = self._providers[self._active]
        async for chunk in provider.stream(messages, tools=tools):
            yield chunk

    def get_metadata(self) -> ProviderMetadata:
        """返回当前活跃 provider 的能力描述（经元数据缓存；切 active 后由缓存失效跟随）。"""
        return self._metadata_cache.get(self, self._build_metadata)

    def _build_metadata(self) -> ProviderMetadata:
        """构造当前活跃 provider 的元数据（仅缓存未命中时调用）。"""
        meta = self.current.get_metadata()
        return ProviderMetadata(
            name=f"switchable:{self._active}",
            model=meta.model,
            supports_streaming=meta.supports_streaming,
            supports_tools=meta.supports_tools,
        )
