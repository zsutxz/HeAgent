"""scripts/lock_requirements.py 生成逻辑的单元测试。

2026-12-09 门禁镜像构建炸雷的回归钉：锁由 Windows 宿主全量 freeze 生成，mcp 的 Windows-only
传递依赖 pywin32 因此以裸行进锁（a0213930），Linux 门禁镜像 pip install -r 时
无 wheel 可装、断构建（2026-12-09 用户实测）。修法 = 生成时回植上游环境标记，钉三件事：

1. Windows-gated 依赖的锁行回植 marker，Linux pip 跳过、Windows 照装；
2. 判定只认「全部引用都带 win-gating 标记」的包，存在裸引用（跨平台证据）或仅非 win
   标记引用时保持裸行，不猜；
3. 带标记的锁行通过形态自检，裸行形态不变。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_SPEC = importlib.util.spec_from_file_location("lock_requirements", ROOT / "scripts" / "lock_requirements.py")
assert _SPEC is not None and _SPEC.loader is not None
lock_mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(lock_mod)


# == win_gate_markers：引用面 -> 回植 marker 的判定 ==


def test_annotates_when_all_references_are_win_gated() -> None:
    """全部引用都带 win-gating 标记且无裸引用：回植（取排序首条，保证确定性）。"""
    refs = {
        "pywin32": {
            "markers": [
                "sys_platform == 'win32' and python_version < '3.14'",
                "sys_platform == 'win32' and python_version >= '3.14'",
            ],
            "bare": 0,
        }
    }
    annotated = lock_mod.win_gate_markers(refs)
    assert annotated == {"pywin32": "sys_platform == 'win32' and python_version < '3.14'"}


def test_no_annotation_when_a_bare_reference_exists() -> None:
    """存在裸引用 = 跨平台证据：不回植，即使同时存在 win-gating 标记。"""
    refs = {
        "somepkg": {
            "markers": ["sys_platform == 'win32'"],
            "bare": 2,
        }
    }
    assert lock_mod.win_gate_markers(refs) == {}


def test_no_annotation_when_only_non_win_markers() -> None:
    """只有非 win 标记引用（extra 独占 / 非 Windows 平台约束）：无法证明 Windows-only，不回植。"""
    refs = {
        "uvicorn": {"markers": ["sys_platform != 'emscripten'"], "bare": 0},
        "someextra": {"markers": ["extra == 'mcp'"], "bare": 0},
    }
    assert lock_mod.win_gate_markers(refs) == {}


def test_win_gate_marker_vars_recognized() -> None:
    """win-gating 判定只认取值为 Windows 系的三种写法；跨 OS 值（ARM64/AMD64）与 POSIX 值不算。"""
    refs = {
        "a": {"markers": ["platform_system == 'Windows'"], "bare": 0},
        "b": {"markers": ["os_name == 'nt'"], "bare": 0},
        "d": {"markers": ["sys_platform == 'linux2'"], "bare": 0},
        "e": {"markers": ["platform_machine == 'ARM64'"], "bare": 0},
    }
    got = lock_mod.win_gate_markers(refs)
    assert got == {
        "a": "platform_system == 'Windows'",
        "b": "os_name == 'nt'",
    }
    # linux2 是 POSIX 值、ARM64 是跨 OS 值：都不判定为 win-gating
    assert "d" not in got
    assert "e" not in got


def test_build_entries_transplants_marker_after_sort() -> None:
    """回植发生在排序之后：锁行仍按 name 字母序，pywin32 行带 marker 后缀。"""
    frozen = ["click==8.5.1", "pywin32==312"]
    entries, dropped = lock_mod.build_entries(frozen, win_markers={"pywin32": "sys_platform == 'win32'"})
    assert dropped == 0
    assert entries == [
        "click==8.5.1",
        "pywin32==312; sys_platform == 'win32'",
    ]


def test_build_entries_keeps_bare_lines_untouched() -> None:
    """不在 marker 表里的包保持裸行（默认安全面不变）。"""
    entries, dropped = lock_mod.build_entries(["click==8.5.1"], win_markers={"pywin32": "x"})
    assert entries == ["click==8.5.1"]
    assert dropped == 0


def test_assert_lock_shape_accepts_annotated_line() -> None:
    """形态自检接受带 marker 的行；仍拒绝真坏的形态。"""
    nl2 = chr(10)
    text = "click==8.5.1" + nl2 + "pywin32==312; sys_platform == 'win32' and python_version < '3.14'" + nl2
    lock_mod._assert_lock_shape(text)
    with pytest.raises(SystemExit):
        lock_mod._assert_lock_shape("click ==8.5.1" + nl2)
    with pytest.raises(SystemExit):
        lock_mod._assert_lock_shape("pywin32==312; " + nl2)
