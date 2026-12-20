"""按原上下文、项目规则、系统规则的顺序分配渲染字节。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from heagent.context.rules_discovery import RuleCandidate

if TYPE_CHECKING:
    from heagent.context.rules_merge import MergedRules

SECTION_SEPARATOR = "\n\n---\n\n"
SEPARATOR_BYTES = len(SECTION_SEPARATOR.encode("utf-8"))


@dataclass(frozen=True, slots=True)
class RuleBudget:
    """本次实际采用的段落及不含正文的加载和跳过记录。"""

    limit: int = 0
    sections: tuple[str, ...] = field(default=(), repr=False)
    loaded: tuple[RuleCandidate, ...] = ()
    skipped: tuple[RuleCandidate, ...] = ()


def _check_path(item: RuleCandidate) -> RuleCandidate:
    """非 UTF-8 文件名仅以转义形式进入诊断，保留已知跳过原因。"""
    try:
        item.relative_path.encode("utf-8")
    except UnicodeEncodeError:
        display = item.relative_path.encode("utf-8", errors="backslashreplace").decode("utf-8")
        return RuleCandidate(item.source, display, reason=item.reason or "invalid_path")
    return item


def budget_rules(merged: MergedRules, *, limit: int, context_bytes: int) -> RuleBudget:
    """先给项目规则选取余量，再按系统在前、项目在后的顺序输出。"""
    remaining = limit - context_bytes
    skipped = [_check_path(item) for item in merged.skipped]
    sections: list[str] = []
    loaded: list[RuleCandidate] = []
    for source in ("project", "system"):
        selected: list[str] = []
        records: list[RuleCandidate] = []
        for candidate in merged.rules:
            if candidate.source != source:
                continue
            item = _check_path(candidate)
            if item.reason is not None:
                skipped.append(item)
                continue
            section = f"## {item.source} rules/{item.relative_path}\n\n{item.content}"
            cost = len(section.encode("utf-8"))
            if remaining < limit:
                cost += SEPARATOR_BYTES
            if cost > remaining:
                skipped.append(RuleCandidate(item.source, item.relative_path, reason="over_budget"))
                continue
            remaining -= cost
            selected.append(section)
            records.append(RuleCandidate(item.source, item.relative_path))
        sections[:0] = selected
        loaded[:0] = records
    return RuleBudget(limit, tuple(sections), tuple(loaded), tuple(skipped))
