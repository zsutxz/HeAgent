"""Shell 与文件、Git 工具共享运行级项目目录。"""

import asyncio
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from heagent.pub.roles import RoleSpec
from heagent.tools.builtins.file import file_read, file_write
from heagent.tools.builtins.git import git_log
from heagent.tools.builtins.shell import shell
from heagent.tools.builtins.subagent import SubTaskOutcome, bind_subagent_tools, task_delegate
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


def _plant_same_named_decoys(*roots: Path) -> None:
    for root in roots:
        (root / "nested").mkdir()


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
        with pytest.raises(NotADirectoryError):
            await PassthroughRunner().run("echo wrong > unexpected", timeout=5)
    assert not list(tmp_path.rglob("unexpected"))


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
        session._docker_cwd = "/workspace/missing"
        result = await shell("echo saved > result")
    assert result.startswith("exit_code=0")
    assert (nested / "result").read_text(encoding="utf-8").strip() == "saved"
    assert not (project / "result").exists()
    assert not (service / "result").exists()
    probe.assert_called_once()


@pytest.mark.skipif(os.name == "nt", reason="POSIX HOME and symlinks")
@pytest.mark.parametrize("backend", ["docker", "firejail"])
@pytest.mark.parametrize("invalid", ["deleted", "file", "symlink", "outside", "parent"])
async def test_native_session_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, invalid: str) -> None:
    project, workspace, home = (tmp_path / name for name in ("project", "session", "home"))
    for root in (project, workspace, home):
        root.mkdir()
    nested = workspace / "nested"
    nested.mkdir()
    monkeypatch.setenv("HOME", str(home))
    if backend == "docker":
        runner = DockerRunner(workspace=project)
        monkeypatch.setattr(runner, "is_available", AsyncMock(return_value=True))
        mount = "/workspace"
    else:
        monkeypatch.setattr(firejail.shutil, "which", lambda _: str(tmp_path / "firejail"))
        runner = FirejailBackend(workspace_root=str(project))
        assert runner.available
        mount = str(home)
    run = AsyncMock(return_value=f"exit_code=0\nHEAGENT_CWD\n{mount}/nested")
    monkeypatch.setattr(runner, "run", run)
    session = SandboxSession(workspace, runner=runner)
    with bind_workspace_root(project), bind_sandbox_workspace(workspace), bind_sandbox_session(session):
        await shell("cd nested")
        if invalid == "outside":
            outside = "/workspace-other" if backend == "docker" else str(project)
            run.return_value = f"exit_code=0\nHEAGENT_CWD\n{outside}"
        elif invalid == "parent":
            run.return_value = f"exit_code=0\nHEAGENT_CWD\n{mount}/../project"
        assert await shell("pwd") == "exit_code=0"
        assert run.await_args.args[0].startswith(f'cd "{mount}/nested"')
        run.reset_mock()
        if invalid in {"deleted", "file", "symlink"}:
            _plant_same_named_decoys(home, project)
            nested.rmdir()
            if invalid == "file":
                nested.touch()
            elif invalid == "symlink":
                nested.symlink_to(project, target_is_directory=True)
        error = NotADirectoryError if invalid in {"deleted", "file"} else ValueError
        with pytest.raises(error):
            await shell("echo wrong > unexpected")
        run.assert_not_awaited()


async def test_unbound_docker_session_keeps_container_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runner = DockerRunner(workspace=tmp_path)
    monkeypatch.setattr(runner, "is_available", AsyncMock(return_value=True))
    run = AsyncMock(return_value="exit_code=0")
    monkeypatch.setattr(runner, "run", run)
    session = SandboxSession(tmp_path, runner=runner)
    session._docker_cwd = "/usr"
    with bind_sandbox_session(session):
        assert await shell("pwd") == "exit_code=0"
    assert run.await_args.args[0].startswith('cd "/usr"')


@pytest.mark.skipif(os.name == "nt", reason="Requires a POSIX host shell")
@pytest.mark.parametrize("available", [True, False])
async def test_firejail_persistent_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, available: bool) -> None:
    service, project, workspace, home = (tmp_path / name for name in ("service", "project", "session", "private home"))
    service.mkdir()
    project.mkdir()
    for root in (workspace, home):
        (root / "nested").mkdir(parents=True)
    monkeypatch.chdir(service)
    monkeypatch.setenv("HOME", str(home))
    executable = str(tmp_path / "firejail")
    with monkeypatch.context() as patch:
        patch.setattr(firejail.shutil, "which", lambda _: executable if available else None)
        runner = FirejailBackend(workspace_root=str(project))
    assert runner.available is available
    execute = firejail._run_subprocess_exec

    async def run_private_shell(argv: list[str], *, timeout: int) -> str:
        assert argv[:3] == [executable, f"--private={workspace}", "--"]
        return await execute(argv[3:], timeout=timeout)

    monkeypatch.setattr(firejail, "_run_subprocess_exec", run_private_shell)
    session = SandboxSession(workspace, runner=runner)
    expected = home if available else workspace
    with bind_workspace_root(project), bind_sandbox_workspace(workspace), bind_sandbox_session(session):
        assert (await shell("echo first > start && cd nested")).startswith("exit_code=0")
        assert session.cwd == expected / "nested"
        assert (await shell("cat ../start > result")).startswith("exit_code=0")
    assert list(tmp_path.rglob("start")) == [expected / "start"]
    assert list(tmp_path.rglob("result")) == [expected / "nested" / "result"]
    assert (expected / "nested" / "result").read_text(encoding="utf-8").strip() == "first"


async def test_firejail_fallback_rejects_home_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "session"
    (workspace / "nested").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    runner = FirejailBackend(firejail_path=str(tmp_path / "missing-firejail"))
    assert not runner.available
    session = SandboxSession(workspace, runner=runner)
    session.cwd = tmp_path / "nested"
    session.cwd.mkdir()
    run = AsyncMock()
    monkeypatch.setattr(runner, "run", run)
    with bind_workspace_root(workspace), bind_sandbox_session(session), pytest.raises(ValueError):
        await shell("echo wrong > unexpected")
    run.assert_not_awaited()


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


async def test_persistent_session_cannot_switch_project(tmp_path: Path) -> None:
    a, b, workspace = (tmp_path / name for name in ("A", "B", "session"))
    for root in (a, b, workspace):
        root.mkdir()
    nested = workspace / "nested"
    nested.mkdir()
    session = SandboxSession(workspace, runner=PassthroughRunner())
    with bind_sandbox_session(session), bind_sandbox_workspace(workspace):
        with bind_workspace_root(a):
            await shell("cd nested")
            assert session.cwd == nested
        with bind_workspace_root(b), pytest.raises(ValueError, match="different project"):
            await shell("echo wrong > unexpected")
        with bind_workspace_root(a):
            await shell("echo saved > result")
            assert (nested / "result").read_text(encoding="utf-8").strip() == "saved"
        assert not list(tmp_path.rglob("unexpected"))
        await session.close(keep=False)
    assert not workspace.exists()


@pytest.mark.parametrize("invalid_cwd", ["missing", "outside"])
async def test_persistent_session_rejects_invalid_cwd(tmp_path: Path, invalid_cwd: str) -> None:
    project = tmp_path / "project"
    project.mkdir()
    runner = Mock(spec=PassthroughRunner)
    session = SandboxSession(project, runner=runner)
    session.cwd = project / "missing" if invalid_cwd == "missing" else tmp_path
    error = NotADirectoryError if invalid_cwd == "missing" else ValueError
    with bind_workspace_root(project), bind_sandbox_session(session), pytest.raises(error):
        await shell("echo wrong > unexpected")
    runner.run.assert_not_called()


async def test_invalid_project_rejected_before_session_dispatch(tmp_path: Path) -> None:
    project, copy = tmp_path / "project", tmp_path / "copy"
    project.mkdir()
    copy.mkdir()
    runner = Mock(spec=PassthroughRunner)
    session = SandboxSession(copy, runner=runner)
    with bind_workspace_root(project), bind_sandbox_workspace(copy), bind_sandbox_session(session):
        project.rmdir()
        with pytest.raises(NotADirectoryError):
            await shell("echo wrong > unexpected")
    runner.run.assert_not_called()


async def _delegated_shell(command: str) -> str:
    async def delegate(task: str, role: RoleSpec | None, system: str | None) -> SubTaskOutcome:
        output = await asyncio.create_task(shell(task))
        return SubTaskOutcome(status="ok", task=task, output=output)

    with bind_subagent_tools(delegate):
        return SubTaskOutcome.model_validate_json(await task_delegate(command)).output


@pytest.mark.parametrize("route", ["shell", "persistent", "delegate", "sandbox"])
@pytest.mark.parametrize("replace_with_file", [False, True], ids=["deleted", "file"])
async def test_execution_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, replace_with_file: bool
) -> None:
    service = tmp_path / "service"
    service.mkdir()
    monkeypatch.chdir(service)
    a, b = tmp_path / "A", tmp_path / "B"
    targets: dict[Path, Path] = {}
    sessions: dict[Path, SandboxSession] = {}
    for root in (a, b):
        root.mkdir()
        targets[root] = root
        if route in {"persistent", "sandbox"}:
            copy = tmp_path / f"copy-{root.name}"
            copy.mkdir()
            targets[root] = copy
            if route == "persistent":
                sessions[root] = SandboxSession(copy, runner=PassthroughRunner())
                targets[root] = copy / "nested"
                targets[root].mkdir()

    runner = PassthroughRunner()
    jail = FirejailBackend(firejail_path=str(tmp_path / "missing-firejail"), workspace_root=str(service))
    assert not jail.available

    async def dispatch(root: Path, command: str) -> str:
        if route == "delegate":
            return await _delegated_shell(command)
        if route == "sandbox":
            with bind_sandbox_workspace(targets[root]):
                return await jail.run(command, timeout=5)
        if route == "persistent":
            session = sessions[root]
            with bind_sandbox_workspace(session.workspace), bind_sandbox_session(session):
                if session.cwd == session.workspace:
                    await shell("cd nested")
                assert session.cwd == targets[root]
                return await shell(command)
        return await shell(command)

    async def execute(root: Path, command: str) -> str:
        with bind_workspace_root(root), bind_command_runner(runner):
            return await dispatch(root, command)

    await asyncio.gather(execute(a, "echo A > result"), execute(b, "echo B > result"))
    for root, target in targets.items():
        assert (target / "result").read_text(encoding="utf-8").strip() == root.name
        if root != target:
            assert not list(root.iterdir())
    with bind_workspace_root(a), bind_command_runner(runner):
        shutil.rmtree(a)
        if replace_with_file:
            a.touch()
        with monkeypatch.context() as patch:
            spawn = AsyncMock(side_effect=AssertionError("失效项目不得启动命令"))
            patch.setattr(asyncio, "create_subprocess_shell", spawn)
            with pytest.raises(NotADirectoryError):
                await dispatch(a, "echo wrong > unexpected")
            spawn.assert_not_awaited()
    assert a.is_file() if replace_with_file else not a.exists()
    if targets[a] != a:
        assert (targets[a] / "result").read_text(encoding="utf-8").strip() == "A"
    assert not list(tmp_path.rglob("unexpected"))
    assert (await execute(b, "echo available > result")).startswith("exit_code=0")
    assert (targets[b] / "result").read_text(encoding="utf-8").strip() == "available"
    assert Path.cwd() == service
    assert not list(service.iterdir())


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


def test_valid_session_cannot_shadow_invalid_project(tmp_path: Path) -> None:
    project, session = tmp_path / "project", tmp_path / "session"
    project.mkdir()
    session.mkdir()
    with bind_workspace_root(project), bind_sandbox_workspace(session):
        project.rmdir()
        with pytest.raises(NotADirectoryError):
            sandbox_launch_workspace()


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
        assert argv[-5:-3] == ["sh", "-c"]
        wrapper = argv[-3]
        assert 'exec sh -c "$1"' in wrapper.splitlines()
        assert argv[-2:] == ["sh", "pwd"]

    with bind_workspace_root(project):
        await check(project, 'cd "$HOME" || exit 1\npwd')
        with bind_sandbox_workspace(session):
            await check(session, "pwd")
            project.rmdir()
            execute.reset_mock()
            spawn.reset_mock()
            for backend in (jail, container):
                with pytest.raises(NotADirectoryError):
                    await backend.run("echo wrong > unexpected", timeout=5)
            execute.assert_not_called()
            spawn.assert_not_called()
    await check(tmp_path, "pwd")
