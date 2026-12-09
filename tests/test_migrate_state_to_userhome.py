"""``scripts/migrate_state_to_userhome.py`` 的判据：``--apply`` 整批原子（预检不过一件不动）、迁移范围含 ``user``
且**不含** ``memory``。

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


def _seed_legacy_state(root: Path, names: tuple[str, ...] = ("sessions", "user")) -> None:
    """在 ``<root>/.heagent`` 下造出旧布局：每个目录一个数据文件。"""
    for name in names:
        legacy = root / ".heagent" / name
        legacy.mkdir(parents=True)
        (legacy / f"{name}.dat").write_text(name, encoding="utf-8")


def _run(script: ModuleType, monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["migrate_state_to_userhome.py", *argv])
    return int(script.main())


def test_apply_moves_sessions_and_user_into_the_data_root(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """迁移范围含项目级画像：运行期只从数据根读 ``user/USER.md``，不迁则画像不再注入。"""
    script = _load_script()
    root = tmp_path / "proj"
    _seed_legacy_state(root)
    (root / ".heagent" / "user" / "USER.md").write_text("# profile", encoding="utf-8")
    (root / ".heagent" / "sessions" / "orphan.lock").write_text("", encoding="utf-8")

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    paths = WorkspacePaths.from_root(root)
    assert (paths.data_root / "sessions" / "sessions.dat").read_text(encoding="utf-8") == "sessions"
    assert paths.profile_file.read_text(encoding="utf-8") == "# profile"
    assert not (root / ".heagent" / "user").exists()
    assert not list((paths.data_root / "sessions").glob("*.lock")), "互斥锁不是数据，落盘后清掉"
    assert data_home in paths.profile_file.parents


def test_memory_stays_in_the_project_declaration_area(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``memory`` 自 2026-12-09 起常驻项目声明区（随项目走），不在迁移范围：脚本绝不能把活的记忆搬进
    数据根——那是没人读的位置，搬完表现为「记忆清空」且不报错。

    证伪方向：``_MOVED`` 里留着 ``memory`` ⇒ 这里 ``MEMORY.md`` 被搬走、断言转红。
    """
    script = _load_script()
    root = tmp_path / "proj"
    _seed_legacy_state(root, ("sessions",))
    memory_file = WorkspacePaths.from_root(root).memory_file
    memory_file.parent.mkdir(parents=True)
    memory_file.write_text("- 活的记忆", encoding="utf-8")

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    assert "memory" not in script._MOVED
    assert memory_file.read_text(encoding="utf-8") == "- 活的记忆"
    assert not WorkspacePaths.from_root(root).data_root.joinpath("memory").exists()
    assert (WorkspacePaths.from_root(root).sessions / "sessions.dat").is_file()  # 同批的 sessions 照常迁
    assert capsys.readouterr().out.count("[apply]") == 1


def test_a_held_lock_refuses_the_whole_batch_before_moving(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """源目录里有**被持有**的锁 ⇒ 实迁前整批拒绝（退出码 2）、一件不动（2026-12-08 审查 M9）。

    旧脚本搬完再裸 unlink 锁：Windows 上 move 遇打开中的文件直接抛错（半搬现场）；裸 unlink 让
    「持有者锁旧 inode」与「下一个执行者拿到同路径新文件」同时成立。回收必须先经
    ``persist.retire_lock``（先非阻塞拿锁），拿不到即整批拒绝——与 ``migrate_data_root_slug`` 同口径。
    """
    import os as _os

    from heagent.pub.persist import _acquire_lock

    script = _load_script()
    root = tmp_path / "proj"
    _seed_legacy_state(root)
    held = root / ".heagent" / "sessions" / "live.lock"
    held.write_bytes(b"\n")

    fd = _os.open(str(held), _os.O_RDWR)
    try:
        _acquire_lock(fd, 0.0)
        assert _run(script, monkeypatch, str(root), "--apply") == 2
    finally:
        _os.close(fd)

    for name in ("sessions", "user"):
        assert (root / ".heagent" / name / f"{name}.dat").is_file(), f"{name} 不该被搬走"
    assert held.exists(), "被持有的锁绝不能被删"
    assert "仍被持有" in capsys.readouterr().err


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

    for name in ("sessions", "user"):
        assert (root / ".heagent" / name / f"{name}.dat").is_file(), f"{name} 不该被搬走"
    assert not WorkspacePaths.from_root(root).data_root.joinpath("user").exists()
    err = capsys.readouterr().err
    assert "拒绝合并" in err and str(occupied) in err
    assert "未迁" in err


def test_dry_run_prints_the_whole_plan_and_moves_nothing(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """dry-run 只打印计划：两个目录都在计划里，盘上一样不动。"""
    script = _load_script()
    root = tmp_path / "proj"
    _seed_legacy_state(root)

    assert _run(script, monkeypatch, str(root)) == 0

    assert capsys.readouterr().out.count("[dry]") == 2
    for name in ("sessions", "user"):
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
