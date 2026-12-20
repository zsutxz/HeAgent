"""从两个受限目录发现 Markdown 规则，按本次文件操作选择正文。"""

from __future__ import annotations

import errno
import logging
import os
import stat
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
    # 仅待匹配候选保留校验过的原文，合并时生成的诊断记录不携带它。
    pending_text: str | None = field(default=None, repr=False, compare=False)


def _read_rule(
    source: RuleSource,
    relative: str,
    target: Path,
    expected: os.stat_result,
    paths: tuple[tuple[str, ...], ...],
) -> RuleCandidate:
    try:
        # 使用发现时校验过的文件身份，复核通过后只从同一个句柄读取。
        with target.open(encoding="utf-8-sig") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(expected, opened):
                return RuleCandidate(source, relative, reason="unreadable")
            if target.resolve(strict=True) != target:
                return RuleCandidate(source, relative, reason="outside_root")
            text = stream.read()
    except UnicodeDecodeError:
        return RuleCandidate(source, relative, reason="invalid_utf8")
    except OSError:
        return RuleCandidate(source, relative, reason="unreadable")
    return _select_rule(source, relative, text, paths)


def _select_rule(source: RuleSource, relative: str, text: str, paths: tuple[tuple[str, ...], ...]) -> RuleCandidate:
    try:
        body = rule_body(text, paths)
    except ValueError:
        logger.warning("Skipping %s rule %r: invalid_paths", source, relative)
        return RuleCandidate(source, relative, reason="invalid_paths")
    if body is None:
        return RuleCandidate(source, relative, reason="frontmatter", pending_text=text)
    # 保留相对路径参与遮蔽，空正文不进入预算分配。
    if not body.strip():
        return RuleCandidate(source, relative, reason="empty")
    return RuleCandidate(source, relative, content=body)


def match_pending_rules(
    candidates: tuple[RuleCandidate, ...], root: Path, paths: set[Path]
) -> tuple[RuleCandidate, ...]:
    """本请求内已命中的候选保持生效，只用新增路径匹配待选原文。"""
    relative = relative_paths(root, paths)
    return tuple(
        _select_rule(item.source, item.relative_path, item.pending_text, relative)
        if item.pending_text is not None
        else item
        for item in candidates
    )


def _rule_root(source: RuleSource, base: Path, suffix: str) -> Path | None:
    try:
        root = base.resolve(strict=True)
        # 逐层检查，避免把重定向到缺失目标的 .heagent 或 rules 当成缺目录。
        for part in Path(suffix).parts:
            root /= part
            info = root.lstat()
            if stat.S_ISLNK(info.st_mode) or root.resolve(strict=True) != root:
                logger.warning("Skipping %s rule root: redirected", source)
                return None
            if not stat.S_ISDIR(info.st_mode):
                logger.warning("Skipping %s rule root: not_directory", source)
                return None
    except FileNotFoundError:
        return None
    except (OSError, RuntimeError, ValueError):
        logger.warning("Skipping %s rule root: unreadable", source)
        return None
    return root


def _discover(source: RuleSource, base: Path, suffix: str, paths: tuple[tuple[str, ...], ...]) -> list[RuleCandidate]:
    root = _rule_root(source, base, suffix)
    if root is None:
        return []

    found: list[RuleCandidate] = []
    pending = [(root, Path(), frozenset({root}))]
    while pending:
        directory, prefix, ancestors = pending.pop()
        try:
            entries = list(directory.iterdir())
        except OSError as exc:
            if directory == root:
                if not isinstance(exc, FileNotFoundError):
                    logger.warning("Skipping %s rule root: unreadable", source)
                return []
            found.append(RuleCandidate(source, prefix.as_posix(), reason="unreadable"))
            continue
        for entry in entries:
            relative = prefix / entry.name
            label = relative.as_posix()
            try:
                target = entry.resolve(strict=True)
                if not target.is_relative_to(root):
                    found.append(RuleCandidate(source, label, reason="outside_root"))
                    continue
                if target in ancestors:
                    found.append(RuleCandidate(source, label, reason="cycle"))
                    continue
                info = target.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    pending.append((target, relative, ancestors | {target}))
                elif entry.suffix.lower() == ".md":
                    if stat.S_ISREG(info.st_mode):
                        found.append(_read_rule(source, label, target, info, paths))
                    else:
                        found.append(RuleCandidate(source, label, reason="unreadable"))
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
    except FileNotFoundError:
        return []
    except (OSError, RuntimeError, ValueError):
        logger.warning("Skipping project rule root: unreadable")
        return []
    paths = relative_paths(root, rule_paths)
    if settings.context_rules_system_enabled:
        try:
            home = heagent_home()
        except (OSError, RuntimeError, ValueError):
            logger.warning("Skipping system rule root: unreadable")
        else:
            rules.extend(_discover("system", home, "rules", paths))
    rules.extend(_discover("project", root, ".heagent/rules", paths))
    return rules
