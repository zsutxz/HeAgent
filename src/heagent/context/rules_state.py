"""按工作区持久化禁用的规则标识。"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path, PureWindowsPath

from heagent.pub.persist import atomic_update_text, is_link_or_junction
from heagent.pub.workspace import heagent_home

RuleKey = tuple[str, str]
_KEY_PARTS = 2


def valid_rule_key(source: str, path: str) -> bool:
    """只接受完整、无遍历段的 POSIX 相对 Markdown 路径。"""
    return (
        source in ("system", "project")
        and path.isprintable()
        and "\\" not in path
        and not PureWindowsPath(path).drive
        and Path(path).suffix.lower() == ".md"
        and all(part not in ("", ".", "..") for part in path.split("/"))
    )


def _state_path(root: Path) -> Path:
    canonical = os.path.normcase(str(root.resolve()))
    digest = hashlib.sha256(os.fsencode(canonical)).hexdigest()
    directory = heagent_home().resolve() / "rules-state"
    path = directory / f"{digest}.json"
    for entry in (directory, path, path.with_suffix(".json.lock")):
        if is_link_or_junction(entry):
            raise ValueError("unsafe_state")
        try:
            mode = entry.lstat().st_mode
        except FileNotFoundError:
            continue
        expected = stat.S_ISDIR if entry == directory else stat.S_ISREG
        if not expected(mode):
            raise ValueError("unsafe_state")
    return path


def _decode(text: str) -> set[RuleKey]:
    rows = json.loads(text)
    if not isinstance(rows, list):
        raise ValueError("invalid_state")
    keys = set()
    for row in rows:
        if not (
            isinstance(row, list)
            and len(row) == _KEY_PARTS
            and all(isinstance(part, str) for part in row)
            and valid_rule_key(row[0], row[1])
        ):
            raise ValueError("invalid_state")
        keys.add((row[0], row[1]))
    return keys


def disabled_rules(root: Path) -> frozenset[RuleKey]:
    """读取请求开关快照，缺省时不创建目录或文件。"""
    try:
        text = _state_path(root).read_text(encoding="utf-8")
    except FileNotFoundError:
        return frozenset()
    return frozenset(_decode(text))


def set_rule_disabled(root: Path, key: RuleKey, *, disabled: bool) -> None:
    """在跨进程锁内更新已确认唯一的标识，原子替换工作区设置。"""
    if not valid_rule_key(*key):
        raise ValueError("invalid_key")
    path = _state_path(root)

    def update(text: str) -> tuple[str, None]:
        keys = _decode(text) if text or path.exists() else set()
        if disabled:
            keys.add(key)
        else:
            keys.discard(key)
        return json.dumps(sorted(keys), ensure_ascii=False) + "\n", None

    atomic_update_text(path, update)
