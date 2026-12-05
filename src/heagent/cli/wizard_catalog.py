"""``cli/wizard`` 的纯声明式数据表：常用键清单（分母 / 分子）与逐项文案。

只声明三个模型与三张表，依赖面 = 标准库 + pydantic，不导入任何运行栈；提问 / 合并 / 验证等
运行逻辑住 ``wizard.py``，那里 re-export 本模块全部名字，消费方导入路径不变。
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class WizardKind(StrEnum):
    """一项的输入形态：布尔 / 明文 / 不回显（凭证）。"""

    TEXT = "text"
    BOOL = "bool"
    SECRET = "secret"  # noqa: S105 - 这是字段形态的枚举值，不是口令  # nosec B105


class WizardItem(BaseModel):
    """向导的一项：键名 + 中文名 + 一句说明 + 推荐值（+ 可选值域）。

    ``recommend=None`` 表示「推荐值 = 字段默认值」（唯一事实源在 ``Settings``）；显式给字符串只用于
    「字段默认值不是推荐起点」的键。``choices`` 只在 ``catalog`` 没有枚举守卫时使用——它把值域钉在
    交互这一层（写错不会有第二道校验兜住）。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    label: str
    why: str
    recommend: str | None = None
    kind: WizardKind = WizardKind.TEXT
    choices: tuple[str, ...] = ()


# ── 常用配置项清单（覆盖率的分母）与向导覆盖项（分子） ──


class CommonKeyGroup(BaseModel):
    """常用项的一个「面」：id（报告与测试引用）+ 中文面名 + 该面的键（顺序即提问顺序）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    label: str
    keys: tuple[str, ...]


#: 「常用配置项」按面分组：票面 80% 覆盖率的分母，同时**决定提问顺序**——按依赖 / 心智顺序排，
#: 别让用户先被问 WS 端口再被问 API key：凭据 → 模型与预算 → 路由池 → 上下文 → 记忆与技能 →
#: MCP → 入口（HTTP / WS）→ 观测 → 沙箱（最后问：这一面最影响隔离姿态）。
#: 每项都必须是 ``Settings`` 真实字段、且能被 ``config.catalog`` 分类（测试钉住，防清单与字段漂移）。
COMMON_KEY_GROUPS: tuple[CommonKeyGroup, ...] = (
    CommonKeyGroup(
        id="provider_credentials",
        label="Provider 与凭据",
        keys=(
            "DEEPSEEK_API_KEY",
            "ANTHROPIC_API_KEY",
            "KIMI_API_KEY",
            "GLM_API_KEY",
            "OPENAI_RESPONSES_API_KEY",
            "WEB_SEARCH_API_KEY",
            "ACTIVE_PROVIDER",
            "OLLAMA_ENABLED",
        ),
    ),
    CommonKeyGroup(
        id="models",
        label="模型与输出预算",
        keys=(
            "DEFAULT_MODEL",
            "DEEPSEEK_MODEL",
            "KIMI_MODEL",
            "GLM_MODEL",
            "OPENAI_MODEL",
            "OLLAMA_MODEL",
            "MAX_OUTPUT_TOKENS",
        ),
    ),
    CommonKeyGroup(
        id="routing",
        label="路由池",
        keys=("ROUTING_POOLS", "ROUTING_REASONING_CONTINUITY"),
    ),
    CommonKeyGroup(
        id="limits",
        label="迭代预算",
        keys=("MAX_ITERATIONS", "SUBAGENT_MAX_ITERATIONS"),
    ),
    CommonKeyGroup(
        id="context",
        label="上下文与压缩",
        keys=(
            "MAX_CONTEXT_TOKENS",
            "COMPRESSION_THRESHOLD",
            "CONTEXT_STRATEGY",
            "TOKENIZER",
            "CONTEXT_FILES_ENABLED",
            "CONTEXT_FILES_MAX_BYTES",
        ),
    ),
    CommonKeyGroup(
        id="memory_skills",
        label="记忆与技能",
        keys=(
            "MEMORY_NUDGE_ENABLED",
            "MEMORY_INJECT_MAX_BYTES",
            "SKILL_MATCH_THRESHOLD",
            "SKILL_CURATOR_STALE_DAYS",
        ),
    ),
    CommonKeyGroup(
        id="mcp",
        label="MCP 外部工具",
        keys=("MCP_ENABLED", "MCP_CONFIG_PATH"),
    ),
    CommonKeyGroup(
        id="http_entry",
        label="HTTP 入口",
        keys=("HTTP_ENABLED", "HTTP_HOST", "HTTP_PORT", "HTTP_MAX_INFLIGHT_RUNS"),
    ),
    CommonKeyGroup(
        id="ws_entry",
        label="WS 入口",
        keys=("WS_ENABLED", "WS_HOST", "WS_PORT", "WS_LAN_NO_AUTH", "WS_LOCAL_AUTH_ENABLED"),
    ),
    CommonKeyGroup(
        id="observability",
        label="日志与事件",
        keys=("LOG_LEVEL", "EVENTS_ROLLOUT_ENABLED"),
    ),
    CommonKeyGroup(
        id="sandbox",
        label="沙箱与执行后端",
        keys=("SANDBOX_BACKEND", "SANDBOX_DOCKER_IMAGE", "SANDBOX_DOCKER_DIGEST"),
    ),
)

#: 常用项扁平清单（覆盖率的分母）：由 :data:`COMMON_KEY_GROUPS` 展平派生，不另写第二份。
COMMON_KEYS: tuple[str, ...] = tuple(key for group in COMMON_KEY_GROUPS for key in group.keys)

#: 向导逐项询问的键（覆盖率分子）。**顺序必须与** :data:`COMMON_KEYS` **一致**（测试钉住）：
#: 分组表是提问顺序的唯一事实源，这里只补中文名 / 一句说明 / 推荐值口径。
WIZARD_ITEMS: tuple[WizardItem, ...] = (
    # ── Provider 与凭据 ──
    WizardItem(
        key="DEEPSEEK_API_KEY",
        label="DeepSeek API Key",
        why="写入本文件即成为全机默认；单个项目可在 .env 覆盖。留空 = 不改动",
        kind=WizardKind.SECRET,
    ),
    WizardItem(
        key="ANTHROPIC_API_KEY",
        label="Anthropic API Key",
        why="claude 条目用；同 provider 的多密钥轮换走另一键 ANTHROPIC_API_KEYS（逗号分隔）。留空 = 不改动",
        kind=WizardKind.SECRET,
    ),
    WizardItem(
        key="KIMI_API_KEY",
        label="Kimi (Moonshot) API Key",
        why="kimi 条目用；与 KIMI_MODEL 一起决定该条目能否启动。留空 = 不改动",
        kind=WizardKind.SECRET,
    ),
    WizardItem(
        key="GLM_API_KEY",
        label="GLM (智谱) API Key",
        why="glm 条目用；与 GLM_MODEL 一起决定该条目能否启动。留空 = 不改动",
        kind=WizardKind.SECRET,
    ),
    WizardItem(
        key="OPENAI_RESPONSES_API_KEY",
        label="OpenAI Responses API Key",
        why="只服务 wire_api=responses 的 openai 条目（中转站 / GPT-5.x）；只配 OPENAI_API_KEY 不产生可用条目。"
        "留空 = 不改动",
        kind=WizardKind.SECRET,
    ),
    WizardItem(
        key="WEB_SEARCH_API_KEY",
        label="联网搜索 API Key",
        why="web_search 工具用（引擎看 WEB_SEARCH_ENGINE，默认 tavily）；不填则调用时显性报错。留空 = 不改动",
        kind=WizardKind.SECRET,
    ),
    WizardItem(
        key="ACTIVE_PROVIDER",
        label="默认 Provider 条目",
        why="启动时默认用哪个条目（deepseek / claude / openai / kimi / glm / ollama）；留空 = 自动选第一个有凭据的",
    ),
    WizardItem(
        key="OLLAMA_ENABLED",
        label="启用本地 Ollama",
        why="true 时才装配本地条目（默认端点 127.0.0.1:11434）；启用后 OLLAMA_MODEL 必填，否则启动即失败",
        kind=WizardKind.BOOL,
    ),
    # ── 模型与输出预算 ──
    WizardItem(
        key="DEFAULT_MODEL",
        label="claude 条目的兜底模型",
        why="claude 条目未显式指定模型时用它；--model 可在单次运行覆盖",
    ),
    WizardItem(
        key="DEEPSEEK_MODEL",
        label="DeepSeek 默认模型",
        why="deepseek 条目未显式指定模型时用它；--model 可在单次运行覆盖",
    ),
    WizardItem(
        key="KIMI_MODEL",
        label="Kimi 默认模型",
        why="kimi 条目未显式指定模型时用它；--model 可在单次运行覆盖",
    ),
    WizardItem(
        key="GLM_MODEL",
        label="GLM 默认模型",
        why="glm 条目未显式指定模型时用它；--model 可在单次运行覆盖",
    ),
    WizardItem(
        key="OPENAI_MODEL",
        label="openai（Responses API）条目默认模型",
        why="只作用于 wire_api=responses 的条目；--model 可在单次运行覆盖",
    ),
    WizardItem(
        key="OLLAMA_MODEL",
        label="Ollama 模型名",
        why="OLLAMA_ENABLED=true 时必填（如 qwen3.5-9b-local:latest）；本地窗口通常远小于 MAX_CONTEXT_TOKENS",
    ),
    WizardItem(
        key="MAX_OUTPUT_TOKENS",
        label="单次输出 token 上限",
        why="留空 = 沿用 provider 默认；本地思考模型常需要显式设定",
        recommend="",
    ),
    # ── 路由池 ──
    WizardItem(
        key="ROUTING_POOLS",
        label="路由池 JSON",
        why="声明式路由池（键 = 条目名，值含 tiers / roles）；留空 = 不自动换档，规格见 .env.example 第 4 节",
    ),
    WizardItem(
        key="ROUTING_REASONING_CONTINUITY",
        label="推理链续接（继续走 pro 档）",
        why="true = 上一轮实际命中 pro 档就继续用它；默认 false = 每轮按当前请求重选（池内单池可覆盖）",
        kind=WizardKind.BOOL,
    ),
    # ── 迭代预算 ──
    WizardItem(
        key="MAX_ITERATIONS",
        label="单次运行最大迭代",
        why="一次 run 的 LLM ↔ 工具循环上限；无人值守的长任务才需要调高",
    ),
    WizardItem(
        key="SUBAGENT_MAX_ITERATIONS",
        label="子 Agent 迭代上限",
        why="task_delegate 子会话的兜底预算（优先级：显式参数 > 角色声明 > 本项）；与主循环上限分开算",
    ),
    # ── 上下文与压缩 ──
    WizardItem(
        key="MAX_CONTEXT_TOKENS",
        label="上下文窗口 token 数",
        why="压缩阈值按它折算；必须与模型真实窗口一致，否则压缩触发前先撞 API 400",
    ),
    WizardItem(
        key="COMPRESSION_THRESHOLD",
        label="压缩触发阈值（0–1）",
        why="上下文占用达到窗口的这个比例时开始摘要压缩",
    ),
    WizardItem(
        key="CONTEXT_STRATEGY",
        label="上下文管理策略",
        why="compressor = 原地摘要压缩；reset = 清窗后 resume 续跑（两种策略互斥）",
    ),
    WizardItem(
        key="TOKENIZER",
        label="token 计量方式",
        why="auto = 有 tiktoken 就用真实计量，否则启发式 + 在线校准；estimate = 强制启发式；tiktoken = 强制真实",
    ),
    WizardItem(
        key="CONTEXT_FILES_ENABLED",
        label="加载上下文文件",
        why="自动加载 .heagent/CONTEXT.md > AGENTS.md > CLAUDE.md",
        kind=WizardKind.BOOL,
    ),
    WizardItem(
        key="CONTEXT_FILES_MAX_BYTES",
        label="上下文文件字节预算",
        why="超预算按近端优先丢弃 / 截断并显式标注",
    ),
    # ── 记忆与技能 ──
    WizardItem(
        key="MEMORY_NUDGE_ENABLED",
        label="记忆注入",
        why="把 MEMORY.md 注入每轮上下文；关闭后记忆写入工具照常可用",
        kind=WizardKind.BOOL,
    ),
    WizardItem(
        key="MEMORY_INJECT_MAX_BYTES",
        label="记忆注入字节预算",
        why="注入的字节预算（0 = 不限）；超预算只保留最新后缀并在块尾标注省略数，MEMORY.md 本体不动",
    ),
    WizardItem(
        key="SKILL_MATCH_THRESHOLD",
        label="技能自动匹配阈值（0–1）",
        why="匹配分数低于阈值的技能不会被自动注入",
    ),
    WizardItem(
        key="SKILL_CURATOR_STALE_DAYS",
        label="技能陈旧判定天数",
        why="skill_curate 报「多久没被使用」的窗口；外部装入的技能恒为 0 次使用，别据此批量归档",
    ),
    # ── MCP 外部工具 ──
    WizardItem(
        key="MCP_ENABLED",
        label="启用 MCP 外部工具",
        why="true 才按 MCP_CONFIG_PATH 装配 MCP server；stdio 子进程在 docker 沙箱档下进同一镜像容器",
        kind=WizardKind.BOOL,
    ),
    WizardItem(
        key="MCP_CONFIG_PATH",
        label="MCP 配置文件路径",
        why="相对进程 cwd 的 .mcp.json；文件不存在 = 不装配（不报错）",
    ),
    # ── HTTP 入口 ──
    WizardItem(
        key="HTTP_ENABLED",
        label="启用 HTTP 入口",
        why="false = 不装配 HTTP listener；WS 是独立开关，仍按 WS_ENABLED 起停（CLI 另有 --no-http 单次覆盖）",
        kind=WizardKind.BOOL,
    ),
    WizardItem(
        key="HTTP_HOST",
        label="HTTP 绑定地址",
        why="HTTP 入口没有对外模式（无认证、无 TLS），只供本机 / 内网直连；对外暴露请走 WS 入口（LAN 模式或 token）",
    ),
    WizardItem(
        key="HTTP_PORT",
        label="HTTP 端口",
        why="被占用时在 HTTP_PORT_AUTO_FIND_ATTEMPTS 内顺延（日志打 Port N was in use）；显式 --port 冲突仍 fail-loud",
    ),
    WizardItem(
        key="HTTP_MAX_INFLIGHT_RUNS",
        label="每项目并发 run 上限",
        why="同一项目同时可提交的 run 数（超限的提交收 run_conflict）；控制台多标签并行时才调高",
    ),
    # ── WS 入口 ──
    WizardItem(
        key="WS_ENABLED",
        label="启用 WS 入口",
        why="false = 不装配 WS listener；HTTP 与 WS 是两个独立开关（CLI 另有 --no-ws 单次覆盖）",
        kind=WizardKind.BOOL,
    ),
    WizardItem(
        key="WS_HOST",
        label="WS 绑定地址",
        why="回环 = 本地模式（无认证）；非回环默认升格为对外模式（强制 Bearer token、缺 token 拒绝启动），"
        "配 WS_LAN_NO_AUTH=true + 私有 IPv4 则为内网免认证模式",
    ),
    WizardItem(
        key="WS_PORT",
        label="WS 端口",
        why="被占用时同 HTTP 口径顺延；实际监听地址以启动日志 ws event=started 为准",
    ),
    WizardItem(
        key="WS_LAN_NO_AUTH",
        label="内网免认证 WS 接入",
        why="true = 非回环绑定也不校验 token（内网调试入口，明文）；只接受私有地址字面量，"
        "不得与 WS_LOCAL_AUTH_ENABLED 同开；同网段任何设备都能驱使代理",
        kind=WizardKind.BOOL,
    ),
    WizardItem(
        key="WS_LOCAL_AUTH_ENABLED",
        label="本地 WS 也强制认证",
        why="true = 回环主 listener 也强制 Bearer token（含旁路 /api/cli/ws），本机消费者都要带 token",
        kind=WizardKind.BOOL,
    ),
    # ── 日志与事件 ──
    WizardItem(
        key="LOG_LEVEL",
        label="控制台日志级别",
        why="写到 stderr 的日志级别；排查问题临时用 DEBUG",
    ),
    WizardItem(
        key="EVENTS_ROLLOUT_ENABLED",
        label="事件落盘（rollout）",
        why="true = 每次 run 的事件写进运行态数据根 data_root/runs/<run_id>/rollout.jsonl（含工具原始输出），排查 / 回放用",
        kind=WizardKind.BOOL,
    ),
    # ── 沙箱与执行后端（最后问：这一面最影响隔离姿态）──
    WizardItem(
        key="SANDBOX_BACKEND",
        label="沙箱后端",
        why="auto = 探到 firejail 才用、否则 passthrough（零隔离）；docker = OS 级兜底；winjob 须显式指定；"
        "以上都不是真正的安全边界",
        choices=("auto", "passthrough", "firejail", "winjob", "docker"),
    ),
    WizardItem(
        key="SANDBOX_DOCKER_IMAGE",
        label="沙箱镜像标签",
        why="docker 档用的镜像（构建见 docker/sandbox/Dockerfile）；换镜像 = 换工具链，不改隔离语义",
    ),
    WizardItem(
        key="SANDBOX_DOCKER_DIGEST",
        label="沙箱镜像 digest 钉住",
        why="非空时首个 run 前校验本地 tag 的 repo digest，不符显性拒绝（防 retag 换载荷）；留空 = 不钉",
    ),
)


__all__ = [
    "COMMON_KEY_GROUPS",
    "COMMON_KEYS",
    "WIZARD_ITEMS",
    "CommonKeyGroup",
    "WizardItem",
    "WizardKind",
]
