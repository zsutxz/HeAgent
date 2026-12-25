"""系统提示词拼装 —— 把人格 / 项目上下文 / 技能 / 记忆 / 画像合并成一条 SYSTEM 提示词。

从 ``AgentLoop`` 抽出的纯函数（无循环、无 async、无 engine 依赖），供
``AgentLoop._build_system`` 薄包装调用，使 ``loop.py`` 聚焦于「LLM ↔ 工具循环」。

本模块把每个提示词块拆成独立的 ``_*_block`` 生成函数（返回 ``str | None``，None = 该块不注入），
``build_system_prompt`` 里只留一份**有序列表**——注入顺序是硬约束（影响 LLM 权重），
把它写成字面量顺序比埋在一长串连续 ``append`` 里更不容易被后来者改错。
"""

from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from heagent.config import Settings, get_settings
from heagent.context.tokens import estimate_text_tokens
from heagent.tools.runtime import RuntimeSlot

if TYPE_CHECKING:
    from collections.abc import Iterator

    from heagent.context.loader import ContextBundle, RuleReport
    from heagent.memory.facts import FactStore
    from heagent.memory.profile import ProfileStore
    from heagent.memory.soul import SoulStore
    from heagent.skills import SkillStore

logger = logging.getLogger(__name__)

_RULE_REPORT: ContextVar[RuleReport | None] = ContextVar("heagent_rule_report", default=None)


@contextmanager
def capture_rule_report() -> Iterator[RuleReport]:
    """在本次请求创建的任务及 to_thread 工作线程共享同一个无正文记录器。"""
    from heagent.context.loader import RuleReport

    report = RuleReport()
    token = _RULE_REPORT.set(report)
    try:
        yield report
    finally:
        _RULE_REPORT.reset(token)


def discard_rule_report() -> None:
    """调用方已处理取消或失败时，阻止未完成的请求结果进入会话。"""
    report = _RULE_REPORT.get()
    if report is not None:
        report.state = "discarded"


@dataclass(slots=True, repr=False)
class RuleRequest:
    """首轮构建在线程中执行，后续只更新项目上下文块。"""

    paths: set[Path] = field(default_factory=set)
    processed: set[Path] = field(default_factory=set)
    blocks: list[str | None] = field(default_factory=list)
    bundle: ContextBundle | None = None
    report: RuleReport | None = None
    root: Path | None = None
    progress_summary: str | None = None

    def render_system(self) -> str:
        """按原顺序重建提示，清窗摘要只保留最新一份。"""
        return "\n\n".join(block for block in (*self.blocks, self.progress_summary) if block)

    def refresh(self, settings: Settings) -> str | None:
        """有新增路径时刷新并返回系统提示，无需刷新时返回 None。"""
        if self.root is None or self.bundle is None or not self.paths:
            return None
        from heagent.context.loader import refresh_rules, render_context

        new_paths = self.paths - self.processed
        self.paths.clear()
        if not new_paths:
            return None
        self.processed.update(new_paths)
        refresh_rules(self.bundle, self.root, settings, new_paths)
        context = render_context(self.bundle, self.report)
        self.blocks[2] = _wrap_context(context)
        return self.render_system()


rule_request: RuntimeSlot[RuleRequest] = RuntimeSlot("heagent_rule_request")


def build_system_prompt(
    user_system: str | None,
    prompt: str,
    *,
    soul: SoulStore | None,
    context_dir: str | None,
    skills: SkillStore | None,
    facts: FactStore | None,
    profile: ProfileStore | None,
    sandbox_workspace: str | None = None,
    container_workdir: str | None = None,
    settings: Settings | None = None,
) -> str | None:
    """合并生成一条系统提示词（含人格 / 项目上下文 / 记忆 / 用户画像 / 沙箱工作目录 / 技能）。

    各块按以下**注入顺序**拼装（顺序即优先级呈现，影响 LLM 对提示的权重）：

      1. ``<identity>``    SOUL.md 人格（放在**最前**，作为基底身份）；
      2. user_system       调用方显式传入的附加系统提示词；
      3. ``<project-context>`` 项目上下文文件（受 settings.context_files_enabled 开关）；
      4. ``<memory>``      facts 长期记忆（受 ``memory_inject_max_bytes`` 预算：超预算从尾部倒装
                           保留最新后缀，块尾显式标注省略条数）；若开启 memory_nudge 再追加
                           ``<memory-nudge>`` 提醒；
      5. ``<profile>``     用户画像；
      6. ``<shell-workspace>`` per-run 沙箱会话目录（仅在其**真正生效**时注入；见
                           ``sandbox_workspace``）——让模型知道 shell 命令的工作目录在哪，
                           避免 shell 写入位置与 file 工具的相对路径假设分叉（E40-D2）；
      7. ``<skills>``      按 prompt 相似度自动匹配的技能（命中则注入内容；未命中但
                           存在技能时给一条引导提示）。

    **稳定前缀原则**：1-5 是跨 run 稳定的内容块，6-7 是 per-run（沙箱路径）/
    per-prompt（技能匹配）易变块。deepseek/openai 等自动前缀缓存按字节匹配、从第一个分叉字节
    起失效——易变块若排在稳定块之前，其后的 memory（通常最大）每次新 run 都吃全价输入；
    故稳定块必须整体排在易变块之前（块内相对次序即优先级，勿再让易变块插队）。

    无任何内容时返回 None（不插入空 SYSTEM 消息）。``prompt`` 仅用于技能相似度匹配。

    ``sandbox_workspace`` 为「本 run 的 shell 工作目录」绝对路径；未绑定（或有开关但无真实
    沙箱后端）时传 None——**不可在未生效时报路径**，否则提示词与真实 cwd 不一致，比不提示更坏。

    ``settings``：运行配置快照（由 loop 传入）；缺省回退全局 Settings（仅供直接调用的
    测试/外部脚本，运行中路径必须显式传快照）。
    """
    blocks: list[str | None] = [
        _identity_block(soul),
        user_system,
        _project_context_block(context_dir, settings),
        _memory_block(facts, settings),
        _memory_nudge_block(facts, settings),
        _profile_block(profile),
        _shell_workspace_block(sandbox_workspace, container_workdir),
        _skills_block(skills, prompt, settings),
    ]
    request = rule_request.get()
    if request is not None and not request.blocks:
        request.blocks = blocks
    parts = [block for block in blocks if block]
    return "\n\n".join(parts) if parts else None


def _identity_block(soul: SoulStore | None) -> str | None:
    """``<identity>``：SOUL.md 人格（基底身份，故列在块列表最前）。"""
    if not soul:
        return None
    soul_content = soul.load()
    if not soul_content:
        return None
    logger.debug("Injected SOUL.md personality into system prompt")
    return f"<identity>\n{soul_content}\n</identity>"


def _project_context_block(context_dir: str | None, settings: Settings | None = None) -> str | None:
    """``<project-context>``：分层发现的上下文文件（受 ``context_files_enabled`` 开关）。"""
    report = _RULE_REPORT.get()
    # 子任务继承 ContextVar，但不能覆盖主请求已生成的项目上下文。
    if report is not None and report.state is not None:
        report = None
    if not context_dir:
        if report is not None:
            report.state = "no_workspace"
        return None
    settings = settings or get_settings()
    if report is not None:
        report.state = "enabled" if settings.context_files_enabled else "disabled"
        report.limit = settings.context_files_max_bytes
        report.system_enabled = settings.context_rules_system_enabled
    if not settings.context_files_enabled:
        return None
    from heagent.context.loader import load_context_files

    request = rule_request.get()

    def capture(bundle: ContextBundle) -> None:
        if request is None or request.blocks or not context_dir:
            return
        if bundle.rule_budget.loaded or any(item.reason == "frontmatter" for item in bundle.rule_budget.skipped):
            request.root = Path(context_dir).resolve()
            request.bundle = bundle
            request.report = report

    return _wrap_context(load_context_files(context_dir, settings=settings, report=report, capture=capture))


def project_span() -> list[int] | None:
    """记录初始提示中的项目块位置（字符偏移），不保存候选或路径。"""
    request = rule_request.get()
    if request is None or not request.blocks:
        return None
    prefix = "\n\n".join(part for part in request.blocks[:2] if part)
    project = request.blocks[2]
    start = len(prefix) + (2 if prefix and project else 0)
    return [start, start + len(project or "")]


# 旧快照没有位置。按生成器的块间分隔符、Markdown 标题和后续块名识别项目块。
_SPAN_SIZE = 2
_PROJECT_START = re.compile(r"(?:\A|(?<=\n\n))<project-context>\n(?=## [^\n]+\n\n)")
_PROJECT_END = re.compile(r"\n</project-context>(?=\Z|\n\n<(?:memory|memory-nudge|profile|shell-workspace|skills)>\n)")
_RULE_HEADERS = ("<project-context>\n## project rules/", "<project-context>\n## system rules/")


def _split_project(text: str, span: object = None) -> tuple[str, str, str]:
    """优先按初始快照的位置切分，空区间表示首轮没有项目块。"""
    if isinstance(span, list) and len(span) == _SPAN_SIZE and all(type(n) is int for n in span):
        start, end = span
        if 0 <= start <= end <= len(text):
            block = text[start:end]
            if not block:
                return text[:start], "", text[end:].removeprefix("\n\n")
            if block.startswith("<project-context>\n") and block.endswith("\n</project-context>"):
                return text[:start].removesuffix("\n\n"), block, text[end:].removeprefix("\n\n")
    opening = _PROJECT_START.search(text)
    if opening is None:
        return text, "", ""
    closing = _PROJECT_END.search(text, opening.end())
    if closing is None:
        return text, "", ""
    return (
        text[: opening.start()].removesuffix("\n\n"),
        text[opening.start() : closing.end()],
        text[closing.end() :].removeprefix("\n\n"),
    )


def resume_system_prompt(
    system: str | None,
    current: str | None,
    summary: str | None,
    context_dir: str,
    settings: Settings,
    span: object = None,
) -> str | None:
    """恢复时仅替换项目块，沿用快照中的身份、用户指令和其余提示块。"""
    request = rule_request.get()
    if request is None:
        return None
    project = _project_context_block(context_dir, settings)
    # 有位置记录时，即便首轮 system 为空也不能把后来激活的规则当作初始提示。
    original = system or (current if not summary and span is None else None) or ""
    before, old, after = _split_project(original, span)
    # 无规则时保持原窗口，除非历史消息中仍有已删除或禁用的规则。
    if request.bundle is None:
        # 后续激活只改变项目块，跳过原始前缀内可能存在的示例。
        prefix = before + "\n\n" if before else ""
        active_only = bool(
            current
            and current != original
            and current.startswith(prefix)
            and current.startswith(_RULE_HEADERS, len(prefix))
        )
        if summary or not (old.startswith(_RULE_HEADERS) or active_only):
            return None
    request.blocks = [None, before, project, after]
    request.progress_summary = summary
    return request.render_system()


def _wrap_context(context: str | None) -> str | None:
    if not context:
        return None
    logger.debug("Injected project context files into system prompt")
    return f"<project-context>\n{context}\n</project-context>"


def _shell_workspace_block(sandbox_workspace: str | None, container_workdir: str | None = None) -> str | None:
    """``<shell-workspace>``：per-run shell 工作目录（仅**真正生效**时注入）。

    E40-D2：这是该目录暴露给模型的**唯一**通道（system prompt），而非 tool schema / result
    ——单一来源避免两处说法漂移。docker 后端追加容器侧路径锚（审查修复批 D）。
    """
    if not sandbox_workspace:
        return None
    logger.debug("Injected per-run shell workspace into system prompt: %s", sandbox_workspace)
    container_note = (
        f"\nShell commands run inside a one-shot Docker container: the directory above is mounted "
        f"at {container_workdir} inside the container; use that path in shell commands.\n"
        if container_workdir
        else ""
    )
    return (
        "<shell-workspace>\n"
        "Shell commands in this run start in this directory and keep their working directory "
        "across commands:\n"
        f"{sandbox_workspace}\n"
        f"{container_note}"
        "\nIt is per-run scratch space. Relative paths in file tools resolve against the workspace "
        "root instead, so pass an absolute path when a shell command and a file tool must touch "
        "the same file.\n"
        "</shell-workspace>"
    )


_SKILL_SCRIPT_HINT = (
    "Before running a skill script in the sandbox, check HEAGENT_SKILL_ROOT. "
    "Use it only if it points to the requested skill. Skills may be mounted read-only outside the workspace. "
    "Check skill_read_resource before reporting a missing resource.\n"
)


def _skills_block(skills: SkillStore | None, prompt: str, settings: Settings | None = None) -> str | None:
    """``<skills>``：按 prompt 相似度匹配并注入技能正文（含 ``record_usage`` 副作用）。

    命中技能时按 ``skill_max_auto_invoke`` 限制条数、按 ``skill_max_auto_invoke_tokens``
    限制累计预算；未命中但技能库非空时退化为一条引导提示。
    """
    if not skills:
        return None
    settings = settings or get_settings()
    candidates = skills.match_skill_details(prompt, threshold=settings.skill_match_threshold)
    matched: list[str] = []
    contents: list[str] = []
    used_tokens = 0
    for candidate in candidates:
        if len(matched) >= settings.skill_max_auto_invoke:
            break
        raw = skills.load(candidate.name)
        if not raw:
            continue
        cost = estimate_text_tokens(raw)
        budget = settings.skill_max_auto_invoke_tokens
        if budget is not None and used_tokens + cost > budget:
            logger.debug("Skipped skill %s: estimated token budget exceeded", candidate.name)
            continue
        matched.append(candidate.name)
        contents.append(raw)
        used_tokens += cost

    if matched:
        # 只记录最终注入的技能，避免预算跳过项被误记为使用。
        for skill_name in matched:
            skills.record_usage(skill_name)
        if not contents:
            return None
        block = "\n\n---\n\n".join(contents)
        logger.debug("Auto-invoked %d skill(s): %s", len(matched), matched)
        return (
            "<skills>\n"
            "The following skills are relevant to the user's request:\n\n"
            f"{block}\n\n"
            "You can use skill_list to see all skills, skill_load to read one by name, "
            "skill_read_resource to read a package-local resource by name, "
            "skill_create to add new ones, or skill_update to modify.\n"
            f"{_SKILL_SCRIPT_HINT}</skills>"
        )

    if not skills.list_skills():
        return None
    # 未命中但技能库非空：给一条引导，提示用户可手动创建/浏览技能。
    return (
        "<skills>\n"
        "No skills matched the current request. "
        "You can use skill_create to save reusable patterns, skill_list to browse existing skills, "
        "skill_load to read one by name, skill_read_resource to read a package-local resource by name, "
        "or skill_update to refine them.\n"
        f"{_SKILL_SCRIPT_HINT}</skills>"
    )


def _memory_block(facts: FactStore | None, settings: Settings | None = None) -> str | None:
    """``<memory>``：facts 长期记忆条目（受 ``memory_inject_max_bytes`` 字节预算约束）。

    MEMORY.md 是 append-only、**整份**注入、且 `fact_add` 只增不减——没有预算时它会无界增长
    （实测 336 KB / 170 条 = 每轮 89K token 的 SYSTEM 前缀）。超预算时：

    - **从尾部倒装保留最新后缀**（台账 59-3/D9：会话学习记录追加在尾部 = 最新增量知识
      优先注入；代价：头部整理过的旧约定失去位序保护，最先被省略——用户接受），
      故被省略的是**最旧的前部条目**；
    - 在块尾追加一条**省略标注**（说明省略条数、总条数与预算值），并打一条 warning——绝不静默；
    - **不改动文件本体**：超预算条目仍在盘上，`fact_add` 仍可追加，整理 MEMORY.md 即释放预算。

    预算只计被注入的条目（`- {fact}` 序列化后的字节，含换行），省略标注本身不计入。

    标注是**陈述事实**、不是对模型的指令：`<root>/.heagent/memory/` 属内部状态，文件工具读拒
    （``path_safety.check_read_denied``），`fact_add` 亦只增不减——**模型无法用文件工具整理该文件**；
    故标注只说明「需由用户整理」，以免诱导模型盲写整份文件（那会抹掉未注入的最旧条目）。
    例外（台账 59）：`memory_compact_enabled=True` 时 `fact_compact` 可合并语义重复条目
    （批量精确改写，不盲写整份），此时标注指向该机制与 dream 离线压缩。
    """
    if not facts:
        return None
    facts_list = facts.load()
    if not facts_list:
        return None
    effective_settings = settings or get_settings()
    budget = effective_settings.memory_inject_max_bytes
    kept, omitted = _fit_facts(facts_list, budget)
    items = "\n".join(f"- {fact}" for fact in kept)
    if omitted:
        logger.warning(
            "Memory injection exceeds MEMORY_INJECT_MAX_BYTES: %d of %d fact(s) omitted (budget=%d bytes)",
            omitted,
            len(facts_list),
            budget,
        )
        # 口径随开关条件化（FR7）：关闭时维持「需由用户整理」（不诱导模型去调一个会显性报错的工具）；
        # 开启时指向 fact_compact / dream 压缩机制。两态都不给「盲写整份文件」的暗示。
        remediation = (
            "可由 fact_compact 工具合并语义重复/过时条目（或等 dream 离线巩固自动压缩）以释放预算"
            if effective_settings.memory_compact_enabled
            else "该文件不对工具开放，需由用户整理以释放预算"
        )
        note = (
            f"- （另有 {omitted} 条较旧记忆未注入：MEMORY.md 共 {len(facts_list)} 条，本次注入 {len(kept)} 条；"
            f"MEMORY_INJECT_MAX_BYTES={budget}。{remediation}）"
        )
        # 保留为空时不留空的事实行（否则块内会出现连续空行）。
        items = f"{items}\n{note}" if items else note
    logger.debug("Injected %d fact(s) into system prompt (%d omitted)", len(kept), omitted)
    return f"<memory>\nThe following facts are remembered from previous conversations:\n\n{items}\n</memory>"


def _fit_facts(facts: list[str], budget: int) -> tuple[list[str], int]:
    """按字节预算**从尾部倒装**，保留最新后缀（59-3 读序翻转）。``budget <= 0`` 表示不限制。

    返回 ``(保留, 省略数)``；保留值**保持文件序**（旧→新，D9：只翻转选取方向、不改展示序），
    被省略的是最旧前缀。单条事实**要么整条注入、要么整条省略**（不截断）：一条被切掉后半句的
    约定比没有它更危险。预算装不下最旧首条时保留为空——由调用方的省略标注如实说明。
    """
    if budget <= 0:
        return list(facts), 0
    kept_reversed: list[str] = []
    used = 0
    for fact in reversed(facts):
        size = len(f"- {fact}\n".encode())
        if used + size > budget:
            break
        kept_reversed.append(fact)
        used += size
    kept_reversed.reverse()
    return kept_reversed, len(facts) - len(kept_reversed)


def _memory_nudge_block(facts: FactStore | None, settings: Settings | None = None) -> str | None:
    """``<memory-nudge>``：提醒模型主动落盘长期事实（受 ``memory_nudge_enabled`` 开关）。

    与 ``<memory>`` 是两个独立块：此块**不**依赖是否已有 facts，只依赖开关与 facts 存储是否可用。
    """
    if not facts:
        return None
    if not (settings or get_settings()).memory_nudge_enabled:
        return None
    return (
        "<memory-nudge>\n"
        "After completing a complex task or learning something important, "
        "consider using fact_add to save key insights that will change future behavior "
        "(not session narration or status bookkeeping).\n"
        "</memory-nudge>"
    )


def _profile_block(profile: ProfileStore | None) -> str | None:
    """``<profile>``：用户画像。"""
    if not profile:
        return None
    profile_text = profile.load()
    if not profile_text:
        return None
    logger.debug("Injected user profile into system prompt")
    return f"<profile>\nUser profile (adapt your responses accordingly):\n\n{profile_text}\n</profile>"
