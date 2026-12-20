"""从两个受限目录发现 Markdown 规则，按本次文件操作选择正文。"""

from __future__ import annotations

import errno
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from heagent.context.rules_match import relative_paths, rule_body
from heagent.pub.workspace import heagent_home

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heagent.config import Settings

logger = logging.getLogger(__name__)

RuleSource = Literal["system", "project"]


@dataclass(frozen=True, slots=True)
class RuleCandidate:
    """保留未加载的相对标识，供合并时判断遮蔽。只有 reason 为空时才有正文。"""

    source: RuleSource
    relative_path: str
    content: str | None = field(default=None, repr=False)
    reason: str | None = None


def _read_rule(source: RuleSource, relative: str, target: Path, paths: tuple[tuple[str, ...], ...]) -> RuleCandidate:
    try:
        text = target.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return RuleCandidate(source, relative, reason="invalid_utf8")
    except OSError:
        return RuleCandidate(source, relative, reason="unreadable")
    try:
        body = rule_body(text, paths)
    except ValueError:
        logger.warning("Skipping %s rule %r: invalid_paths", source, relative)
        return RuleCandidate(source, relative, reason="invalid_paths")
    if body is None:
        return RuleCandidate(source, relative, reason="frontmatter")
    # 保留相对路径参与遮蔽，空正文不进入预算分配。
    if not body.strip():
        return RuleCandidate(source, relative, reason="empty")
    return RuleCandidate(source, relative, content=body)


def _discover(source: RuleSource, base: Path, suffix: str, paths: tuple[tuple[str, ...], ...]) -> list[RuleCandidate]:
    try:
        root = base.resolve(strict=True) / suffix
        # 拒绝规则根自身或项目 .heagent 被链接重定向。
        if root.resolve(strict=True) != root or not root.is_dir():
            return []
    except (OSError, RuntimeError):
        return []

    found: list[RuleCandidate] = []
    pending = [(root, Path(), frozenset({root}))]
    while pending:
        directory, prefix, ancestors = pending.pop()
        try:
            entries = list(directory.iterdir())
        except OSError:
            found.append(RuleCandidate(source, prefix.as_posix(), reason="unreadable"))
            continue
        for entry in entries:
            relative = prefix / entry.name
            label = relative.as_posix()
            try:
                target = entry.resolve(strict=True)
                if not target.is_relative_to(root):
                    found.append(RuleCandidate(source, label, reason="outside_root"))
                elif target in ancestors:
                    found.append(RuleCandidate(source, label, reason="cycle"))
                elif target.is_dir():
                    pending.append((target, relative, ancestors | {target}))
                elif entry.suffix.lower() == ".md" and target.is_file():
                    found.append(_read_rule(source, label, target, paths))
            except RuntimeError:
                # Python 3.12 及以下的 resolve(strict=True) 用 RuntimeError 表示循环链接。
                found.append(RuleCandidate(source, label, reason="cycle"))
            except OSError as exc:
                reason = "cycle" if exc.errno == errno.ELOOP else "unreadable"
                found.append(RuleCandidate(source, label, reason=reason))
    return sorted(found, key=lambda item: item.relative_path)


def discover_rules(
    project_root: str | Path, settings: Settings, *, rule_paths: Iterable[str | Path] = ()
) -> list[RuleCandidate]:
    """每次按当前配置读取启用的来源，保留两个来源的同名候选。"""
    if not settings.context_files_enabled:
        return []
    rules: list[RuleCandidate] = []
    try:
        root = Path(project_root).resolve()
    except (OSError, RuntimeError):
        return []
    paths = relative_paths(root, rule_paths)
    if settings.context_rules_system_enabled:
        rules.extend(_discover("system", heagent_home(), "rules", paths))
    rules.extend(_discover("project", root, ".heagent/rules", paths))
    return rules
