"""Shell 与文件、Git 工具共享运行级项目目录。"""

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from heagent.tools.builtins.file import file_read, file_write
from heagent.tools.builtins.git import git_log
from heagent.tools.builtins.shell import shell
from heagent.tools.path_safety import bind_workspace_root
from heagent.tools.sandbox import (
    DockerRunner,
    FirejailBackend,
    PassthroughRunner,
    SandboxSession,
    WinJobBackend,
    bind_command_runner,
    bind_sandbox_session,
    bind_sandbox_workspace,
    docker,
    firejail,
)
from heagent.tools.sandbox.process import sandbox_launch_workspace

_READ = "type" if os.name == "nt" else "cat"
_PWD = "cd" if os.name == "nt" else "pwd"


def _repository(root: Path) -> str:
    root.mkdir()
    (root / "marker").write_text(root.name + "\n", encoding="utf-8")

    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=root, encoding="utf-8").strip()  # noqa: S603 - 参数均由测试构造

    git("init", "-q")
    git("add", "marker")
    git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", root.name)
    return git("rev-parse", "HEAD")


async def test_concurrent_projects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a, b, service = (tmp_path / name for name in "ABC")
    heads = {root: _repository(root) for root in (a, b, service)}
    assert len(set(heads.values())) == 3
    monkeypatch.chdir(service)
    monkeypatch.setattr(os, "chdir", Mock(side_effect=AssertionError("不得修改服务工作目录")))
    runner = PassthroughRunner()

    async def run(root: Path) -> None:
        with bind_workspace_root(root), bind_command_runner(runner):
            await asyncio.sleep(0)
            await file_write(f"in-{root.name}", f"written-{root.name}\n")
            assert (await shell(f"{_READ} in-{root.name}")).splitlines() == [
                "exit_code=0",
                "stdout:",
                f"written-{root.name}",
            ]
            output = await shell(f"{_READ} marker > out-{root.name} && {_PWD} && git rev-parse HEAD && {_READ} marker")
            assert Path.cwd() == service
            status, label, directory, head, marker = output.splitlines()
            assert (status, label) == ("exit_code=0", "stdout:")
            assert Path(directory) == root
            assert head == heads[root]
            short, subject = (await git_log(max_count=1)).strip().split()
            assert head.startswith(short)
            assert marker == subject == root.name == (await file_read("marker")).strip()
            assert (await file_read(f"out-{root.name}")).strip() == marker

    await asyncio.gather(run(a), run(b))
    assert Path.cwd() == service
    for root in (a, b, service):
        for prefix in ("in", "out"):
            assert list(root.glob(f"{prefix}-*")) == ([] if root == service else [root / f"{prefix}-{root.name}"])


@pytest.mark.parametrize("replace_with_file", [False, True])
async def test_invalid_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace_with_file: bool) -> None:
    service, project = tmp_path / "service", tmp_path / "project"
    service.mkdir()
    project.mkdir()
    monkeypatch.chdir(service)
    runner = PassthroughRunner()
    with bind_workspace_root(project):
        project.rmdir()
        if replace_with_file:
            project.touch()
        with pytest.raises(OSError):
            await runner.run("echo wrong > unexpected", timeout=5)
    assert not list(tmp_path.rglob("unexpected"))
    assert Path.cwd() == service


async def test_passthrough_session_with_invalid_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, workspace = tmp_path / "project", tmp_path / "session"
    project.mkdir()
    workspace.mkdir()
    monkeypatch.chdir(tmp_path)
    with bind_workspace_root(project), bind_sandbox_workspace(workspace):
        project.rmdir()
        result = await PassthroughRunner().run(_PWD, timeout=5)
    status, label, directory = result.splitlines()
    assert (status, label) == ("exit_code=0", "stdout:")
    assert Path(directory) == workspace


@pytest.mark.skipif(sys.platform != "linux", reason="WinJob falls back to sh on Linux")
async def test_winjob_unavailable_session(tmp_path: Path) -> None:
    runner = WinJobBackend()
    assert not runner.available
    session = SandboxSession(tmp_path, runner=runner)
    result = await session.run("echo fallback", timeout=5)
    assert result.rstrip().splitlines() == ["exit_code=0", "stdout:", "fallback"]
    assert session.cwd == tmp_path


@pytest.mark.skipif(os.name == "nt", reason="Requires a POSIX host shell")
async def test_docker_unavailable_persistent_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service, project, workspace = (tmp_path / name for name in ("service", "project", "session"))
    nested = workspace / "nested"
    service.mkdir()
    project.mkdir()
    nested.mkdir(parents=True)
    monkeypatch.chdir(service)
    probe = Mock(return_value=docker._PROBE_UNAVAILABLE)
    monkeypatch.setattr(docker, "_probe_daemon_reason", probe)
    runner = DockerRunner(workspace=project)
    session = SandboxSession(workspace, runner=runner)
    with bind_workspace_root(project), bind_sandbox_workspace(workspace), bind_sandbox_session(session):
        await shell("cd nested")
        assert session.cwd == nested
        result = await shell("echo saved > result")
    assert result.startswith("exit_code=0")
    assert (nested / "result").read_text(encoding="utf-8").strip() == "saved"
    assert not (project / "result").exists()
    assert not (service / "result").exists()
    probe.assert_called_once()


async def test_firejail_unavailable_runs_in_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(tmp_path)
    runner = FirejailBackend(firejail_path=str(tmp_path / "missing-firejail"), workspace_root=str(tmp_path))
    assert not runner.available
    with bind_workspace_root(project):
        result = await runner.run("echo project > location", timeout=5)
    assert result.strip() == "exit_code=0"
    assert (project / "location").read_text(encoding="utf-8").strip() == "project"
    assert not (tmp_path / "location").exists()
    assert Path.cwd() == tmp_path


async def test_persistent_session_isolated_across_projects(tmp_path: Path) -> None:
    a, b, workspace = (tmp_path / name for name in ("A", "B", "session"))
    for root in (a, b, workspace):
        root.mkdir()
        (root / "marker").write_text(root.name + "\n", encoding="utf-8")
    nested = workspace / "nested"
    nested.mkdir()
    session = SandboxSession(workspace, runner=PassthroughRunner())
    with bind_sandbox_session(session), bind_sandbox_workspace(workspace):
        with bind_workspace_root(a):
            assert (await shell(f"{_READ} marker")).rstrip().splitlines() == ["exit_code=0", "stdout:", "session"]
            await shell("cd nested")
            assert session.cwd == nested
        with bind_workspace_root(b):
            await shell("echo saved > result")
            assert (nested / "result").read_text(encoding="utf-8").strip() == "saved"
            await session.close(keep=False)
    assert not workspace.exists()
    for root in (a, b):
        assert list(root.iterdir()) == [root / "marker"]
        assert (root / "marker").read_text(encoding="utf-8") == root.name + "\n"


def test_sandbox_launch_workspace_priority(tmp_path: Path) -> None:
    project, session = tmp_path / "project", tmp_path / "session"
    project.mkdir()
    session.mkdir()
    assert sandbox_launch_workspace() is None
    with bind_workspace_root(project):
        assert sandbox_launch_workspace() == project
        with bind_sandbox_workspace(session):
            assert sandbox_launch_workspace() == session
        assert sandbox_launch_workspace() == project
    assert sandbox_launch_workspace() is None


@pytest.mark.parametrize("replace_with_file", [False, True])
def test_sandbox_launch_rejects_invalid_project(tmp_path: Path, replace_with_file: bool) -> None:
    project = tmp_path / "project"
    project.mkdir()
    with bind_workspace_root(project):
        project.rmdir()
        if replace_with_file:
            project.touch()
        with pytest.raises(NotADirectoryError):
            sandbox_launch_workspace()


@pytest.mark.parametrize("replace_with_file", [False, True])
async def test_sandbox_launch_rejects_invalid_session(tmp_path: Path, replace_with_file: bool) -> None:
    project, session = tmp_path / "project", tmp_path / "session"
    project.mkdir()
    session.mkdir()
    with bind_workspace_root(project), bind_sandbox_workspace(session):
        session.rmdir()
        if replace_with_file:
            session.touch()
        with pytest.raises(NotADirectoryError):
            sandbox_launch_workspace()
        with pytest.raises(NotADirectoryError):
            await PassthroughRunner().run("echo wrong > unexpected", timeout=5)
    assert not list(project.iterdir())


def test_valid_session_shadows_invalid_project(tmp_path: Path) -> None:
    project, session = tmp_path / "project", tmp_path / "session"
    project.mkdir()
    session.mkdir()
    with bind_workspace_root(project), bind_sandbox_workspace(session):
        project.rmdir()
        assert sandbox_launch_workspace() == session


async def test_native_workspace_argv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, session = tmp_path / "bound project", tmp_path / "session"
    project.mkdir()
    session.mkdir()
    executable = str(tmp_path / "firejail")
    with monkeypatch.context() as patch:
        patch.setattr(firejail.shutil, "which", lambda _: executable)
        jail = FirejailBackend(workspace_root=str(tmp_path))
    execute = AsyncMock(return_value="exit_code=0")
    monkeypatch.setattr(firejail, "_run_subprocess_exec", execute)
    container = DockerRunner(workspace=tmp_path)
    monkeypatch.setattr(docker, "_probe_daemon_reason", lambda _: docker._PROBE_OK)
    spawn = Mock()
    spawn.return_value.communicate.return_value = (b"", b"")
    spawn.return_value.returncode = 0
    monkeypatch.setattr(docker, "_docker_spawn", spawn)

    async def check(expected: Path, jail_command: str) -> None:
        await jail.run("pwd", timeout=5)
        execute.assert_awaited_with([executable, f"--private={expected}", "--", "sh", "-c", jail_command], timeout=5)
        await container.run("pwd", timeout=5)
        argv = spawn.call_args.args[0]
        mount = argv.index("-v")
        assert argv[mount : mount + 4] == ["-v", f"{expected.as_posix()}:/workspace", "-w", "/workspace"]
        assert argv[-3:] == ["sh", "-c", "pwd"]

    with bind_workspace_root(project):
        await check(project, 'cd "$HOME" || exit 1\npwd')
        with bind_sandbox_workspace(session):
            await check(session, "pwd")
    await check(tmp_path, "pwd")
