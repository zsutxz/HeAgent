"""规则头部仅接受 paths 字符串列表。匹配时每个普通 glob 只消费一个路径段。"""

from __future__ import annotations

import json
import re
from fnmatch import fnmatchcase
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

from heagent.pub.frontmatter import split_frontmatter

if TYPE_CHECKING:
    from collections.abc import Iterable

# 行内逗号只在引号外分隔。单引号用两个单引号转义，双引号使用 JSON 转义。
_ITEM = re.compile(r""""(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^'",]+""")
_SEPARATOR = re.compile(r"\s*,\s*")
_NON_STRING = re.compile(
    r"~|null|true|false|yes|no|on|off|[-+]?(?:\.(?:inf|nan)|0x[\da-f_]+|0o[0-7_]+|0b[01_]+|"
    r"(?:\d[\d_]*(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?)",
    re.I,
)


def _valid_segment(part: str) -> bool:
    """fnmatch 会把未闭合的方括号当字面量，规则头部须提前拒绝。"""
    if not re.fullmatch(r"(?:[^\[\]]|\[[^\[\]]+\])+", part):
        return False
    for group in re.findall(r"\[([^\]]+)\]", part):
        chars = group.removeprefix("!")
        if not chars or any(start > end for start, end in re.findall(r"(.)-(.)", chars)):
            return False
    return True


def _pattern(token: str) -> tuple[str, ...]:
    if token.startswith('"'):
        value: str = json.loads(token)
    elif token.startswith("'"):
        value = token[1:-1].replace("''", "'")
    else:
        if (
            token.startswith(("!", "&", "*", "[", "{", "|", ">", "#", "- "))
            or _NON_STRING.fullmatch(token)
            or " #" in token
        ):
            raise ValueError
        value = token
    parts = value.replace("\\", "/").split("/")
    if (
        not value.isprintable()
        or ":" in value
        or any(not part.strip() or part in (".", "..") or not _valid_segment(part) for part in parts)
    ):
        raise ValueError
    return tuple(parts)


def _inline(value: str) -> list[tuple[str, ...]]:
    if not (value.startswith("[") and value.endswith("]")):
        raise ValueError
    items = value[1:-1].strip()
    patterns = []
    pos = 0
    while pos < len(items):
        match = _ITEM.match(items, pos)
        if not match:
            raise ValueError
        patterns.append(_pattern(match.group().strip()))
        pos = match.end()
        if pos == len(items):
            break
        separator = _SEPARATOR.match(items, pos)
        if not separator:
            raise ValueError
        pos = separator.end()
    return patterns


def _patterns(raw: str) -> list[tuple[str, ...]]:
    lines = [line.rstrip() for line in raw.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not lines or not lines[0].startswith("paths:"):
        raise ValueError
    value = lines[0].removeprefix("paths:").strip()
    if value:
        if len(lines) != 1:
            raise ValueError
        return _inline(value)
    indent = len(lines[1]) - len(lines[1].lstrip()) if len(lines) > 1 else 0
    prefix = " " * indent + "- "
    patterns = []
    for line in lines[1:]:
        token = line.removeprefix(prefix).strip()
        if not line.startswith(prefix) or not token or re.match(r"[?-](?:\s|$)", token):
            raise ValueError
        if token.startswith(("'", '"')) and not _ITEM.fullmatch(token):
            raise ValueError
        patterns.append(_pattern(token))
    return patterns


def rule_body(text: str, paths: tuple[tuple[str, ...], ...]) -> str | None:
    """返回常驻或命中的正文，未命中返回 None，头部无效抛出 ValueError。"""
    stripped = text.lstrip()
    if stripped.partition("\n")[0].rstrip() != "---":
        return text
    header = split_frontmatter(stripped, closed_at_eof=True)
    if header is None:
        raise ValueError
    raw, _, body = header
    patterns = _patterns(raw)
    if not patterns:
        raise ValueError
    if any(_matches(pattern, path) for pattern in patterns for path in paths):
        return body
    return None


def _matches(pattern: tuple[str, ...], path: tuple[str, ...]) -> bool:
    """先让 ** 匹配零段，后续失配时只扩展最近的 **，避免递归枚举。"""
    i = j = 0
    star = -1
    consumed = 0
    while j < len(path):
        if i < len(pattern) and pattern[i] == "**":
            star, consumed = i, j
            i += 1
        elif i < len(pattern) and fnmatchcase(path[j], pattern[i]):
            i += 1
            j += 1
        elif star >= 0:
            consumed += 1
            i, j = star + 1, consumed
        else:
            return False
    return all(part == "**" for part in pattern[i:])


def relative_paths(root: Path, paths: Iterable[str | Path]) -> tuple[tuple[str, ...], ...]:
    """以工作区为基准解析文件操作路径，丢弃外部目标、异平台盘符和无效路径。"""
    if isinstance(paths, str):
        paths = (paths,)
    result = set()
    for path in paths:
        # 本机 Path 已按平台分段，POSIX 文件名中的反斜杠和冒号应原样保留。
        if isinstance(path, str):
            path = path.replace("\\", "/")
            if PureWindowsPath(path).drive and not Path(path).is_absolute():
                continue
        try:
            parts = (root / path).resolve().relative_to(root).parts
        except (ValueError, OSError, RuntimeError):
            continue
        if parts:
            result.add(parts)
    return tuple(result)
