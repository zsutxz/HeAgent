"""上下文文件扫描器 — 从项目目录加载上下文文件注入系统提示词。

分层发现语义（对齐 Codex 的 ``AGENTS.md`` 约定）：

1. **仓库边界**：自 ``cwd`` 向上逐级查找仓库标记（``.git`` / ``.hg``）；命中即把该级纳入
   并**停止上溯**（该级即仓库根）。不在仓库内时只扫 ``cwd`` 一层——既有行为逐字节不变。
2. **层序由泛到专**：仓库根在前、``cwd`` 在后（越靠近 cwd 越具体）；同一层内保持既有优先级
   ``.heagent/CONTEXT.md`` > ``AGENTS.md`` > ``CLAUDE.md``。
3. **可选用户级文件**：``~/.heagent/AGENTS.md``（``CONTEXT_FILES_USER_LEVEL``，**默认关闭**），
   排在最前（最泛）。默认关闭是刻意的：全局文件会静默影响每个项目，且会让测试依赖开发机 home。
4. **字节预算**：``CONTEXT_FILES_MAX_BYTES``（默认 32768）。超预算时**近端优先**保留（越靠近
   cwd 越具体）；被截断 / 被丢弃的文件以显式标记 + warning 回报，**绝不静默**。

每段以相对最外层目录的路径作标题（``## sub/AGENTS.md``），段落间以 ``---`` 分隔。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, PrivateAttr

from heagent.context.rules_budget import SECTION_SEPARATOR, SEPARATOR_BYTES, RuleBudget, budget_rules
from heagent.context.rules_discovery import RuleCandidate, discover_rules, match_pending_rules
from heagent.context.rules_merge import merge_rules
from heagent.context.rules_state import RuleKey, disabled_rules

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from heagent.config import Settings

logger = logging.getLogger(__name__)

# 同一目录内的扫描优先级（高 → 低），沿用既有约定，未变更。
_CONTEXT_FILES: list[str] = [
    ".heagent/CONTEXT.md",
    "AGENTS.md",
    "CLAUDE.md",
]

# 仓库边界标记：命中即视为仓库根并停止上溯。
_REPO_MARKERS: tuple[str, ...] = (".git", ".hg")

# 上溯层数上限（含起始目录）。超限即退化为单层扫描——不做无界上溯（深目录树上会捞到无关文件）。
_MAX_LEVELS = 8

# 允许的最小「截断保留」预算：低于此值整段丢弃，不产出几十字节的无意义残片。
_MIN_PARTIAL_BYTES = 1024

# 用户级上下文文件（相对 home）。
_USER_CONTEXT_REL = ".heagent/AGENTS.md"
_USER_CONTEXT_LABEL = f"~/{_USER_CONTEXT_REL}"

# 省略说明行里最多列举的文件数（其余折叠为计数，避免说明行本身失控）。
_OMISSION_LABEL_LIMIT = 10


class RuleReport(BaseModel):
    """本次项目上下文的诊断。每行仅保留来源、相对路径及状态码。"""

    state: Literal["disabled", "no_workspace", "enabled", "discarded"] | None = None
    _workspace: Path | None = PrivateAttr(default=None)
    system_enabled: bool = False
    bytes_used: int = 0
    limit: int = 0
    rows: tuple[tuple[str, str, str], ...] = ()
    # 分层项目文件不参与规则启停、遮蔽或判重。
    project_files: tuple[tuple[str, str], ...] = ()


class ContextFile(BaseModel):
    """一份被纳入的上下文文件。"""

    # 段落标题：相对最外层目录的 POSIX 路径（用户级固定为 ``~/.heagent/AGENTS.md``）。
    label: str
    # 文件绝对路径（仅用于诊断，不进提示词）。
    path: str
    content: str
    # 该段是否被预算截断（头部保留 + 显式标记）。
    truncated: bool = False


class ContextBundle(BaseModel):
    """一次分层扫描的结果（结构化，供调用方与测试断言层序 / 预算行为）。"""

    files: list[ContextFile] = Field(default_factory=list)
    # 因预算被整段丢弃的 label（按层序由外到内）。
    omitted: list[str] = Field(default_factory=list)
    # 省略说明行（为空表示无省略）；由 :meth:`render` 追加在末尾。
    omitted_note: str = ""
    # 最终渲染串的 UTF-8 字节数（含规则、分隔符和省略说明行）。
    bytes_used: int = 0
    rule_budget: RuleBudget = Field(default_factory=RuleBudget)
    _project_files: tuple[tuple[str, str], ...] = PrivateAttr(default=())
    _candidates: tuple[RuleCandidate, ...] = PrivateAttr(default=())
    _disabled: frozenset[RuleKey] | None = PrivateAttr(default_factory=frozenset)

    @property
    def truncated(self) -> bool:
        """是否有段落被截断或被丢弃。"""
        return (
            bool(self.omitted)
            or any(f.truncated for f in self.files)
            or any(item.reason == "over_budget" for item in self.rule_budget.skipped)
        )

    @property
    def empty(self) -> bool:
        """是否未命中任何上下文文件。"""
        return not self.files and not self.rule_budget.sections

    def render(self) -> str | None:
        """渲染为注入用的文本；无文件时返回 None（不注入空块）。"""
        if self.empty:
            return None
        parts = list(self.rule_budget.sections)
        parts.extend(_header(item.label) + item.content for item in self.files)
        if self.files and self.omitted_note:
            parts.append(self.omitted_note)
        return SECTION_SEPARATOR.join(parts)


def refresh_rules(bundle: ContextBundle, root: Path, settings: Settings, paths: set[Path]) -> None:
    """只重选规则，保留首轮分层文件及其实际占用的字节。"""
    bundle._candidates = match_pending_rules(bundle._candidates, root, paths)
    merged = merge_rules(bundle._candidates, disabled=bundle._disabled)
    bundle.rule_budget = RuleBudget()
    context_bytes = len((bundle.render() or "").encode("utf-8"))
    bundle.rule_budget = budget_rules(merged, limit=settings.context_files_max_bytes, context_bytes=context_bytes)
    bundle.bytes_used = len((bundle.render() or "").encode("utf-8"))


def _read_text(path: Path) -> str | None:
    """读取并 strip 文件内容；不存在 / 非文件 / 空白内容返回 None。

    坏编码（二进制文件）按不可读处理并告警——上下文文件的读取失败不得打断 agent 运行。
    """
    try:
        if not path.is_file():
            return None
        content = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        logger.warning("Failed to read context file %s", path, exc_info=True)
        return None
    return content or None


def _repo_root(start: Path, *, max_levels: int) -> Path | None:
    """返回 ``start`` 或其祖先中最近的含仓库标记的目录；``max_levels`` 内未找到返回 None。"""
    current = start
    for _ in range(max_levels + 1):
        if any((current / marker).exists() for marker in _REPO_MARKERS):
            return current
        parent = current.parent
        if parent == current:
            return None
        current = parent
    return None


def _level_dirs(start: Path, *, max_levels: int) -> list[Path]:
    """返回由外到内的目录链 ``[仓库根, …, start]``；不在仓库内时为 ``[start]``。"""
    root = _repo_root(start, max_levels=max_levels)
    if root is None or root == start:
        return [start]
    chain: list[Path] = []
    current = start
    while current != root:
        chain.append(current)
        current = current.parent
    chain.append(root)
    chain.reverse()
    return chain


def _label(directory: Path, rel: str, outermost: Path) -> str:
    """段落标题：相对最外层目录的 POSIX 路径（最外层即 ``rel`` 本身，与旧行为一致）。"""
    try:
        return (directory / rel).relative_to(outermost).as_posix()
    except ValueError:
        return rel


def _header(label: str) -> str:
    return f"## {label}\n\n"


def _slice_bytes(text: str, budget: int) -> str:
    """按 UTF-8 字节截断文本（不切坏多字节字符）。"""
    if budget <= 0:
        return ""
    raw = text.encode("utf-8")
    if len(raw) <= budget:
        return text
    # errors="ignore"：丢弃结尾被切断的半个多字节字符，保证解码结果仍是合法 UTF-8。
    return raw[:budget].decode("utf-8", errors="ignore")


def _truncation_marker(kept: int, total: int) -> str:
    return f"\n\n… (truncated — kept the first {kept} of {total} bytes)"


def _fit_section(section: str, budget: int) -> str | None:
    """预算内放下整段；放不下但预算可观时保留头部并加标记；否则返回 None（整段丢弃）。

    标记长度按**悲观值**（``total``，即 kept 的上界）预留，故单次计算即保证结果不超预算。
    只做「头部保留 + 显式标记」，不做语义压缩——被丢内容一律可见。
    """
    total = len(section.encode("utf-8"))
    if total <= budget:
        return section
    if budget < _MIN_PARTIAL_BYTES:
        return None
    reserved = len(_truncation_marker(total, total).encode("utf-8"))
    kept = _slice_bytes(section, max(budget - reserved, 0))
    return kept + _truncation_marker(len(kept.encode("utf-8")), total)


def _omission_note(omitted: Iterable[str], limit: int) -> str:
    """构造省略说明行（显式列出被丢弃的文件与预算值，供用户调高预算）。"""
    labels = list(omitted)
    listed = ", ".join(labels[:_OMISSION_LABEL_LIMIT])
    if len(labels) > _OMISSION_LABEL_LIMIT:
        listed += f", … (+{len(labels) - _OMISSION_LABEL_LIMIT} more)"
    return (
        f"(context files omitted: {len(labels)} — CONTEXT_FILES_MAX_BYTES={limit} exhausted; "
        f"raise the budget to include: {listed})"
    )


def collect_context_files(
    cwd: str | None = None,
    *,
    settings: Settings | None = None,
    max_bytes: int | None = None,
    user_level: bool | None = None,
    home: Path | None = None,
    max_levels: int = _MAX_LEVELS,
    rule_paths: Iterable[str | Path] = (),
) -> ContextBundle:
    """分层收集上下文文件并按字节预算裁剪（纯读，不注入）。

    参数：
        cwd: 起始目录，默认当前工作目录
        settings: 本次请求的配置快照，默认使用全局配置
        max_bytes: 字节预算；None 时取 ``Settings.context_files_max_bytes``
        user_level: 是否纳入用户级文件；None 时取 ``Settings.context_files_user_level``
        home: 用户级文件的 home 根（测试注入用），默认 ``Path.home()``
        max_levels: 上溯层数上限（含起始目录）
        rule_paths: 本次文件操作的工作区相对路径或绝对路径，默认仅注入常驻规则
    返回：
        结构化结果 :class:`ContextBundle`（``files`` 只含分层文件，``rule_budget`` 记录规则取舍）
    """
    # 惰性 import：context 层其余模块均不依赖 config，此处保持同样的导入期零耦合。
    from heagent.config import get_settings

    settings = settings or get_settings()
    limit = settings.context_files_max_bytes if max_bytes is None else max_bytes
    include_user = settings.context_files_user_level if user_level is None else user_level

    start = Path(cwd or ".").resolve()
    # 工作区由调用方指定，分层上下文的仓库边界不扩大规则的读取范围。
    candidates = discover_rules(start, settings, rule_paths=rule_paths)
    try:
        disabled = disabled_rules(start) if settings.context_files_enabled else frozenset()
    except (OSError, ValueError, RuntimeError):
        # 状态不可用时保留分层上下文，避免重新启用已禁用的规则。
        disabled = None
    merged = merge_rules(candidates, disabled=disabled)
    dirs = _level_dirs(start, max_levels=max_levels)
    outermost = dirs[0]
    logger.debug("Context level chain (outermost → cwd): %s", [str(d) for d in dirs])

    labels: list[str] = []
    paths: list[str] = []
    contents: list[str] = []
    if include_user:
        user_path = (home if home is not None else Path.home()) / _USER_CONTEXT_REL
        user_text = _read_text(user_path)
        if user_text is not None:
            # 标题固定为 ``~`` 形式：不把开发机 home 绝对路径泄进提示词。
            labels.append(_USER_CONTEXT_LABEL)
            paths.append(str(user_path))
            contents.append(user_text)

    # 项目内的字面目录 ~ 可能产生与用户文件相同的标题，按扫描位置区分来源。
    project_start = len(labels)
    for directory in dirs:
        for rel in _CONTEXT_FILES:
            text = _read_text(directory / rel)
            if text is None:
                continue
            labels.append(_label(directory, rel, outermost))
            paths.append(str(directory / rel))
            contents.append(text)

    sections = [_header(label) + content for label, content in zip(labels, contents, strict=True)]
    kept: dict[int, str] = {}
    omitted_indices: list[int] = []
    # 触发路径后仅重选规则，首轮就必须为可复用的分层上下文计入全部渲染开销。
    strict_budget = bool(merged.rules) or any(item.reason == "frontmatter" for item in merged.skipped)
    remaining = limit
    # 由近到远分配预算：越靠近 cwd 的项目文件越具体，优先保留。
    for index in reversed(range(len(sections))):
        separator = SEPARATOR_BYTES if strict_budget and kept else 0
        fitted = _fit_section(sections[index], remaining - separator)
        # 超长相对路径可能截在标题中。此时无法剥离完整标题，重新渲染会重复计入标题。
        if fitted is None or (strict_budget and not fitted.startswith(_header(labels[index]))):
            omitted_indices.append(index)
            continue
        kept[index] = fitted
        remaining -= separator + len(fitted.encode("utf-8"))
    omitted_indices.reverse()
    omitted = [labels[index] for index in omitted_indices]
    kept_indices = sorted(kept)

    files = [
        ContextFile(
            label=labels[index],
            path=paths[index],
            content=_body(kept[index], labels[index]),
            truncated=kept[index] != sections[index],
        )
        for index in kept_indices
    ]
    bundle = ContextBundle(
        files=files,
        omitted=omitted,
        omitted_note=_omission_note(omitted, limit) if omitted else "",
    )
    bundle._project_files = tuple(
        (item.label, "truncated" if item.truncated else "complete")
        for index, item in zip(kept_indices, files, strict=True)
        if index >= project_start
    ) + tuple((labels[index], "over_budget") for index in omitted_indices if index >= project_start)
    truncated_labels = [item.label for item in files if item.truncated]
    if omitted or truncated_labels:
        logger.warning(
            "Context files exceeded CONTEXT_FILES_MAX_BYTES=%d: omitted=%s truncated=%s",
            limit,
            omitted,
            truncated_labels,
        )
    if strict_budget and files and bundle.omitted_note:
        note_bytes = SEPARATOR_BYTES + len(bundle.omitted_note.encode("utf-8"))
        if note_bytes <= remaining:
            remaining -= note_bytes
        else:
            # 说明本身也受预算约束，具体省略项已留在 omitted 及 warning 中。
            bundle.omitted_note = ""
    bundle._candidates = tuple(candidates)
    bundle._disabled = disabled
    bundle.rule_budget = budget_rules(merged, limit=limit, context_bytes=limit - remaining)
    bundle.bytes_used = len((bundle.render() or "").encode("utf-8"))
    return bundle


def _body(section: str, label: str) -> str:
    """从渲染段落取回正文，无规则时保留旧版对残缺标题的处理。"""
    header = _header(label)
    return section[len(header) :] if section.startswith(header) else section


def load_context_files(
    cwd: str | None = None,
    *,
    settings: Settings | None = None,
    max_bytes: int | None = None,
    user_level: bool | None = None,
    home: Path | None = None,
    max_levels: int = _MAX_LEVELS,
    rule_paths: Iterable[str | Path] = (),
    report: RuleReport | None = None,
    capture: Callable[[ContextBundle], None] | None = None,
) -> str | None:
    """分层扫描上下文文件，按优先级与字节预算合并返回；无文件时返回 None。

    传入 report 时，从同一份扫描结果填充诊断，不再读取文件。
    """
    bundle = collect_context_files(
        cwd,
        settings=settings,
        max_bytes=max_bytes,
        user_level=user_level,
        home=home,
        max_levels=max_levels,
        rule_paths=rule_paths,
    )
    if report is not None:
        report._workspace = Path(cwd or ".").resolve()
    if capture is not None:
        capture(bundle)
    return render_context(bundle, report)


def render_context(bundle: ContextBundle, report: RuleReport | None) -> str | None:
    """正文和诊断始终来自同一份预算结果。"""
    if report is not None:
        budget = bundle.rule_budget
        report.bytes_used = bundle.bytes_used
        report.limit = budget.limit
        report.project_files = bundle._project_files
        report.rows = tuple(
            (item.source, item.relative_path, item.reason or "loaded") for item in (*budget.loaded, *budget.skipped)
        )
    return bundle.render()
