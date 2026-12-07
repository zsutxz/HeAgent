"""``scripts/migrate_data_root_slug.py`` 的判据：整批原子（预检不过一件不搬）、多旧根不猜、锁文件不搬。

脚本不是包，按路径加载。数据家根经 ``HEAGENT_HOME`` 重定向到 tmp，工作区根与家根分开放。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from heagent.pub.workspace import WorkspacePaths, historical_project_slugs

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migrate_data_root_slug.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migrate_data_root_slug_under_test", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def data_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """数据家根指到 tmp；工作区根（``proj``）与家根分开，免得数据根套在工作区里面。"""
    home = tmp_path / "home"
    monkeypatch.setenv("HEAGENT_HOME", str(home))
    return home


def _legacy_root(home: Path, root: Path) -> Path:
    """本工作区最近一代旧数据根（``historical_project_slugs`` 的第一个）。"""
    return home / "projects" / historical_project_slugs(root)[0]


def _seed(path: Path, name: str = "memory/MEMORY.md") -> None:
    target = path / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x", encoding="utf-8")


def _run(script: ModuleType, monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["migrate_data_root_slug.py", *argv])
    return int(script.main())


def test_apply_moves_the_legacy_data_root_and_drops_lock_files(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """整目录搬到当前 slug；锁文件不是数据，搬完清掉；源目录不再存在。"""
    script = _load_script()
    root = tmp_path / "proj"
    legacy = _legacy_root(data_home, root)
    _seed(legacy)
    _seed(legacy, "runs/old.run.lock")
    target = WorkspacePaths.from_root(root).data_root

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    assert (target / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "x"
    assert list(target.rglob("*.lock")) == []
    assert not legacy.exists()


def test_dry_run_moves_nothing(data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = _load_script()
    root = tmp_path / "proj"
    legacy = _legacy_root(data_home, root)
    _seed(legacy)

    assert _run(script, monkeypatch, str(root)) == 0

    assert (legacy / "memory" / "MEMORY.md").exists()
    assert not WorkspacePaths.from_root(root).data_root.exists()


def test_non_empty_target_refuses_the_whole_batch(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """目标非空 ⇒ 拒绝（不合并：合并语义留给人工），源一件不动。"""
    script = _load_script()
    root = tmp_path / "proj"
    legacy = _legacy_root(data_home, root)
    _seed(legacy)
    target = WorkspacePaths.from_root(root).data_root
    _seed(target, "sessions/live.json")

    assert _run(script, monkeypatch, str(root), "--apply") == 2

    assert (legacy / "memory" / "MEMORY.md").exists()
    assert (target / "sessions" / "live.json").exists()


def test_two_non_empty_legacy_roots_are_not_guessed(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """多代旧目录都有内容 ⇒ 拒绝：搬错等于把两份数据强行并成一份，代价不可逆。"""
    script = _load_script()
    root = tmp_path / "proj"
    slugs = historical_project_slugs(root)
    assert len(slugs) >= 2, "本判据要求 historical_project_slugs 至少两代"
    for slug in slugs:
        _seed(data_home / "projects" / slug)

    assert _run(script, monkeypatch, str(root), "--apply") == 2

    assert all((data_home / "projects" / slug).exists() for slug in slugs)


def test_no_legacy_root_is_a_no_op(data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """幂等：没有旧目录直接 skip（返回 0），重复跑不报错。"""
    script = _load_script()
    root = tmp_path / "proj"

    assert _run(script, monkeypatch, str(root), "--apply") == 0
