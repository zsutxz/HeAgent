"""字符串形式 ``patch`` / ``monkeypatch.setattr`` 目标的解析守卫。

为什么需要这条：搬移 / 拆分 / 改名源码符号后，测试里用「点分字符串」定位的
``monkeypatch.setattr("heagent.x.y", ...)`` 与 ``patch("heagent.x.y")`` **不会在 import
期报错**——只会在那条测试真正跑起来时才静默失配（或改到了同名的其它东西）。历史上拆
``run_lifecycle``（``a6a608f2``）后先后需要 ``701226d2`` 补 ``__all__`` re-export、
``75511c83`` 补漏改的测试替身，都是这一类的复发。

``CLAUDE.md`` 目前只把它写成人工纪律（「搬代码前先 grep patch 用的字符串路径」），人工纪律
拦不住忘性。本测试把它转成确定性检查：扫描 ``tests/`` 里所有指向本包（``heagent.`` 前缀）的
点分字符串目标，逐个「import 最长可导入前缀 + 逐段 getattr」解析，缺任何一环即红，报出
「文件:行 目标 -> 缺哪个 attr」。

边界（刻意排除，避免假阳性）：
- 首参不是字符串（``monkeypatch.setattr(module, "name", ...)``、``patch.object(obj, "name")``）
  不是脆弱面——模块对象本身会解析，改名的错误在 import 期就暴露。
- ``raising=False`` = 故意「不存在也创建」，允许解析不到。
- 非 ``heagent.`` 前缀的外部目标（``os.environ`` / ``sys.argv`` / ``builtins.*``）不受本仓搬移影响。
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

_TESTS_ROOT = Path(__file__).resolve().parent
_REPO_ROOT = _TESTS_ROOT.parent

#: 会拿「点分字符串」定位符号的调用名；``object``（patch.object 首参是对象）刻意不列。
_STRING_TARGET_CALLS = frozenset({"setattr", "delattr", "patch", "dict"})

_OWN_PREFIX = "heagent."


def _is_string_target_call(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr in _STRING_TARGET_CALLS
    # ``from unittest.mock import patch`` 之后直接 ``patch(...)``
    return isinstance(func, ast.Name) and func.id == "patch"


def _is_tolerated(call: ast.Call) -> bool:
    """``raising=False`` 表示「不存在也创建」，解析不到属预期。"""
    return any(
        kw.arg == "raising" and isinstance(kw.value, ast.Constant) and kw.value.value is False for kw in call.keywords
    )


def _collect_targets() -> list[tuple[str, int, str]]:
    """返回 ``(相对仓库根的路径, 行号, 点分目标)``，只收本包前缀、非 tolerated 的字符串目标。"""
    found: list[tuple[str, int, str]] = []
    for path in sorted(_TESTS_ROOT.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # 语法坏掉的测试文件由 pytest 自己报，这里不重复
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args or not _is_string_target_call(node):
                continue
            first = node.args[0]
            if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
                continue
            target = first.value
            if not target.startswith(_OWN_PREFIX) or _is_tolerated(node):
                continue
            found.append((str(path.relative_to(_REPO_ROOT)), node.lineno, target))
    return found


def _resolve_problem(target: str) -> str | None:
    """能解析到返回 ``None``；否则返回人类可读原因（缺哪个 attr / 无 importable 前缀）。"""
    parts = target.split(".")
    if any(part == "" for part in parts):
        return "malformed dotted target"
    for cut in range(len(parts), 0, -1):
        module_name = ".".join(parts[:cut])
        try:
            obj = importlib.import_module(module_name)
        except Exception:  # noqa: BLE001, S112 - 探测可导入前缀，某个前缀 import 失败是正常分支
            continue
        for attr in parts[cut:]:
            if not hasattr(obj, attr):
                return f"attribute {attr!r} missing after module {module_name}"
            obj = getattr(obj, attr)
        return None
    return "no importable prefix"


def test_every_heagent_patch_target_resolves() -> None:
    targets = _collect_targets()
    assert targets, "扫描到 0 个 heagent.* 字符串 patch 目标——扫描器本身可能坏了"
    problems = [
        f"{location}:{lineno} -> {target}  ({reason})"
        for location, lineno, target in targets
        if (reason := _resolve_problem(target)) is not None
    ]
    assert not problems, (
        "以下字符串 patch 目标解析不到（搬移/改名后仍按旧路径定位 = 运行时静默失配）：\n  "
        + "\n  ".join(problems)
        + "\n修法：把目标改成符号现在的真实落点，或在旧模块显式 re-export（勿只改被测实现）。"
    )
