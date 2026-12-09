"""工具执行策略裁决（policy）。

本模块属于 ``engine/`` 运行时治理层（见 ``docs/frame/engine.md`` 4.12）。工具执行链固定为
``PolicyEngine.evaluate() → ToolExecutor → SafetyGuard.check() → handler``（项目硬约束）。
``PolicyEngine`` 在**任何实际执行之前**对一次 :class:`~heagent.pub.types.ToolCall` 做裁决，
产出 :class:`PolicyVerdict`，交由 :class:`~heagent.engine.executor.ToolExecutor` 分发。

裁决维度（按 :meth:`PolicyEngine.evaluate_tool_call` 内的先后顺序，前者优先短路）：

1. **白名单**（``allowed_tools``）—— 设了白名单且工具不在其中 → ``BLOCKED``；
2. **黑名单**（``blocked_tools``）—— 命中 → ``BLOCKED``；
3. **MCP 门控**（``block_mcp_tools``）—— 命中 MCP 工具 → ``BLOCKED``；
4. **工作区路径围栏**（:meth:`_validate_paths`）—— file/git 工具路径越界 → ``BLOCKED``；
4'. **写集围栏**（:meth:`_validate_write_allowlist`，AD-17）—— 本 run 声明了
   ``write_allowlist`` 时，file_write / file_edit 目标路径越集 → ``BLOCKED``；
5. **审批**（``approval_tools``）—— 需审批且当前 run 未授权 → ``APPROVAL_REQUIRED``；
   **例外（D53-2，FR-2）**：调用真在**容器档且后端可用**时放松审批
   （``PolicyVerdict.approval_relaxed=True`` + WARNING 留痕；弱后端与宿主执行面不放松，
   见 :meth:`PolicyEngine._container_relaxes_approval`）；
   对 MCP 工具，如果传入了 ``schema``（含 ``annotations``），则：
   - ``destructiveHint`` → 需要审批（FR-A3）；
   - ``readOnlyHint`` → 不需审批（FR-A4，除非被显式策略覆盖：``approval_tools`` / ``approval_mcp_tools`` 优先）；
   - annotations 存在但两 hint 均为 ``False`` → fail-safe 需要审批（FR-A5）；
   - 缺 ``annotations``（``None``）→ fail-safe 需要审批（FR-A5）；
   - ``schema=None``（内置工具）→ 跳过注解裁决，走既有路径（FR-A2 AD-2，零回归）；
6. **沙箱**（``sandbox_tools``）—— 需沙箱 → ``SANDBOX_REQUIRED``（无论是否已授权，mode 均
   为 ``SANDBOX_REQUIRED``，仅 reason 因授权状态不同）；
7. 其余 → ``DIRECT``。

与 :class:`~heagent.tools.safety.SafetyGuard` 的关系：二者职责分离、**串行**——policy 先做
准入 / 围栏 / 审批 / 沙箱裁决，executor 内部再过 guard（shell 命令模式黑名单）。
policy **不是安全边界**（围栏可被绕过），须 OS 级沙箱兜底（见 CLAUDE.md 安全声明）。
"""

from __future__ import annotations

import difflib
import logging
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel

from heagent.tools.path_safety import (
    WorkspacePathError,
    check_read_denied,
    check_write_denied,
    resolve_under_root,
)
from heagent.tools.sandbox.contracts import SandboxTier

if TYPE_CHECKING:
    from collections.abc import Callable

    from heagent.engine.context import RunContext
    from heagent.pub.types import ToolCall, ToolSchema
    from heagent.tools.sandbox.contracts import CommandRunner

logger = logging.getLogger(__name__)


class ToolExecutionMode(StrEnum):
    """policy 对单次工具调用决定的执行模式。

    ``StrEnum`` 便于序列化到事件 details（见 executor 的 emit）。
    """

    DIRECT = "direct"  # 直接执行
    APPROVAL_REQUIRED = "approval_required"  # 需审批授权（V1 executor 中等同阻断）
    SANDBOX_REQUIRED = "sandbox_required"  # 需在沙箱内执行
    BLOCKED = "blocked"  # 硬阻断


class PolicyVerdict(BaseModel):
    """一次工具调用经 policy 裁决的结果。

    ``mode`` 决定 executor 的分发路径；``reason`` 为人类可读说明；``sandbox_profile``
    在沙箱模式下指出使用哪个沙箱配置（executor 透传给后端）。
    """

    mode: ToolExecutionMode = ToolExecutionMode.DIRECT
    reason: str = ""
    sandbox_profile: str | None = None
    source: str = "policy"
    # 审批是否**因容器档生效而被放松**：仅当调用真在容器内执行、且后端
    # 可用时为 True。默认 False ⇒ 既有行为逐字节不变。
    approval_relaxed: bool = False

    @property
    def allowed(self) -> bool:
        """是否未被硬阻断（mode 非 BLOCKED）。"""
        return self.mode is not ToolExecutionMode.BLOCKED

    @property
    def requires_approval(self) -> bool:
        """是否需要审批授权。"""
        return self.mode is ToolExecutionMode.APPROVAL_REQUIRED

    @property
    def requires_sandbox(self) -> bool:
        """是否需要在沙箱内执行。"""
        return self.mode is ToolExecutionMode.SANDBOX_REQUIRED


class PolicyEngine:
    """工具准入与工作区作用域的中央策略层。

    对象本身无状态（仅持有构造时注入的策略配置）：所有运行态授权信息都从传入的
    :class:`RunContext.metadata` 读取，因此同一 engine 可被多个 run / 子 Agent 安全复用。
    """

    # 受路径围栏约束的工具 → 其参数中表示路径的字段名。
    # git_status/git_diff/git_log/git_blame 亦在此登记，使 git 路径越界在 policy 层
    # 也被预检拦截，与 file 工具保持一致的「policy + handler」两层纵深防御。
    _PATH_FIELDS: dict[str, tuple[str, ...]] = {
        "file_read": ("path",),
        "file_write": ("path",),
        "file_edit": ("path",),
        "file_search": ("directory",),
        "content_search": ("directory",),
        "git_status": ("path",),
        "git_diff": ("path",),
        "git_log": ("path",),
        "git_blame": ("file_path",),
    }

    # 凭证 / 内部状态 deny 预检的工具分类（git 工具不接 deny，只走围栏）。
    # 写集必须与 _WRITE_ALLOW_TOOLS 对齐：漏掉 file_edit 时它只剩 handler 一层，
    # 而 handler 侧锚的是运行时绑定根 ⇒ 从子目录启动 / HTTP 多项目下可改到
    # <root>/.heagent/{runs,cron,memory}（2026-12-09 审查 M1）。
    _DENY_READ_TOOLS: frozenset[str] = frozenset({"file_read", "file_search", "content_search"})
    _DENY_WRITE_TOOLS: frozenset[str] = frozenset({"file_write", "file_edit"})

    # 写集围栏（声明门控并行）约束的工具：目标路径必须落在本 run 的
    # write_allowlist（context.metadata）内。只接写入类工具——读不构成写集冲突。
    _WRITE_ALLOW_TOOLS: frozenset[str] = frozenset({"file_write", "file_edit"})

    def __init__(
        self,
        *,
        workspace_root: str | None = None,
        blocked_tools: list[str] | None = None,
        allowed_tools: list[str] | None = None,
        approval_tools: list[str] | None = None,
        sandbox_tools: list[str] | None = None,
        sandbox_profiles: dict[str, str] | None = None,
        block_mcp_tools: bool = False,
        approval_mcp_tools: bool = False,
        sandbox_mcp_tools: bool = False,
        sandbox_mode: str = "workspace-write",
        sandbox_runner_provider: Callable[[], CommandRunner | None] | None = None,
    ) -> None:
        # 工作区根（绝对路径）；为 None 时 _validate_paths 不做围栏。
        self.workspace_root = workspace_root
        # 黑名单：命中的工具直接 BLOCKED。
        self.blocked_tools = set(blocked_tools or [])
        # 白名单：None 表示不启用（全部放行至后续检查）；非 None 时仅放行其中工具。
        self.allowed_tools = None if allowed_tools is None else set(allowed_tools)
        # 需审批的工具集。
        self.approval_tools = set(approval_tools or [])
        # 需沙箱的工具集。
        self.sandbox_tools = set(sandbox_tools or [])
        # 工具 → 沙箱配置名映射；命中 sandbox_tools 但未列于此则用 "default"。
        self.sandbox_profiles = dict(sandbox_profiles or {})
        # MCP 工具的三类门控开关（按需阻断 / 审批 / 沙箱）。
        self.block_mcp_tools = block_mcp_tools
        self.approval_mcp_tools = approval_mcp_tools
        self.sandbox_mcp_tools = sandbox_mcp_tools
        # 权限档位：read-only / workspace-write / danger-full-access。
        # 空串或未知值按最保守的现状语义处理（workspace-write），不静默放宽。
        self.sandbox_mode = (sandbox_mode or "").strip().lower() or "workspace-write"
        # 沙箱后端读取器：惰性返回当前 runner（无后端 ⇒ None）。装配方
        # （EngineContainer）在 runner 注入后接线；未接线 ⇒ 审批降级一律不生效（fail-safe）。
        self.sandbox_runner_provider = sandbox_runner_provider

    def evaluate_tool_call(
        self,
        call: ToolCall,
        *,
        context: RunContext | None = None,
        schema: ToolSchema | None = None,
    ) -> PolicyVerdict:
        """在任何运行时执行之前裁决一次工具调用。

        按模块 docstring 列出的 7 步顺序短路返回：先准入（白 / 黑 / MCP 门控），
        再工作区路径围栏，最后判审批与沙箱。``context`` 提供运行态授权信息；
        ``schema`` （含 ``annotations``）供注解感知裁决（MCP V2 写操作治理）。
        """
        # 0) 权限档位：read-only 档只放行只读工具，其余一律硬阻断。
        # 放在最前是有意的——档位是「这次 run 允许做什么」的上限，不应被后续任何放行
        # 路径（白名单命中 / 审批已授予 / 沙箱已授权）绕过。
        if self.sandbox_mode == "read-only" and not self._is_read_only(call, schema=schema):
            reason = f"Tool '{call.name}' is blocked: sandbox mode 'read-only' allows only read-only tools."
            logger.warning("PolicyEngine blocked '%s': %s", call.name, reason)
            return PolicyVerdict(mode=ToolExecutionMode.BLOCKED, reason=reason, source="sandbox_mode")

        # 1) 白名单：设了白名单且工具不在其中 → 阻断。回执附近似名建议（difflib，stdlib）：
        #    模型偶发幻觉/简写工具名时能凭回执自纠到正名；无近似名时不建议，避免误导。
        if self.allowed_tools is not None and call.name not in self.allowed_tools:
            reason = f"Tool '{call.name}' is not in the policy allowlist."
            if closest := difflib.get_close_matches(call.name, sorted(self.allowed_tools), n=1):
                reason += f" Closest allowlisted name: '{closest[0]}'."
            logger.warning("PolicyEngine blocked '%s': %s", call.name, reason)
            return PolicyVerdict(mode=ToolExecutionMode.BLOCKED, reason=reason, source="allowed_tools")

        # 2) 黑名单：命中 → 阻断。
        if call.name in self.blocked_tools:
            reason = f"Tool '{call.name}' is blocked by policy."
            logger.warning("PolicyEngine blocked '%s': %s", call.name, reason)
            return PolicyVerdict(mode=ToolExecutionMode.BLOCKED, reason=reason, source="blocked_tools")

        # 3) MCP 门控：开启 block_mcp_tools 且调用的是 MCP 工具 → 阻断。
        if self.block_mcp_tools and self._is_mcp_tool(call):
            reason = f"MCP tool '{call.name}' is blocked by policy."
            logger.warning("PolicyEngine blocked '%s': %s", call.name, reason)
            return PolicyVerdict(mode=ToolExecutionMode.BLOCKED, reason=reason, source="block_mcp_tools")

        # 4) 工作区路径围栏：file/git 工具的路径参数越界 → 阻断。
        # danger-full-access 档显式跳过围栏 + 凭证 deny 预检——该档语义即
        # 「不受工作区约束」，仅限受控环境；黑名单 / 白名单 / 审批仍然生效。
        if self.sandbox_mode != "danger-full-access":
            path_error = self._validate_paths(call, context=context)
            if path_error:
                logger.warning("PolicyEngine blocked '%s': %s", call.name, path_error)
                return PolicyVerdict(mode=ToolExecutionMode.BLOCKED, reason=path_error, source="workspace_paths")

            # 4') 写集围栏：声明门控并行的预防层——界内写路径必须落在
            # 本 run 的 write_allowlist 内。与围栏 / deny 同族（同一 block 内，同被
            # danger-full-access 跳过），独立 source 便于审计区分「越工作区」与「越声明写集」。
            allow_error = self._validate_write_allowlist(call, context=context)
            if allow_error:
                logger.warning("PolicyEngine blocked '%s': %s", call.name, allow_error)
                return PolicyVerdict(mode=ToolExecutionMode.BLOCKED, reason=allow_error, source="write_allowlist")

        # 计算沙箱配置（该工具需沙箱则非 None）。
        sandbox_profile = self._sandbox_profile(call)

        # 5) 审批：显式策略优先，注解感知 MCP 工具缺省行为。
        approval_reason = self._approval_trigger(call, schema=schema)
        relaxed_reason: str | None = None
        if approval_reason is not None and not self._approval_granted(call, context=context):
            if self._container_relaxes_approval(call):
                # 容器档**实际生效**时审批放松，但显性留痕、不静默。
                relaxed_reason = f"approval relaxed by container sandbox: {approval_reason}"
                logger.warning("PolicyEngine relaxed approval for '%s': %s", call.name, approval_reason)
            else:
                logger.info("PolicyEngine requires approval for '%s': %s", call.name, approval_reason)
                return PolicyVerdict(
                    mode=ToolExecutionMode.APPROVAL_REQUIRED,
                    source="approval_tools" if call.name in self.approval_tools else "mcp_approval",
                    reason=approval_reason,
                    sandbox_profile=sandbox_profile,
                )
        approval_relaxed = relaxed_reason is not None

        # 6) 沙箱：需沙箱但当前 run 未授权 → 要求沙箱授权（reason 提示需 grant）。
        # 审批放松**不**绕过沙箱授权（D-53-4-4：两个旋钮互不代偿）。
        if sandbox_profile is not None and not self.context_grants_sandbox(
            call, context=context, sandbox_profile=sandbox_profile
        ):
            return PolicyVerdict(
                mode=ToolExecutionMode.SANDBOX_REQUIRED,
                source="sandbox_tools" if call.name in self.sandbox_tools else "sandbox_mcp_tools",
                reason=f"Tool '{call.name}' requires sandbox '{sandbox_profile}' by policy.",
                sandbox_profile=sandbox_profile,
                approval_relaxed=approval_relaxed,
            )
        # 6') 需沙箱且已授权：mode 仍为 SANDBOX_REQUIRED（指示 executor 走沙箱路径），reason 留空。
        if sandbox_profile is not None:
            return PolicyVerdict(
                mode=ToolExecutionMode.SANDBOX_REQUIRED,
                source="sandbox_tools" if call.name in self.sandbox_tools else "sandbox_mcp_tools",
                reason=relaxed_reason or "",
                sandbox_profile=sandbox_profile,
                approval_relaxed=approval_relaxed,
            )

        # 7) 其余：直接执行。
        return PolicyVerdict(
            mode=ToolExecutionMode.DIRECT,
            reason=relaxed_reason or "",
            sandbox_profile=sandbox_profile,
            source="default",
            approval_relaxed=approval_relaxed,
        )

    def _is_read_only(self, call: ToolCall, *, schema: ToolSchema | None) -> bool:
        """该调用是否只读（read-only 档的放行判定）。

        **唯一事实源 = 注册表注解**：``@tool(read_only=True)``（内置）与 MCP server 自声明
        经 :class:`~heagent.tools.registry.ToolRegistry` 到达本判定的 ``schema`` 参数
        （生产接线见 ``agent/tool_execution`` 的 ``registry.get_schema``）。缺 schema 或
        注解未声明 ``readOnlyHint`` 即返回 ``False`` ——未知/未注册工具在只读档下
        **fail-closed**，不给「名字不认识就放行」的口子。

        （台账 A32①：原 ``_READ_ONLY_TOOLS`` 手维护名称表已删——它是与注解并存的双
        事实源，新增只读工具要改两层、漂移只能靠测试兜底。）
        """
        return schema is not None and schema.annotations is not None and schema.annotations.readOnlyHint

    def _validate_paths(self, call: ToolCall, *, context: RunContext | None) -> str:
        """对受约束的 file/git 工具做工作区路径围栏校验。

        返回非空字符串即越界原因（调用方据此 BLOCKED）；空串表示通过 / 不适用。
        围栏基线 = context.workspace_root（优先）或 self.workspace_root；二者皆空则放行。

        围栏算法委托 :func:`heagent.tools.path_safety.resolve_under_root`——与 handler 守卫
        (:func:`~heagent.tools.path_safety.resolve_workspace_path`) 共用同一实现，属有意的
        两层纵深防御（policy 预检 + handler 守卫），不再是两份可漂移的副本。root 来源策略
        （context/self，皆空放行）是本层与 handler 的唯一有意差异。
        """
        fields = self._PATH_FIELDS.get(call.name)
        if not fields:
            return ""

        root = self._workspace_root(context)
        if root is None:
            return ""

        for field in fields:
            value = call.arguments.get(field)
            if not isinstance(value, str):
                continue
            try:
                resolve_under_root(value, root)
            except WorkspacePathError:
                return f"Tool '{call.name}' attempted to access a path outside workspace: {value}"

        # 凭证 / 内部状态 deny 预检（与围栏独立的两层纵深防御；git 工具不接 deny）。
        # 读写都带上围栏根：内部状态目录里的 runs / cron / memory 在项目声明区，随根走。
        if call.name in self._DENY_WRITE_TOOLS:
            value = call.arguments.get("path")
            if isinstance(value, str):
                denied = check_write_denied(value, root)
                if denied is not None:
                    return f"Tool '{call.name}': {denied}"
        elif call.name in self._DENY_READ_TOOLS:
            value = call.arguments.get(fields[0])
            if isinstance(value, str):
                denied = check_read_denied(value, root)
                if denied is not None:
                    return f"Tool '{call.name}': {denied}"
        return ""

    def _validate_write_allowlist(self, call: ToolCall, *, context: RunContext | None) -> str:
        """对写工具做 per-run 写集围栏校验（AD-17，声明门控并行的预防层）。

        ``context.metadata["write_allowlist"]`` 为非空列表时，:data:`_WRITE_ALLOW_TOOLS`
        中工具的目标路径经 :func:`resolve_under_root` 解析后必须命中白名单——条目同样
        resolve，目录条目放行子树（``is_relative_to``，条目自身相等亦命中）。
        allowlist 缺失 / 为空 / 非列表 / 工具不在写工具集 → 放行（零回归）；
        root 缺失时放行（与围栏同口径：无根无法解析相对声明）。

        越出工作区的路径返回空串——那由 ``_validate_paths`` 围栏负责（reason 更准确），
        本层只管「界内但越集」。条目解析越界（如 ``../``）按**死条目**处理（永不匹配）：
        只收紧、不放宽可写范围。

        定位：纵深防御，**非安全边界**（shell 可绕过）——越集 shell 写入由宿主 Git
        审计事后检测（AD-18）。
        """
        if call.name not in self._WRITE_ALLOW_TOOLS:
            return ""
        raw = context.metadata.get("write_allowlist") if context is not None else None
        if not isinstance(raw, list) or not raw:
            return ""
        entries = [value for value in raw if isinstance(value, str)]
        if not entries:
            return ""
        root = self._workspace_root(context)
        if root is None:
            return ""
        value = call.arguments.get("path")
        if not isinstance(value, str):
            return ""
        try:
            resolved = resolve_under_root(value, root)
        except WorkspacePathError:
            return ""
        for entry in entries:
            try:
                allowed = resolve_under_root(entry, root)
            except WorkspacePathError:
                continue  # 死条目：永不匹配（fail-closed 方向——不会扩大可写范围）
            if resolved.is_relative_to(allowed):
                return ""
        return f"Tool '{call.name}' attempted to write outside the declared write set: {value}"

    def _workspace_root(self, context: RunContext | None) -> Path | None:
        """解析工作区根：context 优先，其次 self；解析为绝对路径。无根则返回 None。"""
        root = context.workspace_root if context is not None else self.workspace_root
        if not root:
            return None
        return Path(root).resolve()

    def _container_relaxes_approval(self, call: ToolCall) -> bool:
        """容器档**实际生效**时是否可放松审批（D53-2，FR-2 的接入点）。

        四个条件全部成立才放松（任一不成立即维持原审批要求）：

        1. 调用**真的进沙箱**——工具在 ``sandbox_tools`` 内，且不是 MCP 工具。宿主执行面
           （``file_write`` / ``file_edit`` / ``git_*``）与尚未进容器的 MCP stdio（D53-1
           前置）一律不放松：放松它们等于**假隔离**换来免审批。
        2. 后端档位 ``tier.can_relax_approval`` 为真（NFR-2 冻结边界：passthrough / job /
           firejail 恒为假）。
        3. 后端**当前可用** ``available`` 为真。``DockerRunner.tier`` 是类属性恒
           ``CONTAINER``，而降级路径会 fallback 到 ``PassthroughRunner``（宿主裸跑）——
           只判档位会把「宿主执行」误当「容器隔离」。
        4. provider 未抛异常。异常 / 未接线 / 缺属性一律按「不放松」处理（fail-safe，与
           :meth:`ToolExecutor._runner_tier` 的未知即最弱档同口径）。
        """
        if self.sandbox_runner_provider is None:
            return False
        if call.name not in self.sandbox_tools or self._is_mcp_tool(call):
            return False
        try:
            runner = self.sandbox_runner_provider()
        except Exception:  # noqa: BLE001 - 读取后端状态失败即不放松（fail-safe）
            logger.warning("PolicyEngine could not read sandbox runner; approval stays required", exc_info=True)
            return False
        if runner is None:
            return False
        tier = getattr(runner, "tier", SandboxTier.PASSTHROUGH)
        if not tier.can_relax_approval:
            return False
        return bool(getattr(runner, "available", False))

    def _approval_trigger(self, call: ToolCall, *, schema: ToolSchema | None = None) -> str | None:
        """审批触发的**单一分类源**：返回触发说明文案；无需审批返回 ``None``。

        优先级（前者短路）：
        1. 显式策略命中（``approval_tools`` 含该工具，或开启 ``approval_mcp_tools`` 且为 MCP 工具）；
        2. MCP 工具 + ``schema.annotations.destructiveHint`` → 需审批（FR-A3）；
        3. MCP 工具 + ``schema.annotations.readOnlyHint`` → 放行（免审批，FR-A4）；
        4. MCP 工具 + annotations 存在但两 hint 均为 False → fail-safe 需审批（FR-A5）；
        5. MCP 工具 + ``schema.annotations is None`` → fail-safe 需审批（FR-A5）；
        6. ``schema`` 为 ``None``（V1 内置工具 / 未知工具）→ 跳过注解裁决，走既有路径（零回归）。
        """
        # 1) 显式策略始终优先。
        if call.name in self.approval_tools:
            return f"Tool '{call.name}' requires approval by policy (in approval_tools)."
        if self.approval_mcp_tools and self._is_mcp_tool(call):
            return f"MCP tool '{call.name}' requires approval by policy (approval_mcp_tools=True)."

        # 2) MCP 工具 + schema → 注解感知裁决。
        if self._is_mcp_tool(call) and schema is not None:
            ann = schema.annotations
            # 2a) destructiveHint → 需审批。
            if ann is not None and ann.destructiveHint:
                return f"MCP tool '{call.name}' requires approval (destructiveHint)."
            # 2b) readOnlyHint → 免审批。
            if ann is not None and ann.readOnlyHint:
                return None
            # 2c) annotations 存在但两个 hint 均为 False → fail-safe 需审批。
            if ann is not None:
                return f"MCP tool '{call.name}' requires approval (annotations present, neither hint set; fail-safe)."
            # 2d) 缺 annotations（None）→ fail-safe 需审批。
            return f"MCP tool '{call.name}' requires approval (no annotations; fail-safe)."

        # 3) schema 为 None（V1 内置工具）或非 MCP 工具 → 既有路径。
        return None

    def _sandbox_profile(self, call: ToolCall) -> str | None:
        """返回该工具应使用的沙箱配置名；无需沙箱则返回 None。

        MCP 工具在开启 sandbox_mcp_tools 时走 ``__mcp__`` 配置（缺省 "mcp"）。
        """
        if call.name in self.sandbox_tools:
            return self.sandbox_profiles.get(call.name, "default")
        if self.sandbox_mcp_tools and self._is_mcp_tool(call):
            return self.sandbox_profiles.get(call.name, self.sandbox_profiles.get("__mcp__", "mcp"))
        return None

    def _approval_granted(self, call: ToolCall, *, context: RunContext | None) -> bool:
        """当前 run 是否已授予该工具审批（读 metadata.approved_tools）。

        ``"*"`` 表示通配全部；MCP 工具可由 ``"__mcp__"`` 整体授权。
        """
        approved_tools = self._context_name_set(context, "approved_tools")
        if "*" in approved_tools or call.name in approved_tools:
            return True
        return self._is_mcp_tool(call) and "__mcp__" in approved_tools

    @staticmethod
    def _context_name_set(context: RunContext | None, key: str) -> set[str]:
        """从 context.metadata[key] 取字符串集合（兼容单值 str / 列表）。无 context 返回空集。"""
        if context is None:
            return set()
        raw = context.metadata.get(key, [])
        if isinstance(raw, str):
            return {raw}
        if isinstance(raw, list):
            return {value for value in raw if isinstance(value, str)}
        return set()

    @staticmethod
    def _is_mcp_tool(call: ToolCall) -> bool:
        """按命名约定判断是否 MCP 工具：MCP 工具名为 ``<server>__<tool>``（含双下划线）。"""
        return "__" in call.name

    @classmethod
    def context_grants_sandbox(
        cls,
        call: ToolCall,
        *,
        context: RunContext | None,
        sandbox_profile: str | None,
    ) -> bool:
        """当前 run 是否授予该调用的沙箱执行权（供 ToolExecutor 复核）。

        授权来源（任一命中即授权）：
        - ``metadata.sandbox_active`` 为真（整 run 沙箱已激活）；
        - ``metadata.sandboxed_tools`` 含该工具 / ``"*"`` /（MCP 工具）``"__mcp__"``；
        - ``metadata.sandbox_profiles`` 含该调用所需 profile 或 ``"*"``。
        """
        if context is None:
            return False

        metadata = context.metadata
        if bool(metadata.get("sandbox_active", False)):
            return True

        sandboxed_tools = cls._context_name_set(context, "sandboxed_tools")
        if "*" in sandboxed_tools or call.name in sandboxed_tools:
            return True
        if cls._is_mcp_tool(call) and "__mcp__" in sandboxed_tools:
            return True

        if sandbox_profile is None:
            return False

        sandbox_profiles = cls._context_name_set(context, "sandbox_profiles")
        return sandbox_profile in sandbox_profiles or "*" in sandbox_profiles
