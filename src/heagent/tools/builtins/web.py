"""Web 工具 — web_fetch（抓取 http(s) URL 文本）+ web_search（按主题检索）。

均只读。``readOnlyHint=True`` 为信息性标注（PolicyEngine 对内置工具不经注解裁决，
按非 ``approval_tools`` 自动放行；注解不改变放行结果）。

安全立场（与 CLAUDE.md 一致）：两工具的防护（web_fetch 的 SSRF 围栏、web_search 的
确定性预算闸与 guard_content 注入围栏）仅为 defense-in-depth，
**非真正安全边界**——须 OS 级沙箱兜底。已知缺口（web_fetch）：
- DNS rebinding：校验时解析的 IP 与 httpx 实际连接时二次解析的 IP 可能不同，
  根治需 IP-pinning 自定义 transport，未实现（依赖 OS 沙箱兜底）。
- 端口不受限（理论上可探测内网端口）；未做端口白名单，避免误伤 :8080/:8443 等合法站点。
web_search 走固定引擎端点（无用户 URL，无 SSRF 校验面）；返回内容与 web_fetch 同等不可信，
截断预算与 guard_content 同为启发式层。
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import logging
import socket
from urllib.parse import urljoin, urlparse

import httpx

from heagent.config import get_settings
from heagent.tools.builtins.web_search_engine import create_engine
from heagent.tools.decorator import tool
from heagent.tools.mcp.mapping import guard_content

logger = logging.getLogger(__name__)

# 响应体硬上限：2 MB（流式读取，超出即截断并警告）
_MAX_CONTENT_BYTES = 2 * 1024 * 1024
# 请求超时（秒）：总读超时 + 单独 connect 超时
_DEFAULT_TIMEOUT = 20.0
_CONNECT_TIMEOUT = 5.0
# 重定向上限（逐跳重新校验主机/协议）
_MAX_REDIRECTS = 5
# 允许的 Content-Type 前缀（只抓文本类内容）
_ALLOWED_CONTENT_TYPES = (
    "text/",
    "application/json",
    "application/xml",
    "application/javascript",
)
_HEADERS = {
    "User-Agent": "HeAgent/1.0 (web_fetch tool)",
    "Accept": "text/html, text/plain, application/json, application/xml, */*;q=0.5",
}


def _is_allowed_content_type(content_type: str) -> bool:
    """检查 Content-Type 是否在允许范围内。"""
    ct = content_type.split(";")[0].strip().lower()
    return any(ct.startswith(prefix) for prefix in _ALLOWED_CONTENT_TYPES)


def _is_address_blocked(ip: str) -> bool:
    """是否为禁止访问的非公网 IP（正向白名单：仅放行 globally-routable 地址）。

    覆盖私网/loopback/link-local/多播/保留/未指定/文档用（TEST-NET）等一切非公网段。
    resolver 返回非 IP token 时 fail-closed（按禁止处理）。
    """
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return addr.is_multicast or not addr.is_global


async def _resolve_addresses(host: str) -> list[str]:
    """异步解析主机名到 IP 地址列表（测试可 monkeypatch 以避免真实 DNS）。"""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None)
    except (socket.gaierror, socket.herror) as exc:
        raise RuntimeError(f"DNS 解析失败: {host} ({exc})") from None
    addrs = sorted({str(info[4][0]) for info in infos})
    if not addrs:
        raise RuntimeError(f"DNS 无解析结果: {host}")
    return addrs


async def _validate_url(raw: str, *, pin_scheme: str | None) -> str:
    """校验并归一化 URL：scheme 白名单 / 禁 userinfo / 禁非公网地址 / 禁 HTTPS 降级。

    scheme 大小写不敏感（``HTTPS://`` 与 ``https://`` 等价）。defense-in-depth——
    经 DNS 解析后再判定 IP，覆盖十进制/十六进制等编码形式（最终依赖 OS resolver；非完美边界，
    见模块文档的 DNS rebinding 缺口）。
    """
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise RuntimeError(f"URL 必须以 http:// 或 https:// 开头，收到: {raw[:100]}")
    if pin_scheme == "https" and scheme != "https":
        raise RuntimeError(f"不允许从 HTTPS 降级到 {scheme}")
    if parsed.username or parsed.password:
        raise RuntimeError("URL 不允许携带 userinfo (user:pass@)")
    host = parsed.hostname
    if not host:
        raise RuntimeError(f"URL 缺少 host: {raw[:100]}")
    for ip in await _resolve_addresses(host):
        if _is_address_blocked(ip):
            raise RuntimeError(f"拒绝访问非公网地址: {host} ({ip})")
    return parsed.geturl()


async def _read_capped(response: httpx.Response) -> tuple[bytes, bool]:
    """流式读取响应体，累计字节数超 ``_MAX_CONTENT_BYTES`` 即中止。

    返回 (已读字节, 是否超限)。流式读取避免对抗性大响应在截断前撑爆内存。
    """
    chunks: list[bytes] = []
    total = 0
    exceeded = False
    async for chunk in response.aiter_bytes():
        remaining = _MAX_CONTENT_BYTES - total
        if len(chunk) > remaining:
            chunks.append(chunk[:remaining])
            exceeded = True
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks), exceeded


@tool(read_only=True)
async def web_fetch(url: str, max_length: int = 50000, offset: int | None = None) -> str:
    """Fetch text content (HTML/JSON/XML/plain) from an http(s) URL. Read-only; binary types rejected.

    非公网/私网/loopback/元数据地址、userinfo URL、HTTPS→HTTP 降级一律拒绝（SSRF 防护，
    defense-in-depth）。响应体硬上限 2 MB（流式截断）。

    Args:
        url: The URL to fetch (must be http:// or https://).
        max_length: 返回字符上限（默认 50000，钳位到 [100, 100000]）。
        offset: 可选的零起始字符偏移；显式指定时返回范围和响应内容 SHA-256，供分片核对。
    """
    if offset is not None and offset < 0:
        raise ValueError("offset 必须大于或等于 0")
    url = url.strip()
    pin_scheme = urlparse(url).scheme.lower() or None
    cap = min(max(max_length, 100), 100000)

    # 初始 URL 先校验（fail-fast，避免坏 URL 仍创建连接池）
    current = await _validate_url(url, pin_scheme=pin_scheme)
    timeout = httpx.Timeout(_DEFAULT_TIMEOUT, connect=_CONNECT_TIMEOUT)
    # trust_env=False：忽略进程 HTTP(S)_PROXY，避免流量绕过 IP 出站校验经代理外出
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        for _ in range(_MAX_REDIRECTS):
            try:
                async with client.stream("GET", current, headers=_HEADERS) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location or not location.strip():
                            raise RuntimeError(f"重定向响应缺少有效 Location: {current}")
                        current = await _validate_url(urljoin(current, location), pin_scheme=pin_scheme)
                        continue
                    response.raise_for_status()
                    content_type = response.headers.get("content-type", "")
                    # 缺 Content-Type 视为文本放行；仅当存在且非文本类时拒绝
                    if content_type and not _is_allowed_content_type(content_type):
                        raise RuntimeError(
                            f"不支持的内容类型 '{content_type}'。仅支持文本类内容（HTML/JSON/XML/纯文本）。"
                        )
                    content_bytes, exceeded = await _read_capped(response)
                    if exceeded:
                        logger.warning("web_fetch 内容过大，截断到 %d 字节", _MAX_CONTENT_BYTES)
                    encoding = response.encoding or "utf-8"
                break
            except httpx.TimeoutException:
                raise RuntimeError(f"请求超时: {current}") from None
            except httpx.HTTPStatusError as exc:
                raise RuntimeError(f"HTTP {exc.response.status_code}: {current}") from None
            except httpx.RequestError as exc:
                raise RuntimeError(f"请求失败: {exc}") from None
        else:
            raise RuntimeError(f"重定向次数超限 ({_MAX_REDIRECTS}): {url}")

    try:
        text = content_bytes.decode(encoding, errors="replace")
    except LookupError:
        text = content_bytes.decode("utf-8", errors="replace")

    total_chars = len(text)
    if offset is not None:
        digest = hashlib.sha256(content_bytes).hexdigest()
        end = min(offset + cap, total_chars)
        start = min(offset, total_chars)
        text = text[start:end]
        text += f"\n\n[分片: 字符范围 [{start}, {end})，已读取 {total_chars} 字符，SHA-256 {digest}]"
    elif total_chars > cap:
        text = text[:cap]
        text += f"\n\n[已截断: 原文 {total_chars} 字符，显示前 {cap} 字符]"
    if exceeded:
        text += f"\n\n[响应体已超过 {_MAX_CONTENT_BYTES} 字节上限；内容不完整，原文总长度未知]"

    # 注入启发式围栏：与 MCP bridge_result 对齐——命中内置注入签名则加
    # warning 标记后透传（不阻断）。非真正安全边界，须 OS 级沙箱兜底（见 CLAUDE.md）。
    return guard_content(text)


# ── web_search：按主题检索（引擎面见 web_search_engine.py）──────────────────

# 注入上下文前的确定性预算（条数切片 + 字段钳位 + 汇总闸，零概率模型参与；三层互为 defense-in-depth）
_SEARCH_SNIPPET_MAX_CHARS = 600
_SEARCH_TITLE_MAX_CHARS = 200
_SEARCH_URL_MAX_CHARS = 500
_SEARCH_TOTAL_MAX_CHARS = 20000


@tool(read_only=True)
async def web_search(query: str, max_results: int = 5) -> str:
    """Search the web via the configured engine (default duckduckgo). Returns numbered results (title, URL, snippet). Read-only.

    缺引擎密钥/引擎不可达/限流显性报错，不静默返回空结果。返回文本过注入启发式围栏（同 web_fetch）。

    Args:
        query: The search query.
        max_results: 返回条数上限（默认 5，钳位 ``[1, 10]``）。

    双层钳位分工（契约）：
    - 引擎层 ``_MAX_RESULTS_CAP = 20`` = **多引擎共用的请求契约上限**，防止单次 HTTP 请求超发；
    - 工具面 ``[1, 10]`` = **注入上下文前的可见预算**（模型一次能读多少条），与引擎上限无关。
    两层刻意不同值：换引擎不该放宽模型可见量，调可见量也不该改引擎契约。
    """
    q = query.strip()
    if not q:
        # 入口校验先于引擎构造（可插拔引擎不保证各自校验；错名+空白组合时优先报入口错）
        raise RuntimeError("web_search 查询不能为空")
    settings = get_settings()
    engine = create_engine(settings.web_search_engine, api_key=settings.web_search_api_key)
    n = min(max(max_results, 1), 10)
    # 工具面自有预算闸：即使引擎违反 max_results 契约超发，也在注入上下文前确定性切片
    raw_results = list(await engine.search(q, max_results=n))[:n]
    # 空字段条目（title / url / snippet 全空白）不是检索结果，只是引擎的占位行——不进上下文。
    results = [r for r in raw_results if r.title.strip() or r.url.strip() or r.snippet.strip()]

    lines: list[str] = []
    for i, r in enumerate(results, 1):
        snippet = (
            r.snippet if len(r.snippet) <= _SEARCH_SNIPPET_MAX_CHARS else r.snippet[:_SEARCH_SNIPPET_MAX_CHARS] + "…"
        )
        title = r.title[:_SEARCH_TITLE_MAX_CHARS]
        url = r.url[:_SEARCH_URL_MAX_CHARS]
        lines.append(f"[{i}] {title}\n    {url}\n    {snippet}")
    text = "\n\n".join(lines)
    if len(text) > _SEARCH_TOTAL_MAX_CHARS:
        # 汇总闸：字段钳位后理论不可达，作为 61.2 冻结意图的 defense-in-depth 保留
        text = (
            text[:_SEARCH_TOTAL_MAX_CHARS]
            + f"\n\n[已截断：原 {len(text)} 字符，超出 {_SEARCH_TOTAL_MAX_CHARS} 汇总预算]"
        )
    if not text.strip():
        if raw_results:
            # 引擎确实返回了记录但字段全空：如实说明，不伪装成「没搜到」。
            return "（无检索结果：检索引擎返回的记录标题 / 链接 / 摘要全为空）"
        return "（无检索结果）"
    return guard_content(text)
