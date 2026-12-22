"""控制台项目编排的**落点**与**会话二分**判据（E75-S04 / 75.4）。

两份契约，各自可执行：

1. **六项落点锚定项目根**：`context.workspace_root`、会话文件、产物目录（状态根）、
   `ExecutionLedger` 行、`RunContext.state_root`、memory 根（工具审计自 2026-12-05 起落数据根
   ``<data_root>/audit``，不再由 state_root 表达）。判据不是比对
   `WorkspacePaths` 的字符串属性（那只证明「拼得对」），而是取**运行时实物**：真
   ``HttpAgentHandler.for_workspace`` 派生的 per-project 运行时（带 ``engine`` / ``facts`` /
   ``paths``）+ 一次真 run（真 ``AgentLoop`` + 脚本化 provider）落下的会话文件。
2. **会话二分是两条显式分支**：该项目有历史会话 ⇒ 复用最近一次；从未有会话 ⇒ 新建。

启动工作区（console 自身的 workspace）零新增产物的口径见 ``_Harness`` docstring。
"""

from __future__ import annotations

import asyncio
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any

import pytest

from heagent.cli.http_console import HttpAgentHandler, HttpProjectConsole
from heagent.cli.ws_project_adapter import ProjectChannelAdapter
from heagent.config import get_settings
from heagent.engine.store import RunStore
from heagent.network.http_console_protocol import ConsoleOperationError, ProjectRunRequest
from heagent.network.http_protocol import HttpErrorCode, RunStatus
from heagent.network.http_server import HttpRunService, HttpServerConfig
from heagent.providers.base import ProviderMetadata
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage
from heagent.pub.workspace import WorkspacePaths

# 运行产物四个目录：**只允许**出现在所属项目下（runs / memory 在项目根 ``.heagent/``，sessions / ledger 在
# 项目数据根），不接受出现在启动工作区的任何一处。
_ARTIFACT_DIRS = ("runs", "sessions", "ledger", "memory")
_RULE_MARKERS = ("RULE_90_PROJECT_A", "RULE_90_PROJECT_B", "RULE_90_LAUNCH")


def _data_root(root: Path) -> Path:
    """项目运行态数据根（HEAGENT_HOME 由 conftest 密封到 tmp，落点确定）。"""
    return WorkspacePaths.from_root(root).data_root


def _answer(text: str) -> ProviderResponse:
    return ProviderResponse(
        content=text,
        usage=TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        model="stub-1",
        finish_reason="stop",
    )


class _StubProvider:
    """只记录系统消息中命中的合成规则标记。"""

    def __init__(self) -> None:
        self.markers: list[set[str]] = []

    def _observe(self, messages: list[Message]) -> None:
        system = "\n".join(message.content for message in messages if message.role == Role.SYSTEM)
        self.markers.append({marker for marker in _RULE_MARKERS if marker in system})

    async def send(self, messages: list[Message], *, tools: list[object] | None = None) -> ProviderResponse:
        self._observe(messages)
        return _answer("ok")

    async def stream(self, messages: list[Message], *, tools: list[object] | None = None) -> Any:
        self._observe(messages)
        yield _answer("ok")

    def get_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(name="stub", model="stub")


def _tree(root: Path) -> set[str]:
    """目录树下的相对路径集合（快照/比对「有没有新增」用）。"""
    return {str(path.relative_to(root)) for path in root.rglob("*")}


class _Harness:
    """真 console + 真运行服务 + 真 per-project 运行时，三个临时根。

    - ``launch_root``：控制台自己的 workspace（``HttpProjectConsole(workspace)`` 的注册表落点）；
    - ``project_a`` / ``project_b``：两个被登记的项目根。

    ``sandbox_backend="passthrough"`` 显式压住仓库 ``.env`` 的 docker 档：本文件不断言沙箱
    隔离，只要后端不进 ``EngineContainer`` 时不要每个项目探测一次 daemon。
    """

    def __init__(self, tmp_path: Path, *, allow_default: bool = False) -> None:
        self.launch_root = tmp_path / "launch"
        self.project_a = tmp_path / "proj-a"
        self.project_b = tmp_path / "proj-b"
        for root in (self.launch_root, self.project_a, self.project_b):
            root.mkdir(parents=True, exist_ok=True)
        self.provider = _StubProvider()
        handler = HttpAgentHandler(
            self.provider,
            get_settings(),
            workspace_root=self.launch_root if allow_default else tmp_path,
            sandbox_backend="passthrough",
        )
        self.service = HttpRunService(HttpServerConfig(port=0), handler if allow_default else self._unexpected_executor)
        self.console = HttpProjectConsole(self.launch_root, runs=self.service, handler_factory=handler.for_workspace)
        # 项目 id 由路径派生；登记动作本身写启动工作区的数据根（``<data_root>/console/``），
        # 因此「零新增」的基线必须取在登记**之后**（见 _baseline）。
        self.a_id = self.console.registry.register(str(self.project_a), "A").id
        self.b_id = self.console.registry.register(str(self.project_b), "B").id

    async def _unexpected_executor(self, prompt: str, publisher: Any) -> Any:  # pragma: no cover
        raise AssertionError("项目内运行必须走 handler_factory 派生的入口")

    def root_of(self, project_id: str) -> Path:
        return self.project_a if project_id == self.a_id else self.project_b

    def _baseline(self) -> set[str]:
        return _tree(self.launch_root)

    async def start(self, project_id: str, *, session_id: str | None = None) -> Any:
        """提交一次项目内运行并等它终态（真 AgentLoop 收尾后才落会话文件）。"""
        response = await self.console.start_project_run(
            project_id, ProjectRunRequest(prompt="hello", session_id=session_id)
        )
        await _wait_terminal(self.service, response.run_id)
        return response

    def assert_launch_root_untouched(self, baseline: set[str]) -> None:
        """启动工作区根零新增产物、零新增 ledger 条目（其数据根里也只准有登记表，不准有产物目录）。"""
        for name in _ARTIFACT_DIRS:
            assert not (self.launch_root / ".heagent" / name).exists(), f"启动工作区多出 .heagent/{name}"
            assert not (_data_root(self.launch_root) / name).exists(), f"启动工作区数据根多出 {name}"
        assert _tree(self.launch_root) == baseline, "启动工作区根出现新增文件"
        assert not (_data_root(self.launch_root) / "ledger").exists()

    async def release(self) -> None:
        await self.service.close()


async def _wait_terminal(service: HttpRunService, run_id: str, *, budget: float = 30.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget
    while loop.time() < deadline:
        record = service.run(run_id)
        if record is not None and record.is_terminal:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"run {run_id} did not finish within {budget}s")


async def _assert_landing_points(harness: _Harness, project_id: str, session_id: str) -> None:
    """六项落点逐项断言：取值来源都指向**该项目根**，不是控制台的启动工作区。"""
    root = harness.root_of(project_id).resolve()
    runtime = await harness.console._runtime_for(project_id)  # noqa: SLF001 - 判据要读 per-project 运行时实物
    executor = runtime.executor
    # ① 会话文件：SessionStore 的根与真实落盘位置（运行态数据根）
    assert runtime.paths.root == root
    assert Path(str(runtime.sessions._base)).resolve() == (_data_root(root) / "sessions").resolve()  # noqa: SLF001
    assert (_data_root(root) / "sessions" / f"{session_id}.json").is_file()
    # ② 声明区状态根在项目根（skills 等用户编辑物，以及随项目走的 runs / cron / memory）；会话目录在数据根下
    assert runtime.paths.state_dir == root / ".heagent"
    assert (_data_root(root) / "sessions").is_dir()
    # ③ ExecutionLedger 行：写入行为发生在项目数据根账本目录
    assert Path(str(executor.engine.ledger._base)).resolve() == (_data_root(root) / "ledger").resolve()  # noqa: SLF001
    # ④ context.workspace_root 与 ⑤ RunContext.state_root：取容器自己的解析结果
    # （工具审计的落盘根自 2026-12-05 起是数据根 ``<data_root>/audit``，不再由 state_root 表达）
    context = executor.engine.create_run_context()
    assert Path(context.workspace_root).resolve() == root
    assert Path(str(context.state_root)).resolve() == root
    # ⑥ memory 根：项目声明区，随项目走，不在数据根
    memory_file = root / ".heagent" / "memory" / "MEMORY.md"
    assert runtime.paths.memory_file == memory_file
    assert Path(str(executor.facts._path)).resolve() == memory_file.resolve()  # noqa: SLF001
    assert not (_data_root(root) / "memory").exists()
    # ⑦ runs 根：项目声明区，取容器自己的项目根（不是控制台的启动工作区，也不是数据根）
    assert Path(str(executor.engine.run_store._base)).resolve() == (root / ".heagent" / "runs").resolve()  # noqa: SLF001


async def test_single_project_run_lands_entirely_inside_the_project_root(tmp_path: Path) -> None:
    """单项目：六项落点全在项目根，启动工作区零新增。

    无修复时的可观察偏差：任一落点退回「进程 cwd / 控制台 workspace」⇒ 对应文件出现在
    ``launch_root`` 下，断言逐项变红。
    """
    harness = _Harness(tmp_path)
    baseline = harness._baseline()  # noqa: SLF001 - 登记后的基线
    try:
        response = await harness.start(harness.a_id)
        await _assert_landing_points(harness, harness.a_id, response.session_id)
        # 零新增：真跑过一次之后，启动工作区仍与基线逐项相等
        harness.assert_launch_root_untouched(baseline)
        # 账本真的可写且落在项目数据根（写入一次，不依赖工具调用的幂等键形状）
        executor = (await harness.console._runtime_for(harness.a_id)).executor  # noqa: SLF001
        await executor.engine.ledger.acquire("probe-key", scope="test")
        ledger_files = list((_data_root(harness.project_a) / "ledger").glob("*"))
        assert ledger_files, "ledger 行没有落到项目数据根账本目录"
        ledger_root = _data_root(harness.project_a).resolve() / "ledger"
        assert {path.resolve().parent for path in ledger_files} == {ledger_root}
    finally:
        await harness.release()


async def test_two_projects_each_land_in_their_own_root(tmp_path: Path) -> None:
    """两项目：各自锚定自己的根，跨项目零串味（两个 run 的会话文件互不出现在对方根下）。"""
    harness = _Harness(tmp_path)
    baseline = harness._baseline()  # noqa: SLF001
    try:
        first = await harness.start(harness.a_id)
        second = await harness.start(harness.b_id)
        await _assert_landing_points(harness, harness.a_id, first.session_id)
        await _assert_landing_points(harness, harness.b_id, second.session_id)
        harness.assert_launch_root_untouched(baseline)
        assert (_data_root(harness.project_a) / "sessions" / f"{first.session_id}.json").is_file()
        assert (_data_root(harness.project_b) / "sessions" / f"{second.session_id}.json").is_file()
        assert not (_data_root(harness.project_b) / "sessions" / f"{first.session_id}.json").exists()
        assert not (_data_root(harness.project_a) / "sessions" / f"{second.session_id}.json").exists()
    finally:
        await harness.release()


async def test_existing_session_is_continued_instead_of_starting_a_new_one(tmp_path: Path) -> None:
    """有历史会话 ⇒ 续**最近一次**：返回的 ``session_id`` 就是既有那条，且不新建文件。"""
    harness = _Harness(tmp_path)
    try:
        history_id = (await harness.console._runtime_for(harness.a_id)).sessions.create(uuid.uuid4().hex).session_id  # noqa: SLF001
        response = await harness.start(harness.a_id)
        sessions_dir = _data_root(harness.project_a) / "sessions"
        assert response.session_id == history_id
        assert sorted(path.name for path in sessions_dir.glob("*.json")) == [f"{history_id}.json"]
    finally:
        await harness.release()


async def test_project_without_history_creates_a_new_session(tmp_path: Path) -> None:
    """从未有会话 ⇒ 新建：``session_id`` 新生成、与会话文件一一对应，且不等于别的项目的历史 id。"""
    harness = _Harness(tmp_path)
    try:
        history_id = (await harness.console._runtime_for(harness.a_id)).sessions.create(uuid.uuid4().hex).session_id  # noqa: SLF001
        response = await harness.start(harness.b_id)
        sessions_dir = _data_root(harness.project_b) / "sessions"
        assert response.session_id
        assert response.session_id != history_id
        assert sorted(path.name for path in sessions_dir.glob("*.json")) == [f"{response.session_id}.json"]
    finally:
        await harness.release()


async def test_unavailable_project_is_rejected_without_creating_a_run(tmp_path: Path) -> None:
    """``available=false``：抛 ``project_unavailable``，不建 run、不占名额、不落任何产物。"""
    harness = _Harness(tmp_path)
    gone = tmp_path / "proj-gone"
    gone.mkdir()
    gone_id = harness.console.registry.register(str(gone), "Gone").id
    baseline = harness._baseline()  # noqa: SLF001
    try:
        shutil.rmtree(gone)
        with pytest.raises(ConsoleOperationError) as caught:
            await harness.console.start_project_run(gone_id, ProjectRunRequest(prompt="hello"))
        assert caught.value.code == HttpErrorCode.PROJECT_UNAVAILABLE
        assert harness.service.active_runs == 0
        harness.assert_launch_root_untouched(baseline)
        assert not (tmp_path / "proj-gone").exists()
    finally:
        await harness.release()


async def test_run_id_binds_workspace_session_and_loaded_rules(tmp_path: Path) -> None:
    harness = _Harness(tmp_path, allow_default=True)
    adapter = ProjectChannelAdapter(harness.console, lambda: "ok")
    roots = {harness.a_id: harness.project_a, harness.b_id: harness.project_b, "default": harness.launch_root}
    markers = dict(zip(roots, _RULE_MARKERS, strict=True))
    sessions: dict[str, str] = {}
    try:
        for target, root in roots.items():
            (root / "AGENTS.md").write_text(markers[target], encoding="utf-8")
            runtime = await harness.console._runtime_for(target)  # noqa: SLF001
            sessions[target] = runtime.sessions.create(uuid.uuid4().hex).session_id

        for index, project_id in enumerate((harness.a_id, harness.b_id, "default", harness.a_id, None)):
            target = project_id if project_id is not None else "default"
            paths = WorkspacePaths.from_root(roots[target])
            if project_id is None:
                run_id = (await harness.service.start_run("hello")).run_id
            else:
                submitted = await adapter.start_project_run(project_id, "hello", f"req-{index}")
                run_id = submitted.run_id
            await _wait_terminal(harness.service, run_id)
            record = harness.service.run(run_id)
            assert record is not None and record.status == RunStatus.COMPLETED
            assert record.project_id == project_id
            if project_id is not None:
                assert record.session_id == sessions[target]
            # 旧入口在执行时才解析会话，两条路径都按受理 ID 读取实际执行快照。
            snapshot = await RunStore(str(paths.runs)).load(run_id)
            assert snapshot is not None
            assert snapshot.context.run_id == run_id
            assert snapshot.context.session_id == sessions[target]
            assert Path(snapshot.context.workspace_root) == paths.root
            assert (paths.sessions / f"{sessions[target]}.json").is_file()
            assert len(harness.provider.markers) == index + 1
            assert harness.provider.markers[index] == {markers[target]}
    finally:
        await harness.release()


@pytest.mark.parametrize("failure", ["unknown", "removed", "deleted", "file"])
async def test_invalid_target_cannot_be_admitted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    harness = _Harness(tmp_path)
    baseline = harness._baseline()  # noqa: SLF001
    console = harness.console
    resolve = console._resolve_session  # noqa: SLF001

    def invalidate_after_resolution(runtime: Any, requested: str | None) -> str:
        session_id = resolve(runtime, requested)
        if failure == "removed":
            console.registry.remove(harness.a_id)
        else:
            shutil.rmtree(harness.project_a)
            if failure == "file":
                harness.project_a.write_text("unavailable", encoding="utf-8")
        return session_id

    try:
        target = harness.a_id
        with monkeypatch.context() as patch:
            if failure == "unknown":
                target = "unknown-project"
            else:
                patch.setattr(console, "_resolve_session", invalidate_after_resolution)
            with pytest.raises(ConsoleOperationError) as caught:
                await console.start_project_run(target, ProjectRunRequest(prompt="hello"))
        expected = (
            HttpErrorCode.UNKNOWN_PROJECT if failure in {"unknown", "removed"} else HttpErrorCode.PROJECT_UNAVAILABLE
        )
        assert caught.value.code == expected
        assert harness.service.list_runs().runs == []
        assert harness.provider.markers == []
        harness.assert_launch_root_untouched(baseline)
        response = await harness.start(harness.b_id)
        record = harness.service.run(response.run_id)
        assert record is not None and record.status == RunStatus.COMPLETED
        assert record.project_id == harness.b_id
    finally:
        await harness.release()


@pytest.mark.parametrize("stage", ["cold", "building", "cached", "resolved"])
async def test_redirected_registered_root_never_runs_in_another_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    harness = _Harness(tmp_path)
    console = harness.console
    original = tmp_path / "original-a"
    sessions_a = _data_root(harness.project_a) / "sessions"
    sessions_b = _data_root(harness.project_b) / "sessions"

    def redirect() -> None:
        harness.project_a.rename(original)
        harness.project_a.symlink_to(harness.project_b, target_is_directory=True)

    resolve = console._resolve_session  # noqa: SLF001

    factory = console._handler_factory  # noqa: SLF001

    def redirect_during_build(paths: WorkspacePaths, sessions: Any) -> HttpAgentHandler:
        assert factory is not None
        handler = factory(paths, sessions)
        redirect()
        return handler

    def redirect_after_resolution(runtime: Any, requested: str | None) -> str:
        sid = resolve(runtime, requested)
        redirect()
        return sid

    try:
        if stage == "cached":
            await console.list_sessions(harness.a_id)
        with monkeypatch.context() as patch:
            if stage == "building":
                patch.setattr(console, "_handler_factory", redirect_during_build)
            elif stage == "resolved":
                patch.setattr(console, "_resolve_session", redirect_after_resolution)
            else:
                redirect()
            with pytest.raises(ConsoleOperationError) as caught:
                await console.start_project_run(harness.a_id, ProjectRunRequest(prompt="hello"))
        assert caught.value.code == HttpErrorCode.PROJECT_UNAVAILABLE
        assert harness.service.list_runs().runs == []
        assert harness.provider.markers == []
        assert not list(sessions_b.glob("*.json"))
        if stage != "resolved":
            assert not list(sessions_a.glob("*.json"))
        harness.project_a.unlink()
        original.rename(harness.project_a)
        response = await harness.start(harness.a_id)
        await _assert_landing_points(harness, harness.a_id, response.session_id)
    finally:
        await harness.release()


@pytest.mark.parametrize("explicit", [True, False])
async def test_session_deleted_during_resolution_stays_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, explicit: bool
) -> None:
    harness = _Harness(tmp_path)
    console = harness.console
    sid = uuid.uuid4().hex
    runtime = await console._runtime_for(harness.a_id)  # noqa: SLF001
    runtime.sessions.create(sid)
    resolved = asyncio.Event()
    resume = threading.Event()
    loop = asyncio.get_running_loop()
    resolve = console._resolve_session  # noqa: SLF001

    def pause_after_selection(target: Any, requested: str | None) -> str:
        selected = resolve(target, requested)
        if selected == sid:
            loop.call_soon_threadsafe(resolved.set)
            assert resume.wait(15)
        return selected

    monkeypatch.setattr(console, "_resolve_session", pause_after_selection)
    request = ProjectRunRequest(prompt="hello", session_id=sid if explicit else None)
    pending = asyncio.create_task(console.start_project_run(harness.a_id, request))
    try:
        await asyncio.wait_for(resolved.wait(), 5)
        await asyncio.wait_for(console.delete_session(harness.a_id, sid), 5)
        other = await asyncio.wait_for(harness.start(harness.b_id), 5)
        resume.set()
        with pytest.raises(ConsoleOperationError) as caught:
            await pending
        assert caught.value.code == HttpErrorCode.UNKNOWN_SESSION
        assert not runtime.sessions.path_for(sid).exists()
        assert [run.run_id for run in harness.service.list_runs().runs] == [other.run_id]
        assert len(harness.provider.markers) == 1
    finally:
        resume.set()
        await asyncio.gather(pending, return_exceptions=True)
        await harness.release()
