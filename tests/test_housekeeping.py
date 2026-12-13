"""``heagent.housekeeping`` 测试 — 日志 / 会话 / 编辑快照 / 沙箱会话目录 / 已停止容器的保留期回收。

覆盖：三类各自的按天数回收与「新鲜不动」、非目标后缀不动、保留期 0 禁用、节流、
``run_housekeeping`` 的逐类隔离（一类失败不影响其余）与同步包装的短路。
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from heagent.pub.workspace import WorkspacePaths
from heagent import housekeeping as hk
from heagent.config import Settings, reset_settings
from heagent.context.session import SessionStore
from heagent.pub import persist
from heagent.tools.edits import prune_snapshots
from heagent.tools.sandbox import sandbox_sessions_root


def _age(path: Path, *, days: float) -> None:
    """把文件/目录的 mtime 往前推 ``days`` 天（prune 只看 mtime）。"""
    stamp = time.time() - days * 86_400
    os.utime(path, (stamp, stamp))


def _settings(tmp_path: Path, **overrides: int | str) -> Settings:
    """构造只走显式参数的 Settings（不经 .env），并指向 tmp 目录。"""
    reset_settings()
    values: dict[str, int | str] = {
        "log_retention_days": 14,
        "session_retention_days": 30,
        "edit_snapshot_retention_days": 7,
        "sandbox_dir_retention_days": 7,
        "prune_min_interval_seconds": 0,
        "log_dir": str(tmp_path / "logs"),
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def _make_logs(tmp_path: Path) -> tuple[Path, Path, Path]:
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    old, fresh, other = (
        log_dir / "heagent-20260101-000000.log",
        log_dir / "heagent-20260915-000000.log",
        log_dir / "keep.txt",
    )
    for path in (old, fresh, other):
        path.write_text("x", encoding="utf-8")
    _age(old, days=30)
    _age(other, days=30)
    return old, fresh, other


def _sandbox_dir(workspace: Path, run_id: str, *, age_days: float | None = None) -> Path:
    """造一个 per-run 沙箱会话目录（与 container 写入路径同源），可选把整棵树做旧。

    判活取「目录 + 直接子项」最新 mtime，故做旧必须连子项一起推——只推目录本身仍算活跃。
    """
    directory = sandbox_sessions_root(workspace) / run_id
    directory.mkdir(parents=True)
    (directory / "work.txt").write_text("x", encoding="utf-8")
    if age_days is not None:
        _age(directory, days=age_days)
        for child in directory.iterdir():
            _age(child, days=age_days)
    return directory


async def test_prune_logs_removes_old_keeps_fresh_and_other_suffixes(tmp_path: Path) -> None:
    old, fresh, other = _make_logs(tmp_path)

    assert await hk.prune_logs(tmp_path / "logs", 14) == 1

    assert not old.exists()
    assert fresh.exists()
    assert other.exists()


async def test_prune_logs_disabled_when_zero(tmp_path: Path) -> None:
    old, _fresh, _other = _make_logs(tmp_path)

    assert await hk.prune_logs(tmp_path / "logs", 0) == 0
    assert old.exists()


async def test_session_store_prune_removes_old_sessions(tmp_path: Path) -> None:
    store = SessionStore(str(tmp_path / "sessions"))
    base = tmp_path / "sessions"
    base.mkdir()
    old, fresh = base / "old-session.json", base / "fresh-session.json"
    for path in (old, fresh):
        path.write_text('{"session_id": "x", "messages": []}', encoding="utf-8")
    _age(old, days=60)

    assert await store.prune(30) == 1

    assert not old.exists()
    assert fresh.exists()


async def test_session_store_prune_disabled_when_zero(tmp_path: Path) -> None:
    store = SessionStore(str(tmp_path / "sessions"))
    base = tmp_path / "sessions"
    base.mkdir()
    old = base / "old-session.json"
    old.write_text("{}", encoding="utf-8")
    _age(old, days=999)

    assert await store.prune(0) == 0
    assert old.exists()


async def test_prune_snapshots_removes_old_run_dirs(tmp_path: Path) -> None:
    base = WorkspacePaths.from_root(tmp_path).edit_snapshots
    old_run, fresh_run = base / "run-old", base / "run-fresh"
    for directory in (old_run, fresh_run):
        directory.mkdir(parents=True)
        (directory / "file.py.bak").write_text("x", encoding="utf-8")
    _age(old_run, days=30)

    assert await prune_snapshots(7, workspace=tmp_path) == 1

    assert not old_run.exists()
    assert fresh_run.exists()


async def test_prune_snapshots_disabled_when_zero(tmp_path: Path) -> None:
    run_dir = WorkspacePaths.from_root(tmp_path).edit_snapshots / "run-old"
    run_dir.mkdir(parents=True)
    (run_dir / "x.bak").write_text("x", encoding="utf-8")
    _age(run_dir.parent, days=999)

    assert await prune_snapshots(0, workspace=tmp_path) == 0
    assert run_dir.exists()


async def test_run_housekeeping_prunes_all_four_targets(tmp_path: Path) -> None:
    conf = _settings(tmp_path)
    old_log, _fresh, _other = _make_logs(tmp_path)

    sessions = WorkspacePaths.from_root(tmp_path).sessions
    sessions.mkdir(parents=True)
    session_file = sessions / "old-session.json"
    session_file.write_text("{}", encoding="utf-8")
    _age(session_file, days=60)

    snapshot_run = WorkspacePaths.from_root(tmp_path).edit_snapshots / "run-old"
    snapshot_run.mkdir(parents=True)
    (snapshot_run / "x.bak").write_text("x", encoding="utf-8")
    _age(snapshot_run, days=30)

    orphan = _sandbox_dir(tmp_path, "crashed-run", age_days=30)

    result = await hk.run_housekeeping(settings=conf, workspace=tmp_path)

    assert result == {"logs": 1, "sessions": 1, "snapshots": 1, "sandboxes": 1, "containers": 0}
    assert not old_log.exists()
    assert not session_file.exists()
    assert not snapshot_run.exists()
    assert not orphan.exists()
    # 节流标记落运行态数据根：既不在仓库根留未跟踪文件（logs/ 的父目录即仓库根），也不写回项目树。
    data_root = WorkspacePaths.from_root(tmp_path).data_root
    assert not (tmp_path / ".logs.prune-stamp").exists()
    assert not (tmp_path / ".heagent" / ".logs.prune-stamp").exists()
    assert not (tmp_path / ".heagent" / ".sandboxes.prune-stamp").exists()
    assert (data_root / ".logs.prune-stamp").exists()
    assert (data_root / ".sandboxes.prune-stamp").exists()


async def test_run_housekeeping_is_throttled_across_calls(tmp_path: Path) -> None:
    """节流共享 ``PRUNE_MIN_INTERVAL_SECONDS``：间隔内第二次调用不再清理。"""
    conf = _settings(tmp_path, prune_min_interval_seconds=3600)
    sessions = WorkspacePaths.from_root(tmp_path).sessions
    sessions.mkdir(parents=True)
    old_session = sessions / "old-session.json"
    old_session.write_text("{}", encoding="utf-8")
    _age(old_session, days=60)

    assert (await hk.run_housekeeping(settings=conf, workspace=tmp_path))["sessions"] == 1

    another = sessions / "another-old.json"
    another.write_text("{}", encoding="utf-8")
    _age(another, days=60)

    assert (await hk.run_housekeeping(settings=conf, workspace=tmp_path))["sessions"] == 0  # 被节流
    assert another.exists()


async def test_run_housekeeping_isolates_target_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """一类清理抛错不影响其余，也不上抛（best-effort）。"""
    conf = _settings(tmp_path)
    sessions = WorkspacePaths.from_root(tmp_path).sessions
    sessions.mkdir(parents=True)
    old_session = sessions / "old-session.json"
    old_session.write_text("{}", encoding="utf-8")
    _age(old_session, days=60)

    async def _boom(*_args: object, **_kwargs: object) -> int:
        raise OSError("log dir gone")

    monkeypatch.setattr(hk, "prune_logs", _boom)

    with caplog.at_level(logging.WARNING, logger="heagent.housekeeping"):
        result = await hk.run_housekeeping(settings=conf, workspace=tmp_path)

    assert result["logs"] == 0
    assert result["sessions"] == 1  # 其余照常
    assert any("log retention cleanup failed" in record.message for record in caplog.records)


def test_sync_wrapper_short_circuits_when_all_disabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """四类保留期全 0（测试环境）时不进事件循环——避免无谓的 asyncio.run。"""
    conf = _settings(
        tmp_path,
        log_retention_days=0,
        session_retention_days=0,
        edit_snapshot_retention_days=0,
        sandbox_dir_retention_days=0,
    )
    called = False

    async def _spy(**_kwargs: object) -> dict[str, int]:
        nonlocal called
        called = True
        return {}

    monkeypatch.setattr("heagent.housekeeping.run_housekeeping", _spy)

    assert hk.prune_runtime_artifacts_sync(conf) == {
        "logs": 0,
        "sessions": 0,
        "snapshots": 0,
        "sandboxes": 0,
        "containers": 0,
    }
    assert called is False


async def test_prune_runtime_artifacts_sync_event_loop_fallback_shape(tmp_path: Path) -> None:
    """同步包装在**真**事件循环内调用：返回与正常路径同形（5 键），且不留下「never awaited」告警。

    在真循环里跑而不是伪造 ``asyncio.run`` 抛错：判循环走 ``get_running_loop``，先判后建协程；
    伪造异常那条路会先构造出协程再失败，反而制造 ``RuntimeWarning``（旧实现的噪声来源）。
    """
    import warnings

    conf = _settings(
        tmp_path,
        log_retention_days=1,
        session_retention_days=0,
        edit_snapshot_retention_days=0,
        sandbox_dir_retention_days=0,
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = hk.prune_runtime_artifacts_sync(conf)

    assert result == {"logs": 0, "sessions": 0, "snapshots": 0, "sandboxes": 0, "containers": 0}
    assert [str(item.message) for item in caught if issubclass(item.category, RuntimeWarning)] == []


async def test_zero_retention_inside_a_loop_skips_the_container_sweep(tmp_path: Path) -> None:
    """四类保留期全 0 且已在循环内：容器清扫也不跑（否则 ``asyncio.run`` 会在运行中的循环里抛错）。"""
    conf = _settings(
        tmp_path,
        log_retention_days=0,
        session_retention_days=0,
        edit_snapshot_retention_days=0,
        sandbox_dir_retention_days=0,
    )

    assert hk.prune_runtime_artifacts_sync(conf) == {
        "logs": 0,
        "sessions": 0,
        "snapshots": 0,
        "sandboxes": 0,
        "containers": 0,
    }


# ── 已停止容器的回收（孤儿容器带着写挂载滞留）─────


class _FakeDockerCli:
    """``subprocess`` 替身：按 argv 的第二个 token（``ps``/``rm``）分派预置结果。

    ``prune_exited_sandbox_containers`` 经 ``asyncio.to_thread(subprocess.run, argv, ...)``
    调用，故替身只需实现 ``run`` 与两个异常类型。
    """

    TimeoutExpired = subprocess.TimeoutExpired

    def __init__(self, *, ps: object = None, rm: object = None) -> None:
        self.calls: list[list[str]] = []
        self._ps = ps
        self._rm = rm

    def run(self, argv, **_kwargs):  # noqa: ANN001, ANN003
        self.calls.append(list(argv))
        result = self._ps if argv[1] == "ps" else self._rm
        if isinstance(result, BaseException):
            raise result
        return result


def _cp(argv, returncode: int = 0, stdout: str = ""):  # noqa: ANN001, ANN202
    return subprocess.CompletedProcess(argv, returncode, stdout=stdout, stderr="")


async def test_prune_exited_containers_removes_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    """列出的已停止 ``heagent-*`` 容器逐个 ``rm``，返回删除数。"""
    fake = _FakeDockerCli(ps=_cp([], stdout="abc123\ndef456\n"), rm=_cp([]))
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(hk, "subprocess", fake)

    assert await hk.prune_exited_sandbox_containers() == 2
    rms = [c for c in fake.calls if c[1] == "rm"]
    assert [c[-1] for c in rms] == ["abc123", "def456"]
    # 只清**已停止**：过滤条件必须带 status=exited，运行中的活命令不可区分须一律不碰。
    ps = next(c for c in fake.calls if c[1] == "ps")
    assert "status=exited" in ps


async def test_prune_exited_containers_skips_without_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """容器后端缺席（docker 不在 PATH）静默跳过——不制造噪音，也不报错。"""
    fake = _FakeDockerCli(ps=_cp([], stdout="abc123\n"), rm=_cp([]))
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(hk, "subprocess", fake)

    assert await hk.prune_exited_sandbox_containers() == 0
    assert fake.calls == []


async def test_prune_exited_containers_survives_ps_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """``docker ps`` 失败（daemon 挂死/超时）返回 0，不上抛——best-effort 不阻断启动。"""
    fake = _FakeDockerCli(ps=OSError("daemon gone"), rm=_cp([]))
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(hk, "subprocess", fake)

    assert await hk.prune_exited_sandbox_containers() == 0


async def test_prune_exited_containers_counts_only_successful_rm(  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """单条 ``rm`` 失败只记 warning 并留待下次，不影响其余条目，也不虚增返回计数。"""
    removed: list[str] = []

    class _Partial(_FakeDockerCli):
        def run(self, argv, **_kwargs):
            self.calls.append(list(argv))
            if argv[1] == "ps":
                return _cp(argv, stdout="ok1\nlocked\n")
            if argv[-1] == "locked":
                raise OSError("device busy")
            removed.append(argv[-1])
            return _cp(argv)

    fake = _Partial()
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(hk, "subprocess", fake)

    with caplog.at_level(logging.WARNING, logger="heagent.housekeeping"):
        assert await hk.prune_exited_sandbox_containers() == 1
    assert removed == ["ok1"]
    assert any("left for next startup" in r.message for r in caplog.records)


async def test_run_housekeeping_isolates_container_sweep_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """容器清扫抛错不拖垮其余四类，也不上抛（与既有逐类隔离同型）。"""
    conf = _settings(tmp_path)

    async def _boom() -> int:
        raise OSError("docker exploded")

    monkeypatch.setattr(hk, "prune_exited_sandbox_containers", _boom)

    with caplog.at_level(logging.WARNING, logger="heagent.housekeeping"):
        result = await hk.run_housekeeping(settings=conf, workspace=tmp_path)

    assert result["containers"] == 0
    assert any("container sweep failed" in r.message for r in caplog.records)


def test_sync_wrapper_still_sweeps_when_retention_all_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """四类保留期全 0 时**仍然**扫一次容器（容器清扫不依赖保留期），且不进 run_housekeeping。"""
    conf = _settings(
        tmp_path,
        log_retention_days=0,
        session_retention_days=0,
        edit_snapshot_retention_days=0,
        sandbox_dir_retention_days=0,
    )
    # 上面的短路用例把 prune_exited_sandbox_containers 留在原实现（which("docker")=None → 0）；
    # 这里替换成真返回 3，证明确实走到了清扫而不是被一概短路掉。
    removed: list[bool] = []

    async def _sweep() -> int:
        removed.append(True)
        return 3

    monkeypatch.setattr(hk, "prune_exited_sandbox_containers", _sweep)

    result = hk.prune_runtime_artifacts_sync(conf)

    assert removed == [True]
    assert result["containers"] == 3
    assert result["logs"] == 0


# ── 沙箱会话目录回收（崩溃 run 的孤儿目录）────────────────────


async def test_prune_sandbox_dirs_removes_stale_keeps_active_and_fresh(tmp_path: Path) -> None:
    """孤儿删除；正在跑的 run（子项刚被写）与新建目录保留。

    判活依据是「目录 + 直接子项」最新 mtime：目录本身很旧但子项新鲜 = 仍在被使用。
    """
    orphan = _sandbox_dir(tmp_path, "crashed-run", age_days=30)
    active = _sandbox_dir(tmp_path, "running-run")
    _age(active, days=30)  # 目录自身做旧，子项保持新鲜 → 视为活跃
    fresh = _sandbox_dir(tmp_path, "fresh-run")

    assert await hk.prune_sandbox_dirs(tmp_path, 7) == 1

    assert not orphan.exists()
    assert active.exists()
    assert fresh.exists()


async def test_prune_sandbox_dirs_disabled_when_zero(tmp_path: Path) -> None:
    orphan = _sandbox_dir(tmp_path, "crashed-run", age_days=999)

    assert await hk.prune_sandbox_dirs(tmp_path, 0) == 0
    assert orphan.exists()


async def test_prune_sandbox_dirs_skips_malformed_entries(tmp_path: Path) -> None:
    """散落文件（非目录形态）不动——回收方只清理自己创建的目录形态。"""
    base = sandbox_sessions_root(tmp_path)
    base.mkdir(parents=True)
    stray = base / "stray.tmp"
    stray.write_text("x", encoding="utf-8")
    _age(stray, days=30)

    assert await hk.prune_sandbox_dirs(tmp_path, 7) == 0

    assert stray.exists()


async def test_prune_sandbox_dirs_never_follows_symlinks(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """符号链接不删也不穿透（链接目标一字不动）。"""
    base = sandbox_sessions_root(tmp_path)
    base.mkdir(parents=True)
    target = tmp_path / "outside"
    target.mkdir()
    keep = target / "important.txt"
    keep.write_text("keep", encoding="utf-8")
    link = base / "linked-run"
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):  # pragma: no cover - 平台/权限不允许建链接
        pytest.skip("symlink creation not permitted on this platform")

    with caplog.at_level(logging.WARNING, logger="heagent.housekeeping"):
        assert await hk.prune_sandbox_dirs(tmp_path, 7) == 0

    assert link.exists()
    assert keep.exists()  # 绝不穿透链接删目标
    assert any("symlink or junction" in record.message for record in caplog.records)


async def test_prune_sandbox_dirs_is_bounded_per_pass(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """单趟删除数受 ``max_per_pass`` 限制，截断时记 warning（可观测，其余留待后续启动）。"""
    orphans = [_sandbox_dir(tmp_path, f"crashed-{i}", age_days=30) for i in range(3)]

    with caplog.at_level(logging.WARNING, logger="heagent.housekeeping"):
        assert await hk.prune_sandbox_dirs(tmp_path, 7, max_per_pass=2) == 2

    assert sum(1 for path in orphans if path.exists()) == 1
    assert any("per-pass cap" in record.message for record in caplog.records)


def test_sandbox_dir_activity_refuses_symlinked_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """符号链接判定分支（平台不允许建链接时也能覆盖）：不透明、判为不可回收。"""
    directory = _sandbox_dir(tmp_path, "run-x", age_days=30)
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "run-x")

    with caplog.at_level(logging.WARNING, logger="heagent.housekeeping"):
        newest, reclaimable = hk._sandbox_dir_activity(directory)

    assert newest == 0.0
    assert reclaimable is False
    assert any("symlink or junction" in record.message for record in caplog.records)


def test_real_windows_junction_is_refused_by_housekeeping_and_sandbox(tmp_path: Path) -> None:
    """Windows 真实 NTFS junction（无需管理员权限）：``is_symlink()`` 为 False，统一原语与防线必拒。"""
    import subprocess
    import sys

    if sys.platform != "win32":
        pytest.skip("NTFS junction 仅在 Windows 上存在")

    from heagent.pub.persist import is_link_or_junction
    from heagent.tools.sandbox.session import sandbox_session_dir

    outside = tmp_path / "outside-precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("do not touch", encoding="utf-8")

    sandboxes = tmp_path / "sandboxes"
    sandboxes.mkdir()
    junction = sandboxes / "run-junc"
    proc = subprocess.run(  # noqa: S603 - 固定 cmd mklink /J 建测试用 NTFS junction
        ["cmd", "/c", "mklink", "/J", str(junction), str(outside)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, f"mklink /J failed: {proc.stdout} {proc.stderr}"
    try:
        # 复现旧缺陷前提：标准库 Path.is_symlink() 对真实 NTFS junction 返回 False
        assert junction.is_symlink() is False
        assert is_link_or_junction(junction) is True
        # housekeeping 拒绝回收 junction（不穿透删外部目录）
        newest, reclaimable = hk._sandbox_dir_activity(junction)
        assert (newest, reclaimable) == (0.0, False)
        # sandbox_session_dir 拒绝在 junction 上锚定会话目录
        with pytest.raises(ValueError, match="symlink or junction"):
            sandbox_session_dir("run-junc", base=sandboxes)
        assert (outside / "keep.txt").read_text(encoding="utf-8") == "do not touch"
    finally:
        # 仅删除 junction 入口本身，绝不 rmtree 目标内容
        junction.rmdir()


async def test_prune_sandbox_dirs_reports_failure_and_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """删除失败（被占用 / 权限）只记 warning 并留待下次启动，不影响其余目录。"""
    locked = _sandbox_dir(tmp_path, "run-locked", age_days=30)
    removable = _sandbox_dir(tmp_path, "run-free", age_days=30)

    class _FlakyShutil:
        """只让 ``run-locked`` 的 rmtree 失败，其余委托真实现。"""

        def __init__(self, real: Any) -> None:
            self._real = real

        def rmtree(self, path: Any, **kwargs: Any) -> None:
            if Path(path).name == "run-locked":
                raise OSError("device or resource busy")
            self._real.rmtree(path, **kwargs)

    monkeypatch.setattr(persist, "shutil", _FlakyShutil(shutil))

    with caplog.at_level(logging.WARNING, logger="heagent.housekeeping"):
        assert await hk.prune_sandbox_dirs(tmp_path, 7) == 1

    assert locked.exists()
    assert not removable.exists()
    assert any("could not be removed" in record.message for record in caplog.records)


async def test_prune_sandbox_dirs_is_throttled(tmp_path: Path) -> None:
    """节流：间隔内的第二次调用不再扫描 / 删除（自己的标记文件，独立于其他类别）。"""
    _sandbox_dir(tmp_path, "crashed-run", age_days=30)

    assert await hk.prune_sandbox_dirs(tmp_path, 7, min_interval_seconds=3600) == 1

    another = _sandbox_dir(tmp_path, "crashed-run-2", age_days=30)
    assert await hk.prune_sandbox_dirs(tmp_path, 7, min_interval_seconds=3600) == 0
    assert another.exists()


def test_best_effort_wrapper_forwards_the_workspace_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``prune_runtime_artifacts_best_effort(workspace=…)`` 必须把 ``workspace`` 交给同步包装。

    收了参数不转发 = 静默按别的根做清理。
    """
    seen: dict[str, Path | None] = {}

    def _record(
        settings: Settings | None, *, workspace: Path | None = None, log_dir: Path | None = None
    ) -> dict[str, int]:
        seen["workspace"] = workspace
        return {}

    monkeypatch.setattr(hk, "prune_runtime_artifacts_sync", _record)

    hk.prune_runtime_artifacts_best_effort(_settings(tmp_path), workspace=tmp_path)

    assert seen["workspace"] == tmp_path
