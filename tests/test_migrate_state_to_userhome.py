"""``scripts/migrate_state_to_userhome.py`` 的判据：``--apply`` 整批原子（预检不过一件不动）、迁移范围含 ``user``。

脚本不是包，按路径加载。数据家根经 ``HEAGENT_HOME`` 重定向到 tmp，工作区根与家根分开放。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from heagent.pub.workspace import WorkspacePaths

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migrate_state_to_userhome.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migrate_state_to_userhome_under_test", _SCRIPT)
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


def _seed_legacy_state(root: Path, names: tuple[str, ...] = ("memory", "sessions", "user")) -> None:
    """在 ``<root>/.heagent`` 下造出旧布局：每个目录一个数据文件。"""
    for name in names:
        legacy = root / ".heagent" / name
        legacy.mkdir(parents=True)
        (legacy / f"{name}.dat").write_text(name, encoding="utf-8")


def _run(script: ModuleType, monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["migrate_state_to_userhome.py", *argv])
    return int(script.main())


def test_apply_moves_memory_sessions_and_user_into_the_data_root(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """迁移范围含项目级画像：运行期只从数据根读 ``user/USER.md``，不迁则画像不再注入。"""
    script = _load_script()
    root = tmp_path / "proj"
    _seed_legacy_state(root)
    (root / ".heagent" / "user" / "USER.md").write_text("# profile", encoding="utf-8")
    (root / ".heagent" / "memory" / "orphan.lock").write_text("", encoding="utf-8")

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    paths = WorkspacePaths.from_root(root)
    assert (paths.data_root / "memory" / "memory.dat").read_text(encoding="utf-8") == "memory"
    assert (paths.data_root / "sessions" / "sessions.dat").is_file()
    assert paths.profile_file.read_text(encoding="utf-8") == "# profile"
    assert not (root / ".heagent" / "user").exists()
    assert not list((paths.data_root / "memory").glob("*.lock")), "互斥锁不是数据，落盘后清掉"
    assert data_home in paths.profile_file.parents


def test_apply_refuses_the_whole_batch_before_moving_anything(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """任一目标非空 ⇒ 整批拒绝、一件不动：排在冲突项前面的目录不能已经被搬走。"""
    script = _load_script()
    root = tmp_path / "proj"
    _seed_legacy_state(root)
    occupied = WorkspacePaths.from_root(root).sessions
    occupied.mkdir(parents=True)
    (occupied / "keep.json").write_text("{}", encoding="utf-8")

    assert _run(script, monkeypatch, str(root), "--apply") == 2

    for name in ("memory", "sessions", "user"):
        assert (root / ".heagent" / name / f"{name}.dat").is_file(), f"{name} 不该被搬走"
    assert not WorkspacePaths.from_root(root).data_root.joinpath("memory").exists()
    err = capsys.readouterr().err
    assert "拒绝合并" in err and str(occupied) in err
    assert "未迁" in err


def test_dry_run_prints_the_whole_plan_and_moves_nothing(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """dry-run 只打印计划：三个目录都在计划里，盘上一样不动。"""
    script = _load_script()
    root = tmp_path / "proj"
    _seed_legacy_state(root)

    assert _run(script, monkeypatch, str(root)) == 0

    assert capsys.readouterr().out.count("[dry]") == 3
    for name in ("memory", "sessions", "user"):
        assert (root / ".heagent" / name / f"{name}.dat").is_file()
    assert not WorkspacePaths.from_root(root).data_root.exists()


def test_an_existing_empty_target_directory_is_reused(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """目标目录存在但是空的 ⇒ 不算冲突，照常搬进去。"""
    script = _load_script()
    root = tmp_path / "proj"
    _seed_legacy_state(root, ("sessions",))
    WorkspacePaths.from_root(root).sessions.mkdir(parents=True)

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    assert (WorkspacePaths.from_root(root).sessions / "sessions.dat").is_file()
