"""``scripts/migrate_data_root_slug.py`` 的判据：并集合并（同名目录逐文件、同名文件不覆盖）、幂等、锁不留。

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


def _roots(home: Path, root: Path) -> tuple[Path, ...]:
    """本工作区的历史代数据根（新→旧）。"""
    return tuple(home / "projects" / slug for slug in historical_project_slugs(root))


def _seed(path: Path, name: str, text: str = "x") -> None:
    target = path / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def _run(script: ModuleType, monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["migrate_data_root_slug.py", *argv])
    return int(script.main())


def test_apply_merges_everything_and_drops_locks(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """单代旧目录整块并进来；锁文件不是数据（清掉），旧目录搬空后消失。"""
    script = _load_script()
    root = tmp_path / "proj"
    (legacy,) = _roots(data_home, root)[:1]
    _seed(legacy, "memory/MEMORY.md")
    _seed(legacy, "runs/old.json")
    _seed(legacy, "runs/old.run.lock", "")
    target = WorkspacePaths.from_root(root).data_root

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    assert (target / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "x"
    assert (target / "runs" / "old.json").exists()
    assert list(target.rglob("*.lock")) == []
    assert not legacy.exists()


def test_same_name_directories_are_unioned_file_by_file(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """两边都有 ``sessions/`` ⇒ 逐文件并集：新目录已有的不动，旧目录独有的搬进来。"""
    script = _load_script()
    root = tmp_path / "proj"
    (legacy,) = _roots(data_home, root)[:1]
    _seed(legacy, "sessions/old-session.json")
    target = WorkspacePaths.from_root(root).data_root
    _seed(target, "sessions/live-session.json")

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    names = {path.name for path in (target / "sessions").iterdir()}
    assert names == {"live-session.json", "old-session.json"}


def test_same_name_files_are_never_overwritten(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``memory/MEMORY.md`` 两边都有 ⇒ 不覆盖、报 ``[keep]``、返回 2；两边的文件都还在。"""
    script = _load_script()
    root = tmp_path / "proj"
    (legacy,) = _roots(data_home, root)[:1]
    _seed(legacy, "memory/MEMORY.md", "old")
    target = WorkspacePaths.from_root(root).data_root
    _seed(target, "memory/MEMORY.md", "new")

    assert _run(script, monkeypatch, str(root), "--apply") == 2

    assert (target / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "new"
    assert (legacy / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "old"
    assert "[keep]" in capsys.readouterr().out


def test_all_historical_generations_take_part(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """多代旧目录并存不是「拒绝」而是「都并进来」：每代独有的内容都不会丢。"""
    script = _load_script()
    root = tmp_path / "proj"
    newer, older = _roots(data_home, root)
    assert newer != older, "本判据要求 historical_project_slugs 至少两代"
    _seed(newer, "runs/new.json")
    _seed(older, "memory/MEMORY.md", "old-generation")
    target = WorkspacePaths.from_root(root).data_root

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    assert (target / "runs" / "new.json").exists()
    assert (target / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "old-generation"
    assert not newer.exists()
    assert not older.exists()


def test_dry_run_moves_nothing(data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = _load_script()
    root = tmp_path / "proj"
    (legacy,) = _roots(data_home, root)[:1]
    _seed(legacy, "memory/MEMORY.md")

    assert _run(script, monkeypatch, str(root)) == 0

    assert (legacy / "memory" / "MEMORY.md").exists()
    assert not WorkspacePaths.from_root(root).data_root.exists()


def test_repeat_run_is_idempotent(data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """幂等：搬完再跑一遍没有可搬项，也不报错。"""
    script = _load_script()
    root = tmp_path / "proj"
    (legacy,) = _roots(data_home, root)[:1]
    _seed(legacy, "cron/jobs.json")

    assert _run(script, monkeypatch, str(root), "--apply") == 0
    assert _run(script, monkeypatch, str(root), "--apply") == 0


def test_no_legacy_root_is_a_no_op(data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = _load_script()
    root = tmp_path / "proj"

    assert _run(script, monkeypatch, str(root), "--apply") == 0


def test_a_held_lock_refuses_the_whole_batch(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """旧数据根里还有**被持有**的锁 ⇒ 整批不搬（退出码 2）。

    回收锁文件必须先证无人持有（``persist.retire_lock`` 的唯一合法形态）：直接 unlink 会让「持有者锁着
    旧 inode」与「下一个执行者拿到同路径新文件」同时成立，互斥当场失效。搬走一个还有进程在写的目录更糟
    ——数据分裂。所以「有锁被持有」必须是**拒绝**而不是「跳过那把锁继续搬」。
    """
    import os as _os

    from heagent.pub.persist import _acquire_lock

    script = _load_script()
    root = tmp_path / "proj"
    (legacy,) = _roots(data_home, root)[:1]
    _seed(legacy, "memory/MEMORY.md")
    held = legacy / "runs" / "live.run.lock"
    held.parent.mkdir(parents=True, exist_ok=True)
    held.write_bytes(b"\n")
    target = WorkspacePaths.from_root(root).data_root

    fd = _os.open(str(held), _os.O_RDWR)
    try:
        _acquire_lock(fd, 0.0)
        assert _run(script, monkeypatch, str(root), "--apply") == 2
    finally:
        _os.close(fd)

    assert not (target / "memory" / "MEMORY.md").exists(), "有锁被持有 ⇒ 一条都不搬"
    assert (legacy / "memory" / "MEMORY.md").exists()
    assert held.exists(), "被持有的锁绝不能被删"
    assert "[refuse]" in capsys.readouterr().err


def test_target_side_symlink_is_never_followed(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """目标侧同名是符号链接目录 ⇒ 不往里递归，落 ``[keep]``（与 ``_prune_empty`` 同一立场）。

    穿透会把旧数据搬进**链接目标**，而目标不在本项目的数据面里。本机无法创建真实符号链接
    （WinError 1314），故用 ``Path.is_symlink`` 桩把判据钉在**代码动作**上，而不是依赖平台能力。
    """
    from pathlib import Path as _Path

    script = _load_script()
    root = tmp_path / "proj"
    (legacy,) = _roots(data_home, root)[:1]
    _seed(legacy, "sessions/old-session.json")
    target = WorkspacePaths.from_root(root).data_root
    linked = target / "sessions"
    linked.mkdir(parents=True)  # 真目录 + 桩出来的「链接身份」：判据只看代码有没有跟随
    real_is_symlink = _Path.is_symlink

    def fake_is_symlink(self: _Path) -> bool:
        if self == linked:
            return True
        return real_is_symlink(self)

    monkeypatch.setattr(_Path, "is_symlink", fake_is_symlink)

    assert _run(script, monkeypatch, str(root), "--apply") == 2

    assert not (linked / "old-session.json").exists(), "目标侧链接目录绝不能被穿透"
    assert (legacy / "sessions" / "old-session.json").exists(), "冲突项原样留在旧目录"
    assert "[keep]" in capsys.readouterr().out
