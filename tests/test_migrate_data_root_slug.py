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


def _declaration(root: Path) -> Path:
    """项目声明区 ``<root>/.heagent``：runs / cron / memory 自 2026-12-09 起落这里，不再进数据根。"""
    return WorkspacePaths.from_root(root).state_dir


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

    declaration = _declaration(root)
    assert (declaration / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "x"
    assert (declaration / "runs" / "old.json").exists()
    assert list(declaration.rglob("*.lock")) == []
    # 随项目走的三项不进数据根（2026-12-09 布局）：进了那里就是没人读的死数据
    assert not (target / "runs").exists() and not (target / "memory").exists()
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
    declaration = _declaration(root)
    _seed(declaration, "memory/MEMORY.md", "new")

    assert _run(script, monkeypatch, str(root), "--apply") == 2

    assert (declaration / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "new"
    assert (legacy / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "old"
    assert "[keep]" in capsys.readouterr().out


def test_all_historical_generations_take_part(data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """多代旧目录并存不是「拒绝」而是「都并进来」：每代独有的内容都不会丢。"""
    script = _load_script()
    root = tmp_path / "proj"
    newer, older = _roots(data_home, root)
    assert newer != older, "本判据要求 historical_project_slugs 至少两代"
    _seed(newer, "runs/new.json")
    _seed(older, "memory/MEMORY.md", "old-generation")
    declaration = _declaration(root)

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    assert (declaration / "runs" / "new.json").exists()
    assert (declaration / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "old-generation"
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


def test_runs_cron_memory_are_routed_to_the_declaration_area(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """旧数据根里的 runs / cron / memory 搬到**项目声明区**，其余照旧进数据根（2026-12-09 审查 L2）。

    2026-12-09 起这三项随项目走，数据根已不再读它们：并进数据根等于把旧数据搬到另一个没人读的位置，
    `heagent doctor` 还会把它报成残留（`doctor.legacy_runtime_state`）⇒ 一次迁移后再补一次手工搬。
    证伪方向：`_DECLARATION_BOUND` 路由拿掉 ⇒ 三项落回数据根、本用例转红。
    """
    script = _load_script()
    root = tmp_path / "proj"
    (legacy,) = _roots(data_home, root)[:1]
    for name in ("runs/a.json", "cron/jobs.json", "memory/MEMORY.md", "sessions/s.json"):
        _seed(legacy, name)
    paths = WorkspacePaths.from_root(root)

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    assert (paths.state_dir / "runs" / "a.json").exists()
    assert (paths.state_dir / "cron" / "jobs.json").exists()
    assert (paths.state_dir / "memory" / "MEMORY.md").exists()
    assert (paths.data_root / "sessions" / "s.json").exists()
    for name in ("runs", "cron", "memory"):
        assert not (paths.data_root / name).exists(), f"{name} 不该进数据根"
    assert not legacy.exists()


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

    fd = _os.open(str(held), _os.O_RDWR)
    try:
        _acquire_lock(fd, 0.0)
        assert _run(script, monkeypatch, str(root), "--apply") == 2
    finally:
        _os.close(fd)

    assert not (_declaration(root) / "memory" / "MEMORY.md").exists(), "有锁被持有 ⇒ 一条都不搬"
    assert (legacy / "memory" / "MEMORY.md").exists()
    assert held.exists(), "被持有的锁绝不能被删"
    assert "[refuse]" in capsys.readouterr().err


def test_second_generation_same_named_dirs_merge_instead_of_skip(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """多代同名顶层目录：后一代不再整块搬，往「计划终态」里逐文件并（2026-12-08 审查 H1）。

    旧行为：规划按盘上现状判「目标不存在 ⇒ 整块搬」，两代各追加一条同名目的地的整块搬；apply 时
    后一代整条放弃、不下钻 ⇒ 独有文件静默滞留旧根，conflicts==[] ⇒ 退出 0 +「已并空」假成功。
    """
    script = _load_script()
    root = tmp_path / "proj"
    newer, older = _roots(data_home, root)
    _seed(newer, "memory/MEMORY.md", "new-gen")
    _seed(older, "memory/MEMORY.md", "old")
    _seed(older, "memory/EXTRA-old.txt")
    declaration = _declaration(root)

    assert _run(script, monkeypatch, str(root), "--apply") == 2

    # 新一代赢同名文件；旧一代独有文件必须搬进来；同名冲突留在旧目录并点名。
    assert (declaration / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "new-gen"
    assert (declaration / "memory" / "EXTRA-old.txt").exists()
    assert (older / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "old"
    assert "[keep]" in capsys.readouterr().out


def test_multi_generation_unique_files_all_merge(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """多代同名顶层目录且互不撞名 ⇒ 全部并进来、退出 0，旧根真的并空（不假成功）。"""
    script = _load_script()
    root = tmp_path / "proj"
    newer, older = _roots(data_home, root)
    _seed(newer, "memory/only-new.txt")
    _seed(older, "memory/only-old.txt")
    declaration = _declaration(root)

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    assert (declaration / "memory" / "only-new.txt").exists()
    assert (declaration / "memory" / "only-old.txt").exists()
    assert not newer.exists()
    assert not older.exists()


def test_a_vanished_lock_is_reported_as_unclear_not_held(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """retire_lock 返回 False（open→lock 窗口内消失/被换掉）≠ 有主：成因文案分开（2026-12-08 审查 L2）。

    一律报成「仍被持有」会把排障引向「找持有进程」的死胡同——实际重跑即可。
    """
    script = _load_script()
    root = tmp_path / "proj"
    (legacy,) = _roots(data_home, root)[:1]
    _seed(legacy, "memory/MEMORY.md")
    _seed(legacy, "runs/gone.run.lock", "")

    def _window_race(path: Path, retire: object) -> bool:
        return False  # 模拟窗口竞态：消失或被换掉

    monkeypatch.setattr(script, "retire_lock", _window_race)

    assert _run(script, monkeypatch, str(root), "--apply") == 2

    assert "状态不明" in capsys.readouterr().err
    assert (legacy / "memory" / "MEMORY.md").exists(), "回收未过 ⇒ 一条都不搬"


@pytest.mark.skipif(sys.platform != "win32", reason="junction 是 NTFS 概念（os.path.isjunction）")
def test_target_side_junction_is_never_followed(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """目标侧同名是 NTFS junction ⇒ 与符号链接同一立场：不穿透、落 ``[keep]``。

    junction 的 ``Path.is_symlink()`` 返回 False，旧守卫（只查 is_symlink）直接穿透，把旧数据搬进
    链接目标（2026-12-08 审查 M3）。真实 junction（win32）验证，POSIX 上跳过。
    """
    import _winapi

    script = _load_script()
    root = tmp_path / "proj"
    (legacy,) = _roots(data_home, root)[:1]
    _seed(legacy, "sessions/old-session.json")
    target = WorkspacePaths.from_root(root).data_root
    outside = tmp_path / "outside" / "elsewhere"
    outside.mkdir(parents=True)
    linked = target / "sessions"
    linked.parent.mkdir(parents=True)
    _winapi.CreateJunction(str(outside), str(linked))

    assert _run(script, monkeypatch, str(root), "--apply") == 2

    assert not (outside / "old-session.json").exists(), "junction 目标绝不能被穿透"
    assert (legacy / "sessions" / "old-session.json").exists(), "冲突项原样留在旧目录"
    assert "[keep]" in capsys.readouterr().out


@pytest.mark.skipif(sys.platform != "win32", reason="junction 是 NTFS 概念（os.path.isjunction）")
def test_source_side_junction_is_skipped(
    data_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """旧数据根本身是 junction ⇒ 整目录跳过：搬它会动链接目标里的数据（数据面外）。"""
    import _winapi

    script = _load_script()
    root = tmp_path / "proj"
    legacy = _roots(data_home, root)[0]
    outside = tmp_path / "outside"
    outside.mkdir(parents=True)
    _seed(outside, "memory/MEMORY.md")
    legacy.parent.mkdir(parents=True)
    _winapi.CreateJunction(str(outside), str(legacy))

    assert _run(script, monkeypatch, str(root), "--apply") == 0

    assert not WorkspacePaths.from_root(root).data_root.exists(), "junction 源绝不能被搬"
    assert "[skip]" in capsys.readouterr().out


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
