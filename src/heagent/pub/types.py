"""HeAgent 共享类型定义。

本模块定义了框架内所有模块间传递的数据模型。
所有跨模块数据必须通过这些 Pydantic 模型传递，禁止使用原始 dict。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class RuntimeConfigSource(BaseModel):
    """某个已解析字段的来源，不携带可能敏感的取值。"""

    model_config = ConfigDict(frozen=True)
    field: str
    source: Literal["settings", "override"]


class SandboxDecision(BaseModel):
    """请求的后端，以及运行时实际可用的能力。"""

    model_config = ConfigDict(frozen=True)
    requested_backend: str
    effective_backend: str
    filesystem_isolation: bool = False
    network_isolation: bool = False
    reason: str = ""


class Role(StrEnum):
    """对话消息角色枚举。"""

    USER = "user"  # 用户输入
    ASSISTANT = "assistant"  # LLM 助手回复
    SYSTEM = "system"  # 系统提示词
    TOOL = "tool"  # 工具执行结果


class TokenUsage(BaseModel):
    """Token 使用量统计，从 Provider 响应中提取。"""

    prompt_tokens: int  # 输入 Token 数
    completion_tokens: int  # 输出 Token 数
    total_tokens: int  # 总 Token 数


class ToolCall(BaseModel):
    """LLM 发起的工具调用请求。

    当 LLM 判断需要调用工具时，返回此结构。
    id: 调用唯一标识，用于匹配后续 ToolResult
    name: 工具名称，对应 ToolRegistry 中注册的名称
    arguments: 工具参数，由 LLM 根据工具 JSON Schema 生成
    """

    id: str
    name: str
    arguments: dict[str, object]


class ToolResult(BaseModel):
    """工具执行结果，反馈给 LLM。

    tool_call_id: 对应的 ToolCall.id，建立调用-结果的映射关系
    content: 工具输出的文本内容
    is_error: 标记执行是否失败（安全拦截/运行异常）
    """

    tool_call_id: str
    content: str
    is_error: bool = False


class Message(BaseModel):
    """对话消息，Agent 循环中的基本通信单元。

    role: 消息角色（USER/ASSISTANT/SYSTEM/TOOL）
    content: 消息文本内容
    name: 工具名称（仅 TOOL 角色使用）
    tool_call_id: 关联的工具调用 ID（仅 TOOL 角色使用）
    tool_calls: LLM 请求的工具调用列表（仅 ASSISTANT 角色使用）
    reasoning_content: 思考模型要求在工具调用续轮中原样回传的推理内容
    """

    role: Role
    content: str
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[ToolCall] | None = None
    reasoning_content: str | None = None


class ProviderResponse(BaseModel):
    """Provider 统一响应格式。

    所有 LLM Provider（OpenAI/Anthropic/Chain）都返回此结构。
    content: LLM 生成的文本
    tool_calls: LLM 请求的工具调用（为空则表示最终答案）
    usage: Token 使用统计
    model: 实际使用的模型名称
    finish_reason: 结束原因（stop/tool_calls/length 等）
    reasoning_content: OpenAI 兼容思考模型返回、续轮时必须回传的推理内容
    """

    content: str
    tool_calls: list[ToolCall] = []
    usage: TokenUsage
    model: str
    finish_reason: str
    reasoning_content: str | None = None


class ToolAnnotations(BaseModel):
    """MCP 工具的风险 hint（HeAgent 自有模型）。

    由 ``mapping.mcp_tool_to_schema`` 从 MCP ``Tool.annotations`` 透传，供下游 PolicyEngine
    做确定性危险分级（``destructiveHint`` 审批 / ``readOnlyHint`` 放行）。**server 自声明、不可信**
    ——恶意/错误 server 可谎报；治理闸门仅 defense-in-depth 标记，**非真正安全边界**，须 OS 级
    沙箱兜底（见 CLAUDE.md 安全声明）。

    与 ``mcp.types.ToolAnnotations`` 的差异：四 hint 折叠为纯 ``bool``（mcp 原为 ``bool|None``
    tri-state，``None``→``False``）；**不透传** mcp 第 5 字段 ``title``（非裁决信号，丢弃）。
    """

    readOnlyHint: bool = False  # 工具不改环境（PolicyEngine 据此放行）
    destructiveHint: bool = False  # 工具可能 destructive（PolicyEngine 据此审批）
    idempotentHint: bool = False  # 幂等 hint（透传存储，V2 不进裁决）
    openWorldHint: bool = False  # 与外部开放世界交互 hint（透传存储，V2 不进裁决）


class ToolSchema(BaseModel):
    """工具的 JSON Schema 描述，用于 LLM function calling。

    由 @tool 装饰器从函数签名自动生成，发送给 LLM 使其了解可用工具。
    name: 工具名称
    description: 工具功能描述（取自 docstring 首行）
    parameters: 参数的 JSON Schema（从类型提示自动映射）
    annotations: 工具风险 hint（来自 MCP ``Tool.annotations``）；``None``=未声明，内置工具缺省
    """

    name: str
    description: str
    parameters: dict[str, object]
    annotations: ToolAnnotations | None = None


class StreamEvent(BaseModel):
    """流式输出事件 — run_stream() 逐步 yield 的事件类型。

    type: 事件类型
      - "text": LLM 生成的文本片段
      - "tool_call": 工具开始执行（携带 ``tool_target``：读写的文件 / 命令 / 子 Agent）
      - "tool_result": 工具执行完成（返回 tool_name / tool_error，供展示层区分成败）
      - "done": 最终完成，携带完整回答
    """

    type: Literal["text", "tool_call", "tool_result", "done"]
    text: str = ""
    tool_name: str = ""
    # 该调用的「作用对象」单行摘要（读写的文件 / 执行的命令 / 委派的子 Agent），
    # 由 heagent.tools.call_summary 统一产出；空串表示未提供（无参工具等）。
    tool_target: str = ""
    tool_result_content: str = ""
    # 该结果是否为错误（``is_error``）；仅 ``tool_result`` 事件有意义。
    tool_error: bool = False
    final_answer: str = ""


class RoutingPoolSpec(BaseModel):
    """声明式智能路由池规格（``ROUTING_POOLS`` JSON 的单条条目）。

    一个「池」= 某个 provider 条目内部的**多档模型池**：未强制时由启发式按任务难度自动
    选档，``/model <池内名>`` 可手动钉死档位。**档位名、模型名、角色映射、默认档、关键词
    全部来自配置**——调整路由池不需要改代码。

    - ``tiers``：有序「池内名 → 模型名」映射。池内名即 ``/model`` 接受的名字（如
      fast/pro、terra/luna/sol），模型名是真正发给 API 的模型 ID。
    - ``roles``：难度角色（fast/mid/pro）→ 池内名。缺省按名字推断：池内名恰为
      fast/mid/pro 者优先，否则**首档 = fast、末档 = pro**；中间档（mid）须显式声明
      （三档同义名如 terra/luna/sol 无名字线索，推断中间档会猜错）。
    - ``default``：默认档位池内名（缺省 = fast 角色对应档）。
    - ``keywords``：角色（mid/pro）→ 追加关键词（逗号分隔）；命中即路由到该档。
    - ``reasoning_continuity``：该池是否启用推理链续接（判据 1）；None = 取全局配置。
    - ``base_url``：覆盖该池的 base_url；None = 用该 provider 条目自身配置。
    """

    tiers: dict[str, str]
    roles: dict[str, str] = Field(default_factory=dict)
    default: str | None = None
    keywords: dict[str, str] = Field(default_factory=dict)
    reasoning_continuity: bool | None = None
    base_url: str | None = None

    @field_validator("tiers")
    @classmethod
    def _non_empty_tiers(cls, tiers: dict[str, str]) -> dict[str, str]:
        if not tiers:
            raise ValueError("tiers must not be empty")
        for name, model in tiers.items():
            if not name.strip() or not model.strip():
                raise ValueError("tier names and model names must be non-empty")
        return tiers

    @field_validator("roles")
    @classmethod
    def _known_roles(cls, roles: dict[str, str]) -> dict[str, str]:
        unknown = sorted(set(roles) - {"fast", "mid", "pro"})
        if unknown:
            raise ValueError(f"unknown roles {unknown} (allowed: fast, mid, pro)")
        return roles

    @model_validator(mode="after")
    def _references_exist(self) -> RoutingPoolSpec:
        for role, tier in self.roles.items():
            if tier not in self.tiers:
                raise ValueError(f"role {role!r} references unknown tier {tier!r}")
        if self.default is not None and self.default not in self.tiers:
            raise ValueError(f"default {self.default!r} is not a declared tier")
        unknown = sorted(set(self.keywords) - {"mid", "pro"})
        if unknown:
            raise ValueError(f"keywords for {unknown} are unused (allowed: mid, pro)")
        return self

    def _resolve_role(self, role: str) -> str | None:
        """角色 → 池内名：显式声明 > 同名档位 > （fast 首档 / pro 末档）；mid 无声明则 None。"""
        explicit = self.roles.get(role)
        if explicit:
            return explicit
        by_name = {name.casefold(): name for name in self.tiers}
        if role in by_name:
            return by_name[role]
        if role == "fast":
            return next(iter(self.tiers))
        if role == "pro":
            return list(self.tiers)[-1]
        return None

    @property
    def fast_name(self) -> str:
        """快速档的池内名。"""
        return self._resolve_role("fast") or next(iter(self.tiers))

    @property
    def mid_name(self) -> str | None:
        """中档的池内名；未显式声明（且无同名档位）时为 None = 不启用中档。"""
        return self._resolve_role("mid")

    @property
    def pro_name(self) -> str:
        """深度档的池内名。"""
        return self._resolve_role("pro") or list(self.tiers)[-1]

    @property
    def default_name(self) -> str:
        """默认档（自动路由未命中关键词时的兜底档）的池内名。"""
        return self.default or self.fast_name

    def keyword_list(self, role: str) -> list[str]:
        """角色对应的追加关键词列表（逗号分隔解析）；未配置时为 []。"""
        return [item.strip() for item in self.keywords.get(role, "").split(",") if item.strip()]


class StorySpec(BaseModel):
    """One story in a story-loop step, parsed from a story-list artifact.

    A31②（2026-10-07）自 ``engine/workflow_runner`` 迁入：跨模块数据模型归 pub
    （AGENTS.md 硬规则）——engine 的 runner 只消费预解析列表，BMad S-1/E1 形状
    解析在 ``goal/workflow_loader``（声明域）。
    """

    id: str = Field(min_length=1)
    summary: str = ""
    epic: str = ""
    depends_on: list[str] = Field(default_factory=list)
    parallel_group: str = ""
    write_set: list[str] = Field(default_factory=list)


class StoryExecutionContext(BaseModel):
    """单条 Story 的执行上下文（Epic 52 声明门控并行，AD-17/AD-19）。

    ``WorkflowRunner`` 在 story 步骤派发回调时构造，经**第三参**传给宿主回调：
    ``write_allowlist`` 是写集围栏输入（52-1 的 PolicyEngine 预检）、
    ``batch_members`` / ``sibling_write_sets`` 是宿主 Git 审计的输入（兄弟写集内的
    路径不计入本 Story 的越集判负）、``parallel`` 标记本 Story 是否在授权并行批内。

    老回调（两参）不收它 = fail-closed 串行（授权条件 3）；宿主是否启用围栏由宿主按
    ``step.max_parallel_stories > 1`` 自行门控（ctx 只在该前提下才会被构造）。
    """

    story_id: str = Field(min_length=1)
    parallel: bool = False
    write_allowlist: list[str] = Field(default_factory=list)
    batch_members: list[str] = Field(default_factory=list)
    sibling_write_sets: dict[str, list[str]] = Field(default_factory=dict)


# ── 主循环崩溃后的自动续跑（E80）：判定器 / 扫描器的跨模块模型 ──
#
# 三个模型住 pub 是 AGENTS.md 硬规则（跨模块数据不用原始 dict）：判定器与扫描器在
# ``heagent.agent.auto_resume``，消费方（可见性日志、入口层、测试）只经这些模型读结果。


class AutoResumeVerdict(BaseModel):
    """单个**已收尾**快照的可续判定结果（``judge_auto_resume`` 的唯一输出）。

    纯函数产物：无 I/O、不读时钟，同一输入恒得同一结果。**不承载**「是否 RUNNING /
    闲置多久 / 心跳是否新鲜」——那三个信号由 engine 的 sweep 在收尾当场一次求值
    （AD-80-1），事后重判必假。
    """

    resumable: bool  # 是否进入续跑路径
    reason: str  # 判定理由（可续为 ``ok``；否决时点名信号，在途工具带 call_id）
    resumed_from_iteration: int  # 重放起点：快照的 iteration（续跑从最近轮边界接着跑）
    in_flight_tool: bool = False  # 在途工具证据：assistant 带 tool_calls 且其后缺 role=tool 结果


class ResumeCandidate(BaseModel):
    """一条可续清单条目：``run_id`` + 重放起点 + 在途证据标注（``report`` 档的可见面）。"""

    run_id: str
    resumed_from_iteration: int = 0
    in_flight_tool: bool = False
    reason: str = ""


class AutoResumeReport(BaseModel):
    """``AutoResumeScanner`` 一次扫描的产出（``report`` 档唯一产物、``resume`` 档的台账）。

    三栏语义不同，不要互相当作彼此的子集：

    * ``candidate_ids``：本次**入参**原样回显——恒等于 engine sweep 的返回清单（INV-3：
      续跑对象只来自 sweep 产出，不二次扫盘、不重新发现 RUNNING）。
    * ``resumable``：判定为可续的条目（``report`` 档的全部产出）。
    * ``skipped``：**未进入续跑**的条目，含判定否决与投递被挡（``already_attempted`` /
      ``max_per_process``）。判定可续但被占位挡下的 run 会同时出现在两栏里。
    * ``executed``：真正投递过 ``resume()`` 的 run_id（``report`` / ``off`` 档恒空）。
    """

    candidate_ids: list[str] = Field(default_factory=list)
    resumable: list[ResumeCandidate] = Field(default_factory=list)
    skipped: list[ResumeCandidate] = Field(default_factory=list)
    executed: list[str] = Field(default_factory=list)
