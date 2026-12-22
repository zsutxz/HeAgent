"""Shell 命令执行工具。

执行前复核运行绑定。会话优先（FR-4 / B1）：存在会话时由 session.run 保持
同一运行内的 cwd，否则交给当前命令后端。后端负责输出捕获和超时保护。
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

from heagent.tools.decorator import tool
from heagent.tools.path_safety import runtime_workspace_root
from heagent.tools.sandbox import DockerRunner, FirejailBackend, get_command_runner, get_sandbox_session
from heagent.tools.sandbox.docker import CONTAINER_WORKDIR
from heagent.tools.sandbox.process import sandbox_launch_workspace

if TYPE_CHECKING:
    from pathlib import PurePath

    from heagent.tools.sandbox import SandboxSession

# 会话由执行器缓存。首次分派记录项目，弱引用不延长会话生命周期。
_session_projects: WeakKeyDictionary[SandboxSession, Path | None] = WeakKeyDictionary()


async def _host_cwd(session: SandboxSession) -> Path:
    """将原生后端回填的 cwd 映射到宿主，降级时沿用本机路径。"""
    runner = session.runner
    if isinstance(runner, DockerRunner) and await runner.is_available():
        relative: PurePath = PurePosixPath(session._docker_cwd).relative_to(CONTAINER_WORKDIR)
    elif isinstance(runner, FirejailBackend) and runner.available and session.cwd != session.workspace:
        # 初始 cwd 是宿主工作区，--private 下的 $HOME 才对应挂载根。
        home = Path.home()
        if not session.cwd.is_relative_to(home):
            return session.cwd
        relative = session.cwd.relative_to(home)
    else:
        return session.cwd
    if ".." in relative.parts:
        raise ValueError("Shell session cwd is outside the bound workspace")
    return session.workspace.joinpath(*relative.parts)


async def _validate_session(session: SandboxSession, launch_root: Path | None) -> None:
    workspace = session.workspace.resolve()
    if launch_root is not None and workspace != launch_root.resolve():
        raise ValueError("Shell session does not match the bound workspace")
    if not workspace.is_dir():
        raise NotADirectoryError(str(workspace))
    project = runtime_workspace_root()
    cwd = await _host_cwd(session) if project is not None else session.cwd
    if not cwd.is_dir():
        raise NotADirectoryError(str(cwd))
    if not cwd.resolve().is_relative_to(workspace):
        raise ValueError("Shell session cwd is outside the bound workspace")
    if _session_projects.setdefault(session, project) != project:
        raise ValueError("Shell session belongs to a different project")


@tool
async def shell(command: str, timeout: int = 120) -> str:
    """Execute a shell command and return output."""
    launch_root = sandbox_launch_workspace()
    session = get_sandbox_session()
    if session is not None:
        await _validate_session(session, launch_root)
        return await session.run(command, timeout=timeout)
    return await get_command_runner().run(command, timeout=timeout)
