"""按相对路径合并系统规则和项目规则。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from heagent.context.rules_discovery import RuleCandidate

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heagent.context.rules_state import RuleKey


@dataclass(frozen=True, slots=True)
class MergedRules:
    """可供后续预算分配的规则和不含正文的跳过记录。"""

    rules: tuple[RuleCandidate, ...]
    skipped: tuple[RuleCandidate, ...]


def merge_rules(
    candidates: Iterable[RuleCandidate], *, disabled: frozenset[RuleKey] | None = frozenset()
) -> MergedRules:
    """按完整相对路径排序，同路径先列项目版，再列被遮蔽的系统版。"""
    ordered = sorted(candidates, key=lambda item: (item.relative_path, item.source == "system"))
    # 即使项目文件损坏或暂不可读，也不能意外启用同路径系统规则。
    project_paths = {item.relative_path for item in ordered if item.source == "project"}
    rules: list[RuleCandidate] = []
    skipped: list[RuleCandidate] = []
    for item in ordered:
        shadowed = item.source == "system" and item.relative_path in project_paths
        reason: str | None
        if shadowed:
            reason = "shadowed"
        elif disabled is None:
            reason = "state_error"
        elif (item.source, item.relative_path) in disabled:
            reason = "disabled"
        else:
            reason = item.reason
        if reason is None and not (item.content or "").strip():
            reason = "empty"
        if reason is None:
            rules.append(item)
        else:
            skipped.append(RuleCandidate(item.source, item.relative_path, reason=reason))
    return MergedRules(tuple(rules), tuple(skipped))
