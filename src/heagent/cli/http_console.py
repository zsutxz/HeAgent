"""网页控制台的项目 / 会话 / 配置入口层实现（网络层只认注入的协议端口）。

分层：入口层，单向被 ``cli/http.py`` 导入，不反向依赖 ``cli/http.py``（避免成环）。
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import uuid
from collections.abc import Callable
from pathlib import Path  # noqa: TC003
from typing import TYPE_CHECKING, Any

import click

from heagent.cli.dialogs import DialogBusyError, DialogUnavailableError, DirectoryPicker
from heagent.cli.run_history import record_run_timeout
from heagent.config import Settings, resolve_global_setting_file
from heagent.config.catalog import LABELS, ConfigItem, ConfigReport, build_config_report
from heagent.config.user_settings import AUTO_GLOBAL_SETTING
from heagent.config.write import ConfigChange, ConfigWriteRejection, ConfigWriteResult, apply_config_write
from heagent.context.session import SessionMetadata, SessionStore
from heagent.engine import EngineContainer
from heagent.memory.facts import FactStore
from heagent.memory.profile import ProfileStore
from heagent.network.http_console_protocol import (
    MAX_SESSION_MESSAGES_IN_RESPONSE,
    ConfigGroupResponse,
    ConfigItemResponse,
    ConfigWriteRequest,
    ConfigWriteResponse,
    ConsoleOperationError,
    DirectoryPickResponse,
    EnvFileStatusResponse,
    ProjectConfigResponse,
    ProjectEntryResponse,
    ProjectListResponse,
    ProjectRegisterRequest,
    ProjectRenameRequest,
    ProjectRunRequest,
    ProjectRunResponse,
    SessionCreateRequest,
    SessionDetailResponse,
    SessionEntryResponse,
    SessionListResponse,
    SessionRenameRequest,
    UnknownKeyResponse,
    is_valid_session_id,
)
from heagent.network.http_protocol import HttpErrorCode, HttpUsage, RunOutcome, RunStatus, SessionMessage
from heagent.network.http_server import (
    HttpRunConflictError,
    HttpRunService,
    RunEventPublisher,
)
from heagent.pub.audit import record_operation
from heagent.pub.exceptions import SessionConflictError, SessionNotFoundError, SessionUnreadableError
from heagent.pub.projects import ProjectEntry, ProjectRegistryError, default_project_registry
from heagent.pub.safe_logging import safe_log
from heagent.pub.types import Message, Role
from heagent.pub.workspace import WorkspacePaths
from heagent.skills import SkillStore
from heagent.skills.skill_store import default_skill_roots

if TYPE_CHECKING:
    from heagent.agent.loop import AgentLoop
    from heagent.config.user_settings import _AutoGlobalSetting
    from heagent.providers.base import BaseProvider
    from heagent.pub.types import TokenUsage

logger = logging.getLogger(__name__)


# 项目运行入口的工厂：给定项目路径派生结果与会话存储，返回该项目专属的运行入口。
# 网络层只看到不透明项目 id；项目根 → 运行时的解析全部留在入口层（脊柱 I1）。
ProjectHandlerFactory = Callable[[WorkspacePaths, SessionStore], "HttpAgentHandler"]


def _build_soul(soul_path: str | None) -> Any:
    """复用 ``cli._build_soul`` 的路径语义（global/project SOUL.md），不在此重复一份。"""
    from heagent.cli.composition import _build_soul as _cli_build_soul  # noqa: PLC0415 —— 见模块 docstring 的成环说明

    return _cli_build_soul(soul_path)


def _to_http_usage(usage: TokenUsage | None) -> HttpUsage | None:
    """把 loop 采集到的用量映射为协议用量；未采集到时不发明数字。"""
    if usage is None:
        return None
    return HttpUsage(
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        total_tokens=usage.total_tokens,
    )


def _resolve_model(loop: AgentLoop) -> str | None:
    """返回本次运行实际使用的模型名（只读本 loop 的 ``last_model``，避免共享 provider 路由态串味）。"""
    return loop.last_model or loop.provider.get_metadata().model


#: 网页展示收敛（整份置空）：仅影响网页事件流，失败结果与会话/rollout 均保留原文。
_WEB_QUIET_TOOLS: frozenset[str] = frozenset({"file_read", "file_edit", "skill_load", "skill_read_resource"})

#: 网页展示收敛（仅保留去重命中文件清单，剥离匹配行正文）。
_WEB_FILE_LIST_TOOLS: frozenset[str] = frozenset({"content_search"})

#: 内置工具以返回值 ``Error: ...`` 表达可预期失败时的识别前缀。
_FAILURE_PREFIX = "Error:"


def _looks_like_a_failure(content: str) -> bool:
    """判断工具返回值是否为可预期失败（展示层判据，非安全边界）。

    迁移条件（A16）：依赖内置工具以 ``Error: …`` 表达可预期失败（``is_error=False``）；
    待工具错误结构化为 ``is_error=True`` 后应退化为只看 ``event.tool_error`` 并删除本函数。
    """
    return content.lstrip().startswith(_FAILURE_PREFIX)


def _matched_files(content: str) -> str:
    """将 ``content_search`` 结果折叠为保序去重的文件清单；非命中诊断行原样保留。"""
    out: list[str] = []
    seen: set[str] = set()
    for raw in content.splitlines():
        head, separator, _body = raw.partition(": ")
        candidate, colon, tail = head.rpartition(":")
        path = candidate if (separator and colon and tail.isdigit()) else raw
        if path and path not in seen:
            seen.add(path)
            out.append(path)
    return "\n".join(out)


def _web_tool_output(event: Any) -> str:
    """按展示收敛策略决定进入网页事件流的工具输出内容。"""
    content = str(event.tool_result_content)
    if event.tool_error or _looks_like_a_failure(content):
        return content
    if event.tool_name in _WEB_QUIET_TOOLS:
        return ""
    if event.tool_name in _WEB_FILE_LIST_TOOLS:
        return _matched_files(content)
    return content


def resolve_session(sessions: SessionStore, requested: str | None) -> str:
    """解析一次运行绑定的会话：显式 id 必须存在；缺省复用最近可用会话（跳过损坏文件），无则新建。

    **口径单源**（T-20261208-1 A1）：项目径（``HttpProjectConsole._resolve_session``）与缺省径
    （``HttpAgentHandler.__call__``）共用本函数——两条径的差别只在「谁把 id 传进来」，解析规则
    复制第二份会让「最近会话」出现两套定义。

    同步阻塞 IO（列元数据 / 建会话），调用方一律经 ``asyncio.to_thread`` 卸载。
    """
    if requested is not None:
        sid = _guarded_session_id(requested)
        try:
            meta = sessions.load_metadata(sid)
        except SessionUnreadableError as exc:
            raise ConsoleOperationError(HttpErrorCode.SESSION_UNREADABLE, "session file cannot be parsed") from exc
        if meta is None:
            raise ConsoleOperationError(HttpErrorCode.UNKNOWN_SESSION, f"no session {sid!r}")
        return sid
    for item in sessions.list_metadata():
        if not item.unreadable:
            return item.session_id
    session_id = uuid.uuid4().hex
    sessions.create(session_id)
    return session_id


class HttpAgentHandler:
    """单项目的 ``prompt`` → ``AgentLoop.run_stream`` 适配器（网络层只认该可调用对象）。

    - 共享 ``provider`` / ``engine`` / 记忆存储，每次运行新建 ``AgentLoop``（避免跨 run 可变态串味）；
    - 自建独立引擎且不装审批处理器（无人应答 stdin，需审批工具 fail-safe 阻断）、不自动连 MCP；
    - 一个实例绑定一个项目根，多项目由 :meth:`for_workspace` 派生。
    """

    def __init__(
        self,
        provider: BaseProvider,
        settings: Settings,
        *,
        engine: EngineContainer | None = None,
        system: str | None = None,
        max_iterations: int | None = None,
        sandbox_backend: str | None = None,
        soul_path: str | None = None,
        workspace_root: str | Path | None = None,
        session_store: SessionStore | None = None,
    ) -> None:
        self.provider = provider
        self.settings = settings
        self.system = system
        self.max_iterations = max_iterations
        self.sandbox_backend = sandbox_backend
        self._soul_path = soul_path
        paths = WorkspacePaths.from_root(workspace_root or (engine.workspace_root if engine else None) or os.getcwd())
        self.paths = paths
        self.engine = engine or EngineContainer.default(
            workspace_root=str(paths.root), sandbox_backend=sandbox_backend, settings=settings
        )
        # 会话存储：缺省径（WS / ``POST /api/runs`` 不带 ``session_id``）靠它续「工作区最近会话」
        # （T-20261208-1 A1）。未注入时与 skills / facts / profile 同形自建——两处装配
        # （``cli/http.py``、``cli/interactive.py``）都不传，自建才让缺省径有会话可续。
        self.session_store = session_store if session_store is not None else SessionStore(str(paths.sessions))
        self.skills = SkillStore(default_skill_roots(paths.root), audit_root=paths.data_root / "audit")
        self.facts = FactStore(str(paths.memory_file))
        self.profile = ProfileStore(str(paths.profile_file))
        self.soul = _build_soul(soul_path)
        from heagent.cli.composition import _build_event_sink  # noqa: PLC0415

        sink = _build_event_sink(self.settings, json_output=False, root=paths.root)
        if sink is not None:
            self.engine.events.subscribe(sink)
        # 保留 sink 引用，以便 run 成功收尾时补发 assistant_message 终态行。
        self._sink = sink

    def for_workspace(self, paths: WorkspacePaths, session_store: SessionStore) -> HttpAgentHandler:
        """为另一项目根派生独立运行时：共享 ``provider`` / ``system``，按项目根重建设置、引擎与存储。"""
        return HttpAgentHandler(
            self.provider,
            _project_settings(paths.root, fallback=self.settings),
            system=self.system,
            max_iterations=self.max_iterations,
            sandbox_backend=self.sandbox_backend,
            soul_path=self._soul_path,
            workspace_root=str(paths.root),
            session_store=session_store,
        )

    def new_loop(self, run_id: str | None = None) -> AgentLoop:
        """构造请求级 ``AgentLoop``。

        - 传入 ``run_id`` 时与传输层记录共用同一 id，使重启后的快照/rollout 回填对齐；
        - 绑定完整 cron 工具面（与 CLI 共用项目 ``jobs.json``），但丢弃 ``CronScheduler``，
          不在请求级启停后台调度。
        """
        from heagent.cli.composition import _build_loop  # noqa: PLC0415

        run_context = self.engine.create_run_context(run_id=run_id) if run_id is not None else None
        loop, _scheduler = _build_loop(
            self.settings,
            self.provider,
            self.max_iterations or self.settings.max_iterations,
            None,
            session=self.session_store,
            engine=self.engine,
            sandbox_backend=self.sandbox_backend,
            skills=self.skills,
            facts=self.facts,
            profile=self.profile,
            soul=self.soul,
            enable_cron=True,
            run_context=run_context,
        )
        return loop

    async def _resolve_session_id(self, session_id: str | None) -> str | None:
        """缺省径把 ``None`` 解成「启动工作区最近会话」（T-20261208-1 A1）；显式 id 原样返回。

        只解缺省径：带 ``session_id`` 的调用方（项目径经 ``functools.partial`` 注入）已在
        自己的解析处校验过存在性，再解一次只会让「最近会话」多出一个定义版本。
        """
        store: SessionStore | None = self.session_store
        if session_id is not None or store is None:
            return session_id
        return await asyncio.to_thread(resolve_session, store, None)

    async def __call__(
        self,
        prompt: str,
        publisher: RunEventPublisher,
        *,
        session_id: str | None = None,
    ) -> RunOutcome:
        """执行流式运行并将 ``StreamEvent`` 映射为协议事件；异常与 ``CancelledError`` 原样上抛由服务层收口。

        ``session_id`` 为 ``None``（WS / ``POST /api/runs`` 的缺省径）时解成「启动工作区最近会话」——
        会话连续性只靠会话落盘，不靠长连接（T-20261208-1 A1）；显式传入的 id 原样放行
        （合法性由提交径各自校验，见 :func:`resolve_session`）。
        """
        session_id = await self._resolve_session_id(session_id)
        loop = self.new_loop(run_id=publisher.run_id)
        # 用户取消面 → 运行栈：传输层只存回调，用户 DELETE / WS ``cancel_run`` 时在取消前调它，
        # 让 ``metadata["cancelled"]`` 落到这条 run 的快照上（A81）。
        publisher.set_user_cancel_hook(loop.mark_user_cancelled)
        # 兼容只实现原有发布接口的调用方。
        set_timeout_hook = getattr(publisher, "set_timeout_hook", None)
        if set_timeout_hook is not None:
            set_timeout_hook(
                functools.partial(record_run_timeout, self.engine.run_store, self.paths.root, publisher.run_id)
            )
        answer = ""
        completed = False
        async for event in loop.run_stream(prompt, system=self.system, session_id=session_id):
            if event.type == "text":
                publisher.text(event.text)
            elif event.type == "tool_call":
                publisher.tool_call(event.tool_name, event.tool_target)
            elif event.type == "tool_result":
                publisher.tool_result(event.tool_name, _web_tool_output(event), is_error=event.tool_error)
            elif event.type == "done":
                answer = event.final_answer
                completed = True
        if self._sink is not None and completed:
            # 成功收尾补发 assistant_message 终态行供 rollout 回放；显式传 run_id 避免并发共享 sink 串味。
            self._sink.assistant_message(answer, run_id=publisher.run_id)
        return RunOutcome(
            answer=answer,
            model=_resolve_model(loop),
            usage=_to_http_usage(loop.last_usage),
        )


def _project_settings(root: Path, *, fallback: Settings) -> Settings:
    """显式按项目根 ``.env`` 解析 ``Settings``（不读进程 cwd）；解析失败时告警并回退 ``fallback``。"""
    try:
        return Settings(_env_file=[str(root / ".env")])  # type: ignore[call-arg]
    except Exception as exc:  # noqa: BLE001 - 单项目配置损坏时降级，不拖垮控制台
        safe_log(logger, logging.WARNING, "Project %s .env is unusable; using server settings: %s", root, exc)
        return fallback


def _config_item_response(item: ConfigItem) -> ConfigItemResponse:
    """域模型 ``ConfigItem`` → 网络层协议模型镜像。"""
    return ConfigItemResponse.model_validate(item.model_dump(mode="json"))


def _config_response(project_id: str, report: ConfigReport, *, write_enabled: bool) -> ProjectConfigResponse:
    """将配置报表域模型映射为网络层协议响应；``write_enabled`` 必须显式传入。"""
    return ProjectConfigResponse(
        project_id=project_id,
        field_count=report.field_count,
        write_enabled=write_enabled,
        groups=tuple(
            ConfigGroupResponse(
                id=group.id,
                label=group.label,
                items=tuple(_config_item_response(item) for item in group.items),
            )
            for group in report.groups
        ),
        env_file=EnvFileStatusResponse.model_validate(report.env_file.model_dump(mode="json")),
        unknown_keys=tuple(
            UnknownKeyResponse.model_validate(item.model_dump(mode="json")) for item in report.unknown_keys
        ),
        labels=dict(report.labels),
        notes=report.notes,
    )


def _guarded_session_id(session_id: str) -> str:
    """入口层会话 id 二次校验（fail-closed，防止直接调用路径越界）。"""
    if not is_valid_session_id(session_id):
        raise ConsoleOperationError(HttpErrorCode.INVALID_SESSION_ID, "session id is invalid")
    return session_id


def _project_messages(messages: list[Message]) -> tuple[list[SessionMessage], bool]:
    """投影可展示历史（仅 user / 非空 assistant），超上限时截尾返回并标记 ``truncated=True``。"""
    projected: list[SessionMessage] = []
    for message in messages:
        if message.role is Role.USER:
            projected.append(SessionMessage(role="user", text=message.content))
        elif message.role is Role.ASSISTANT and message.content.strip():
            projected.append(SessionMessage(role="assistant", text=message.content))
    truncated = len(projected) > MAX_SESSION_MESSAGES_IN_RESPONSE
    return projected[-MAX_SESSION_MESSAGES_IN_RESPONSE:], truncated


def _session_entry(meta: SessionMetadata) -> SessionEntryResponse:
    return SessionEntryResponse(
        session_id=meta.session_id,
        title=meta.title,
        message_count=meta.message_count,
        version=meta.version,
        updated_at=meta.updated_at,
        unreadable=meta.unreadable,
    )


class _ProjectRuntime:
    """单个项目的运行时切片：路径派生、会话存储与可选运行入口（受项目上限天然有界）。"""

    __slots__ = ("executor", "paths", "root", "sessions")

    def __init__(
        self,
        *,
        root: Path,
        paths: WorkspacePaths,
        sessions: SessionStore,
        executor: HttpAgentHandler | None,
    ) -> None:
        self.root = root
        self.paths = paths
        self.sessions = sessions
        self.executor = executor


class HttpProjectConsole:
    """网页控制台入口层适配器：承载项目注册表、会话面、项目内运行、配置读写与目录选择。

    网络层只见不透明项目 id 与协议模型；所有路径派生、会话 I/O、配置写闸门与运行时缓存失效均单点收口于此。
    """

    def __init__(
        self,
        workspace: Path,
        *,
        projects_file: str | None = None,
        runs: HttpRunService | None = None,
        handler_factory: ProjectHandlerFactory | None = None,
        write_enabled: bool = False,
        global_setting_file: str | Path | _AutoGlobalSetting | None = AUTO_GLOBAL_SETTING,
        dialog_backend: str = "none",
    ) -> None:
        self.registry = default_project_registry(workspace, projects_file)
        self.workspace = workspace
        # 「操作中」同步标记闸：先于在途检查落位，与 start_project_run 守卫合围消除跨 await TOCTOU。
        self._removing_projects: set[str] = set()
        self._deleting_sessions: set[tuple[str, str]] = set()
        self._runs = runs
        self._handler_factory = handler_factory
        self._runtimes: dict[str, _ProjectRuntime] = {}
        self.write_enabled = write_enabled
        self.global_setting_file = resolve_global_setting_file(global_setting_file)
        self._picker = DirectoryPicker(dialog_backend)
        self._config_generations: dict[str, int] = {}
        if write_enabled:
            safe_log(
                logger,
                logging.WARNING,
                "Config write channel enabled (HTTP_CONSOLE_WRITE_ENABLED): anyone who can reach this "
                "port can modify the project .env. This entry has no authentication and is not a "
                "security boundary.",
            )
            click.echo(
                "[http] WARNING: config write channel is ENABLED — anyone who can reach this port can "
                "modify the project .env (no authentication, not a security boundary)",
                err=True,
            )

    # ── 项目 ──

    async def list_projects(self) -> ProjectListResponse:
        entries = await asyncio.to_thread(self.registry.list)
        return ProjectListResponse(projects=[ProjectEntryResponse(**entry.model_dump()) for entry in entries])

    async def register_project(self, request: ProjectRegisterRequest) -> ProjectEntryResponse:
        try:
            entry = await asyncio.to_thread(self.registry.register, request.path, request.name)
        except ProjectRegistryError as exc:
            raise ConsoleOperationError(exc.code, str(exc)) from exc
        return ProjectEntryResponse(**entry.model_dump())

    async def rename_project(self, project_id: str, request: ProjectRenameRequest) -> ProjectEntryResponse:
        try:
            entry = await asyncio.to_thread(self.registry.rename, project_id, request.name)
        except ProjectRegistryError as exc:
            raise ConsoleOperationError(exc.code, str(exc)) from exc
        return ProjectEntryResponse(**entry.model_dump())

    async def project_has_inflight_run(self, project_id: str) -> bool:
        """该项目是否有在途运行（单点事实取自注入的运行服务）。"""
        return self._runs is not None and self._runs.has_inflight_run(project_id=project_id)

    async def remove_project(self, project_id: str) -> None:
        try:
            await asyncio.to_thread(self.registry.remove, project_id)
        except ProjectRegistryError as exc:
            raise ConsoleOperationError(exc.code, str(exc)) from exc
        self._runtimes.pop(project_id, None)

    async def remove_project_checked(self, project_id: str) -> None:
        """在途检查与移除合并执行：先同步置移除标记，与 ``start_project_run`` 合围消除 TOCTOU。"""
        self._removing_projects.add(project_id)
        try:
            if project_id != "default" and await self.project_has_inflight_run(project_id):
                raise ConsoleOperationError(HttpErrorCode.PROJECT_BUSY, "project has a run in progress")
            await self.remove_project(project_id)
        finally:
            self._removing_projects.discard(project_id)

    # ── 会话与项目内运行 ──

    async def list_sessions(self, project_id: str) -> SessionListResponse:
        """列出项目会话（时间降序），损坏文件保留并标 ``unreadable=true``。"""
        runtime = await self._runtime_for(project_id)
        items = await asyncio.to_thread(runtime.sessions.list_metadata)
        counted = await asyncio.to_thread(runtime.sessions.count_sessions)
        return SessionListResponse(
            sessions=[_session_entry(item) for item in items],
            total=max(counted, len(items)),
        )

    async def create_session(self, project_id: str, request: SessionCreateRequest) -> SessionEntryResponse:
        """新建空会话（uuid4 保证不复用既有 id）。"""
        runtime = await self._runtime_for(project_id)
        session_id = uuid.uuid4().hex
        try:
            meta = await asyncio.to_thread(runtime.sessions.create, session_id, title=request.title)
        except ValueError as exc:
            raise ConsoleOperationError(HttpErrorCode.INVALID_REQUEST, "session title is invalid") from exc
        except SessionConflictError as exc:
            raise ConsoleOperationError(HttpErrorCode.SESSION_CONFLICT, str(exc)) from exc
        return _session_entry(meta)

    async def get_session(self, project_id: str, session_id: str) -> SessionDetailResponse:
        """读取单个会话历史与最近一次运行状态（以会话文件为唯一权威）。"""
        runtime = await self._runtime_for(project_id)
        sid = _guarded_session_id(session_id)
        store = runtime.sessions
        try:
            meta = await asyncio.to_thread(store.load_metadata, sid)
        except SessionUnreadableError as exc:
            raise ConsoleOperationError(HttpErrorCode.SESSION_UNREADABLE, "session file cannot be parsed") from exc
        if meta is None:
            raise ConsoleOperationError(HttpErrorCode.UNKNOWN_SESSION, f"no session {sid!r}")
        messages, truncated = _project_messages(await asyncio.to_thread(store.load, sid))
        if meta.message_count is not None and not messages and meta.message_count > 0:
            # 元数据非空但消息条目解析为空：视为文件损坏，避免误呈空会话。
            raise ConsoleOperationError(HttpErrorCode.SESSION_UNREADABLE, "session file cannot be parsed")
        run_id, status = self._run_state(project_id, sid)
        return SessionDetailResponse(
            session_id=sid,
            title=meta.title,
            version=meta.version,
            messages=messages,
            messages_truncated=truncated,
            run_id=run_id,
            status=status,
        )

    async def rename_session(
        self, project_id: str, session_id: str, request: SessionRenameRequest
    ) -> SessionEntryResponse:
        """就地改标题；``fingerprint`` 不符返回 ``session_conflict``。"""
        runtime = await self._runtime_for(project_id)
        sid = _guarded_session_id(session_id)
        try:
            meta = await asyncio.to_thread(
                runtime.sessions.rename, sid, request.title, expected_version=request.fingerprint
            )
        except SessionNotFoundError as exc:
            raise ConsoleOperationError(HttpErrorCode.UNKNOWN_SESSION, f"no session {sid!r}") from exc
        except SessionUnreadableError as exc:
            raise ConsoleOperationError(HttpErrorCode.SESSION_UNREADABLE, "session file cannot be parsed") from exc
        except SessionConflictError as exc:
            raise ConsoleOperationError(HttpErrorCode.SESSION_CONFLICT, str(exc)) from exc
        return _session_entry(meta)

    async def delete_session(self, project_id: str, session_id: str) -> None:
        """删除会话文件；存在在途运行时返回 ``session_busy``（同步删除标记防 TOCTOU）。"""
        runtime = await self._runtime_for(project_id)
        sid = _guarded_session_id(session_id)
        key = (project_id, sid)
        if key in self._deleting_sessions:
            raise ConsoleOperationError(HttpErrorCode.SESSION_BUSY, "session is being deleted")
        self._deleting_sessions.add(key)
        try:
            if self._runs is not None and self._runs.has_inflight_run(project_id=project_id, session_id=sid):
                raise ConsoleOperationError(HttpErrorCode.SESSION_BUSY, "session is in use by an in-flight run")
            if not await asyncio.to_thread(runtime.sessions.delete, sid):
                raise ConsoleOperationError(HttpErrorCode.UNKNOWN_SESSION, f"no session {sid!r}")
        finally:
            self._deleting_sessions.discard(key)

    async def start_project_run(self, project_id: str, request: ProjectRunRequest) -> ProjectRunResponse:
        """在项目内创建一次运行；返回的 ``run_id`` 复用既有 SSE / 取消端点。"""
        if project_id in self._removing_projects:
            raise ConsoleOperationError(HttpErrorCode.PROJECT_BUSY, "project is being removed")
        runtime = await self._runtime_for(project_id)
        if self._runs is None or runtime.executor is None:
            raise ConsoleOperationError(
                HttpErrorCode.PROJECT_UNAVAILABLE, "this server has no run entry for the project"
            )
        session_id = await asyncio.to_thread(self._resolve_session, runtime, request.session_id)
        # 构建运行时和解析会话都可能让出执行权。受理前复核，不能把已解析的会话转给新目标。
        if project_id in self._removing_projects:
            raise ConsoleOperationError(HttpErrorCode.PROJECT_BUSY, "project is being removed")
        self._require_available_root(project_id, runtime)
        if (project_id, session_id) in self._deleting_sessions:
            raise ConsoleOperationError(HttpErrorCode.SESSION_BUSY, "session is being deleted")
        # 删除可能已完成并撤掉标记。复核选中的文件，直到 start_run 同步建档前不让出执行权。
        if not runtime.sessions.path_for(session_id).is_file():
            raise ConsoleOperationError(HttpErrorCode.UNKNOWN_SESSION, f"no session {session_id!r}")
        executor = functools.partial(runtime.executor, session_id=session_id)
        try:
            record = await self._runs.start_run(
                request.prompt,
                executor=executor,
                project_id=project_id,
                session_id=session_id,
            )
        except HttpRunConflictError as exc:
            raise ConsoleOperationError(exc.code, str(exc)) from exc
        await asyncio.to_thread(self._touch, project_id)
        return ProjectRunResponse(run_id=record.run_id, session_id=session_id, status=record.status)

    # ── 提交前置探测 ──

    async def check_project(self, project_id: str) -> None:
        """WS 提交前置探测：校验项目在表且目录可用，不构建运行时也不求解配置。"""
        self._require_available_root(project_id)

    # ── 配置可见性 ──

    async def get_project_config(self, project_id: str) -> ProjectConfigResponse:
        """求解并返回项目的有效配置报表（只读，凭证掩码；经线程池卸载避免阻塞事件循环）。"""
        runtime = await self._runtime_for(project_id)
        report = await asyncio.to_thread(
            build_config_report, runtime.paths.env_file, global_setting_file=self.global_setting_file
        )
        return _config_response(project_id, report, write_enabled=self.write_enabled)

    # ── 配置写入 ──

    async def update_project_config(self, project_id: str, request: ConfigWriteRequest) -> ConfigWriteResponse:
        """执行项目配置写入：先判写闸门，再走 ``apply_config_write``、记统一审计并使运行时缓存失效。"""
        if not self.write_enabled:
            raise ConsoleOperationError(
                HttpErrorCode.WRITE_DISABLED,
                "config writing is disabled; enable HTTP_CONSOLE_WRITE_ENABLED when starting the service",
            )
        runtime = await self._runtime_for(project_id)
        try:
            result = await asyncio.to_thread(
                apply_config_write,
                [ConfigChange(key=change.key, value=change.value) for change in request.changes],
                env_file=runtime.paths.env_file,
                backups_dir=runtime.paths.config_backups,
                audit_dir=runtime.paths.console_dir,
                write_enabled=True,
                expected_fingerprint=request.fingerprint,
                global_setting_file=self.global_setting_file,
            )
        except ConfigWriteRejection as exc:
            raise ConsoleOperationError(exc.code, str(exc)) from exc
        # 跨操作统一留痕（不记录配置值，仅记指纹与变更键）；审计落运行态数据根。
        record_operation(
            operation="config.write",
            target=f"project:{project_id}",
            before={"fingerprint": request.fingerprint, "keys": [change.key for change in request.changes]},
            after={"fingerprint": result.fingerprint, "keys": list(result.keys)},
            state_dir=runtime.paths.data_root,
        )
        self._invalidate_runtime(project_id)
        return await asyncio.to_thread(self._write_response, project_id, runtime, result)

    def _write_response(
        self, project_id: str, runtime: _ProjectRuntime, result: ConfigWriteResult
    ) -> ConfigWriteResponse:
        """写后按同一求解器回读变更条目，保证来源与可写性口径同源。"""
        report = build_config_report(runtime.paths.env_file, global_setting_file=self.global_setting_file)
        items = {item.key: item for item in report.items}
        return ConfigWriteResponse(
            project_id=project_id,
            fingerprint=result.fingerprint,
            backup=result.backup,
            audit_recorded=result.audit_recorded,
            changes=tuple(_config_item_response(items[key]) for key in result.keys if key in items),
            notes=() if result.audit_recorded else ("audit_not_recorded",),
            labels=dict(LABELS),
        )

    def config_generation(self, project_id: str) -> int:
        """该项目的配置代（每次成功写入 +1，供观测下一次运行生效语义）。"""
        return self._config_generations.get(project_id, 0)

    def _invalidate_runtime(self, project_id: str) -> None:
        """递增配置代并丢弃该项目运行时缓存，不影响已在途的运行。"""
        self._config_generations[project_id] = self._config_generations.get(project_id, 0) + 1
        self._runtimes.pop(project_id, None)

    # ── 原生目录选择 ──

    async def pick_directory(self) -> DirectoryPickResponse:
        """在服务端所在机器弹出原生目录选择窗口（返回值仅作登记输入，仍走项目登记校验）。"""
        try:
            path = await self._picker.pick()
        except DialogBusyError as exc:
            raise ConsoleOperationError(HttpErrorCode.DIALOG_BUSY, "a directory dialog is already open") from exc
        except DialogUnavailableError as exc:
            raise ConsoleOperationError(HttpErrorCode.DIALOG_UNAVAILABLE, str(exc)) from exc
        return DirectoryPickResponse(path=path, cancelled=path is None, backend=self._picker.backend)

    # ── 内部 ──

    def _project_entry(self, project_id: str) -> ProjectEntry:
        entry = self.registry.find(project_id)
        if entry is None:
            raise ConsoleOperationError(HttpErrorCode.UNKNOWN_PROJECT, f"no project {project_id!r}")
        return entry

    def _require_available_root(self, project_id: str, runtime: _ProjectRuntime | None = None) -> Path:
        """登记时已规范化路径，不能跟随后来替换的符号链接切换项目。"""
        entry = self._project_entry(project_id)
        if not entry.available:
            raise ConsoleOperationError(HttpErrorCode.PROJECT_UNAVAILABLE, f"project {project_id!r} is unavailable")
        root = Path(entry.path)
        try:
            current = root.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ConsoleOperationError(HttpErrorCode.PROJECT_UNAVAILABLE, "project workspace unavailable") from exc
        if current != root or (runtime is not None and (runtime.root != root or runtime.paths.root != root)):
            raise ConsoleOperationError(HttpErrorCode.PROJECT_UNAVAILABLE, "project workspace changed")
        return root

    async def _runtime_for(self, project_id: str) -> _ProjectRuntime:
        """解析并缓存项目运行时；首次构建经线程池卸载，避免阻塞事件循环。"""
        runtime = self._runtimes.get(project_id)
        root = self._require_available_root(project_id, runtime)
        if runtime is None:

            def _build() -> _ProjectRuntime:
                paths = WorkspacePaths.from_root(root)
                if paths.root != root:
                    raise ConsoleOperationError(HttpErrorCode.PROJECT_UNAVAILABLE, "project workspace changed")
                sessions = SessionStore(str(paths.sessions))
                executor = self._handler_factory(paths, sessions) if self._handler_factory is not None else None
                return _ProjectRuntime(root=root, paths=paths, sessions=sessions, executor=executor)

            # 并发首建可能重复一次（后者覆盖前者），构建幂等故不加锁。
            runtime = await asyncio.to_thread(_build)
            self._require_available_root(project_id, runtime)
            self._runtimes[project_id] = runtime
        return runtime

    def _resolve_session(self, runtime: _ProjectRuntime, requested: str | None) -> str:
        """项目径的会话解析：委托 :func:`resolve_session`（与缺省径同一口径）。"""
        return resolve_session(runtime.sessions, requested)

    def _run_state(self, project_id: str, session_id: str) -> tuple[str | None, RunStatus | None]:
        if self._runs is None:
            return None, None
        return self._runs.session_run_state(session_id, project_id=project_id)

    def _touch(self, project_id: str) -> None:
        """尽力更新「最近打开」时间；失败绝不影响本次请求（注册表可能刚好被外部改动）。"""
        try:
            self.registry.touch(project_id)
        except (ProjectRegistryError, OSError) as exc:
            safe_log(logger, logging.WARNING, "Unable to touch project %s: %s", project_id, exc)
