"""``heagent http-server`` 子命令与 HTTP/WS 服务装配（入口层组合根）。

分层：入口层（``heagent/cli/``），负责读取配置、装配 HTTP/WS listener 与注册 Click 命令；
``network/`` 层不反向依赖本模块。

两条边界：HTTP/WS 服务与 CLI 共用同一 asyncio 生命周期；CLI 覆盖仅作用于本次实例，不写回
``Settings`` 单例。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, NoReturn

import click

from heagent.cli.display import _current_version, echo_sandbox_hint, echo_web_entry_overrides
from heagent.cli.errors import ANCHOR_CLI_ERRORS, with_command_hints
from heagent.cli.http_config import (
    _reject_non_finite,
    build_server_config,
    build_ws_server_config,
    build_ws_servers,
)
from heagent.cli.http_console import HttpAgentHandler, HttpProjectConsole
from heagent.cli.http_project import _project_channel, _project_console, _project_env_declares
from heagent.cli.http_status import _effective_sandbox_backend, bind_status_source, build_status_source
from heagent.cli.run_history import run_detail_source, run_history_source
from heagent.cli.wiring import _build_provider, load_startup_settings
from heagent.config import WS_AUTH_TOKEN_KEY, Settings
from heagent.engine.tasks import default_task_registry
from heagent.network.exposure import exposure_warning
from heagent.network.http_server import (
    HttpDependencyError,
    HttpRunService,
    HttpServer,
    HttpStartupError,
    RegistryTaskSource,
)
from heagent.network.ws_host import CLI_WS_PATH, WsConfigError, WsServer, WsServerConfig, WsStartupError
from heagent.pub.safe_logging import safe_log
from heagent.pub.workspace import WorkspacePaths

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)


def _ws_url(server: WsServer) -> str:
    """WS listener 的公告 URL（TLS 配齐即 ``wss``）。"""
    scheme = "wss" if server.config.tls_enabled else "ws"
    return f"{scheme}://{server.address}"


def _host_execution_note(config: WsServerConfig, sandbox_backend: str | None) -> str:
    """非容器后端且接受远程提交时追加宿主执行提示，其余情况返回空串。

    与 ``_ws_access_note``、``_announce_ws_listeners`` 共享单一事实源；只读 listener 不可提交 run，故不出提示。
    """
    backend = (sandbox_backend or "").strip()
    if not backend or backend == "docker" or config.mode not in ("external", "lan") or config.readonly:
        return ""
    return f"; sandbox={backend}: remote runs execute on the HOST"


def _http_access_note(address: str) -> str:
    """按实际绑定地址派生 HTTP web UI 访问口径。"""
    host = address.rsplit(":", 1)[0].strip("[]")
    if host in {"127.0.0.1", "::1", "localhost"}:
        return "(local only; no authentication)"
    return "(NOT loopback-bound; no authentication — firewall it or front a reverse proxy)"


def _ws_access_note(config: WsServerConfig, sandbox_backend: str | None = None) -> str:
    """公告里的访问口径：本地免 token / 本地强制 token / 对外 token；只读与非容器宿主执行另标。"""
    suffix = "; read-only" if config.readonly else ""
    host_note = _host_execution_note(config, sandbox_backend)
    if config.requires_auth:
        transport = "TLS" if config.tls_enabled else "PLAINTEXT"
        label = "external mode" if config.mode == "external" else "local mode (WS_LOCAL_AUTH_ENABLED)"
        return f"({label}; Bearer token required; {transport}{suffix}{host_note})"
    return f"(run & CLI WebSocket entry; local only; no authentication{suffix}{host_note})"


async def _drain_auto_resume_tasks() -> int:
    """退出前取消并收尾后台自动续跑任务；关停期 fail-safe（异常只记 WARNING，不外抛）。

    延迟导入 ``run_lifecycle``：避免入口层常驻整个运行栈，并保持测试对 ``drain_auto_resume_tasks`` 的桩缝。
    """
    try:
        from heagent.agent.run_lifecycle import drain_auto_resume_tasks  # noqa: PLC0415

        return await drain_auto_resume_tasks()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("auto-resume drain at shutdown failed (%s: %s)", type(exc).__name__, exc)
        return 0


async def _start_listeners(http_server: HttpServer | None, ws_servers: tuple[WsServer, ...]) -> None:
    """顺序启动 HTTP 与所有 WS listener；任一 WS 启动失败时逆序回滚已启动的全部，不留半启动状态。"""
    if http_server is not None:
        await http_server.start()
    started: list[WsServer] = []
    try:
        for ws_server in ws_servers:
            await ws_server.start()
            started.append(ws_server)
    except BaseException:
        for ws_server in reversed(started):
            await ws_server.close()
        if http_server is not None:
            await http_server.close()
        raise


async def _close_listeners(http_server: HttpServer | None, ws_servers: tuple[WsServer, ...]) -> None:
    """固定顺序关停：先关 HTTP（排空在途运行到终态），再并发关所有 WS（收尾残余订阅与 listener）。"""
    if http_server is not None:
        await http_server.close()
    await asyncio.gather(*(ws_server.close() for ws_server in ws_servers))


async def _serve_web(
    http_server: HttpServer | None, ws_servers: tuple[WsServer, ...], sandbox_backend: str | None = None
) -> None:
    """启动 HTTP 与 WS listener 并运行到取消 / 关闭。"""
    await _start_listeners(http_server, ws_servers)
    if http_server is not None:
        click.echo(
            f"[http] listening on http://{http_server.address}  (open this URL in a browser; no authentication)",
            err=True,
        )
    for ws_server in ws_servers:
        click.echo(
            f"[ws] listening on {_ws_url(ws_server)}  {_ws_access_note(ws_server.config, sandbox_backend)}",
            err=True,
        )
    http_serve = [] if http_server is None else [http_server.serve_forever()]
    try:
        await asyncio.gather(*http_serve, *(ws_server.serve_forever() for ws_server in ws_servers))
    finally:
        try:
            await _close_listeners(http_server, ws_servers)
        finally:
            # 内层 finally：关停任一步抛错都不能跳过 drain，确保盘上 auto_resume 标记被清理。
            await _drain_auto_resume_tasks()


class EmbeddedHttpService:
    """默认 CLI 内嵌网页入口的生命周期单元（同进程管理 HTTP + WS listener）。

    - ``start()``：按序启动并回滚失败、起后台 serve 任务、向 stderr 公告实际地址；
    - ``close()``：幂等且有界，先 HTTP 后 WS，最后在 finally 中 drain 后台自动续跑任务；
    - ``failure``：任一 serve 循环意外退出时的首个异常，供交互循环及时感知，避免假可用。
    """

    def __init__(
        self,
        http_server: HttpServer | None,
        ws_servers: WsServer | tuple[WsServer, ...],
        *,
        cli_hub: Any | None = None,
        notification_hub: Any | None = None,
        sandbox_backend: str | None = None,
    ) -> None:
        self._http = http_server
        self._sandbox_backend = sandbox_backend
        self._ws_servers: tuple[WsServer, ...] = (
            (ws_servers,) if isinstance(ws_servers, WsServer) else tuple(ws_servers)
        )
        self._cli_hub = cli_hub
        self._notification_hub = notification_hub
        self._tasks: list[asyncio.Task[None]] = []
        self._failure: BaseException | None = None
        self._closed = False

    @property
    def address(self) -> str:
        """HTTP listener 实际监听地址；HTTP 禁用时抛 ``RuntimeError``。"""
        if self._http is None:
            raise RuntimeError("HTTP listener is disabled (HTTP_ENABLED=false or --no-http)")
        return self._http.address

    @property
    def ws_servers(self) -> tuple[WsServer, ...]:
        """所有已装配的 WS listener（``[0]`` 为主 listener）。"""
        return self._ws_servers

    @property
    def ws_address(self) -> str:
        """主 WS listener 实际监听地址；WS 禁用时抛 ``RuntimeError``。"""
        if not self._ws_servers:
            raise RuntimeError("WS listener is disabled (WS_ENABLED=false or --no-ws)")
        return self._ws_servers[0].address

    @property
    def cli_hub(self) -> Any | None:
        """CLI 旁路中枢（未开启或非回环跳过时为 ``None``）。"""
        return self._cli_hub

    @property
    def notification_hub(self) -> Any | None:
        """cron 结果通知中枢（未开启推送或无 WS listener 时为 ``None``）。"""
        return self._notification_hub

    @property
    def is_dormant(self) -> bool:
        """两条入口均未装配（零监听的休眠服务）。"""
        return self._http is None and not self._ws_servers

    @property
    def failure(self) -> BaseException | None:
        """serve 循环意外结束时的首个异常；正常运行时或正常关闭后为 ``None``。"""
        return self._failure

    async def start(self) -> None:
        """启动 HTTP 与所有 WS listener 并进入后台服务循环；任一失败时回滚已启动项。"""
        await _start_listeners(self._http, self._ws_servers)
        self._tasks = [
            *(
                [asyncio.create_task(self._http.serve_forever(), name="heagent-http-serve")]
                if self._http is not None
                else []
            ),
            *(
                asyncio.create_task(ws_server.serve_forever(), name=f"heagent-ws-serve-{index}")
                for index, ws_server in enumerate(self._ws_servers)
            ),
        ]
        for task in self._tasks:
            task.add_done_callback(self._on_serve_done)
        if self._http is not None:
            click.echo(
                f"[http] web UI: http://{self.address}  {_http_access_note(self.address)}",
                err=True,
            )
        for ws_server in self._ws_servers:
            click.echo(
                f"[ws] event stream: {_ws_url(ws_server)}  {_ws_access_note(ws_server.config, self._sandbox_backend)}",
                err=True,
            )
        if self._cli_hub is not None:
            # 旁路只挂在本地 listener 上，公告指向实际承载它的那条。
            host_server = next(
                (server for server in self._ws_servers if server.cli_hub is not None),
                self._ws_servers[0],
            )
            click.echo(
                f"[ws] CLI event stream (read-only): {_ws_url(host_server)}{CLI_WS_PATH}"
                f"  {_ws_access_note(host_server.config, self._sandbox_backend)}",
                err=True,
            )

    def _on_serve_done(self, task: asyncio.Task[None]) -> None:
        """serve 循环收尾回调：仅意外结束时记 ERROR 并暴露给所有者。"""
        if task.cancelled():
            return
        error = task.exception()
        if error is None:
            return
        if self._closed:
            safe_log(logger, logging.WARNING, "%s ended during shutdown: %s", task.get_name(), error)
            return
        if self._failure is None:
            self._failure = error
        safe_log(logger, logging.ERROR, "%s stopped unexpectedly: %s", task.get_name(), error)

    async def close(self, *, drain_auto_resume: bool = True) -> None:
        """停止所有 listener、回收 serve 任务并按需 drain 后台自动续跑任务（幂等、有界）。

        ``drain_auto_resume=False`` 仅用于单次入口（``heagent run``）：它先关本服务再 ``settle``
        等续跑自然收尾，两者互斥，传 ``False`` 把收尾责任显式移交给调用方。
        """
        if self._closed:
            # 早退安全网：要求 drain 且首调为 False 后被中断留有残滞时补收；集合已空时为 no-op。
            if drain_auto_resume:
                await _drain_auto_resume_tasks()
            return
        self._closed = True
        try:
            await _close_listeners(self._http, self._ws_servers)
            tasks, self._tasks = self._tasks, []
            timeouts = [s.config.shutdown_timeout for s in self._ws_servers]
            if self._http is not None:
                timeouts.append(self._http.config.shutdown_timeout)
            budget = max(timeouts, default=5.0) + 1.0
            for task in tasks:
                if task is None or task is asyncio.current_task():
                    continue
                try:
                    await asyncio.wait_for(task, timeout=budget)
                except TimeoutError:
                    safe_log(
                        logger, logging.WARNING, "%s did not stop within %.1fs; cancelling", task.get_name(), budget
                    )
                    task.cancel()
                    with contextlib.suppress(Exception):
                        await task
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    safe_log(logger, logging.WARNING, "%s ended while closing: %s", task.get_name(), exc)
        finally:
            if drain_auto_resume:
                await _drain_auto_resume_tasks()

    async def __aenter__(self) -> EmbeddedHttpService:
        await self.start()
        return self

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None:
        await self.close()


class _WebStack(NamedTuple):
    """HTTP + WS 共享装配结果：两个入口（内嵌服务 / ``http-server``）共用同一套对象图。"""

    http_server: HttpServer | None
    ws_servers: tuple[WsServer, ...]
    cli_hub: Any | None
    notification_hub: Any | None
    sandbox_backend: str | None


def _status_source_for(
    *,
    settings: Settings,
    config: Any,
    run_service: HttpRunService | None,
    task_registry: Any,
    workspace: WorkspacePaths,
    executor: Any | None,
    sandbox_backend: str | None,
    enabled: bool,
) -> Any:
    """构造 ``GET /api/status`` 数据源（使用启动期实际生效的沙箱档位与 provider）。"""
    return build_status_source(
        version=_current_version(),
        max_inflight_runs=config.max_inflight_runs,
        run_service=run_service,
        task_registry=task_registry,
        settings=settings,
        sandbox_backend=sandbox_backend,
        provider=getattr(executor, "provider", None),
        workspace_root=str(workspace.root),
        enabled=enabled,
    )


def _registered_project_roots(console: HttpProjectConsole) -> Callable[[], list[Path]]:
    """返回已注册项目（除 default 外）的根目录懒查询，供 run 详情回填与事件回放做第二层查找。"""

    def roots() -> list[Path]:
        return [Path(entry.path) for entry in console.registry.list() if not entry.is_default]

    return roots


def _http_listener_for(
    *,
    config: Any,
    settings: Settings,
    workspace: WorkspacePaths,
    run_service: HttpRunService | None,
    status_source: Any,
    task_registry: Any,
    enabled: bool,
    handler_factory: Any,
    dialog_backend: str = "auto",
    console: HttpProjectConsole | None = None,
) -> HttpServer | None:
    """装配 HTTP listener；注入 ``console`` 时原样复用，保证 HTTP 面板与 WS 项目通道共享状态。"""
    if not enabled:
        return None
    if console is None:
        console = _project_console(
            settings=settings,
            workspace=workspace,
            run_service=run_service,
            handler_factory=handler_factory,
            dialog_backend=dialog_backend,
        )
    project_roots = _registered_project_roots(console)
    return HttpServer(
        config,
        version=_current_version(),
        run_service=run_service,
        console=console,
        tasks=RegistryTaskSource(task_registry),
        history=run_history_source(workspace.root, extra_roots=project_roots),
        detail=run_detail_source(workspace.root, extra_roots=project_roots),
        status=status_source,
    )


def _assemble_web_stack(
    *,
    settings: Settings,
    config: Any,
    workspace: WorkspacePaths,
    executor: Any | None,
    handler_factory: Any,
    http_enabled: bool,
    ws_enabled: bool,
    fallback_backend: str | None,
    dialog_backend: str = "auto",
    cli_bypass: bool | None = None,
    push_enabled: bool | None = None,
    ws_host: str | None = None,
    ws_port: int | None = None,
    ws_max_connections: int | None = None,
) -> _WebStack:
    """装配完整 HTTP + WS 对象图并完成状态来源晚绑定。

    两条约束：
    - ``console`` 先于 listener 构造，HTTP 控制台与 WS 项目通道共用同一实例；
    - ``status_source`` 在 ``HttpServer`` 前构造、在 ``build_ws_servers`` 后 ``bind_ws`` 晚绑定。
    """
    run_service = HttpRunService(config, executor) if executor is not None else None
    task_registry = default_task_registry()
    effective_backend = _effective_sandbox_backend(executor) or fallback_backend
    status_source = _status_source_for(
        settings=settings,
        config=config,
        run_service=run_service,
        task_registry=task_registry,
        workspace=workspace,
        executor=executor,
        sandbox_backend=effective_backend,
        enabled=http_enabled,
    )
    console = _project_console(
        settings=settings,
        workspace=workspace,
        run_service=run_service,
        handler_factory=handler_factory,
        dialog_backend=dialog_backend,
    )
    http_server = _http_listener_for(
        config=config,
        settings=settings,
        workspace=workspace,
        run_service=run_service,
        status_source=status_source,
        task_registry=task_registry,
        enabled=http_enabled,
        handler_factory=handler_factory,
        dialog_backend=dialog_backend,
        console=console,
    )
    ws_servers, cli_hub = build_ws_servers(
        settings,
        run_service=run_service,
        cli_bypass=cli_bypass,
        enabled=ws_enabled,
        push_enabled=push_enabled,
        host=ws_host,
        port=ws_port,
        max_connections=ws_max_connections,
        project_service=_project_channel(console),
        sandbox_backend=effective_backend,
    )
    notification_hub = ws_servers[0].notification_hub if ws_servers else None
    bind_status_source(
        status_source, ws_servers, http_server=http_server, cli_hub=cli_hub, notification_hub=notification_hub
    )
    return _WebStack(
        http_server=http_server,
        ws_servers=ws_servers,
        cli_hub=cli_hub,
        notification_hub=notification_hub,
        sandbox_backend=effective_backend,
    )


def build_http_service(
    settings: Settings,
    *,
    executor: Any | None = None,
    http_enabled: bool | None = None,
    ws_enabled: bool | None = None,
    dialog_backend: str = "auto",
) -> EmbeddedHttpService:
    """按 ``Settings`` 构造默认 CLI 的内嵌网页入口（HTTP + WS）。

    ``http_enabled`` / ``ws_enabled`` 为本次进程的显式覆盖（``None`` 沿用配置）；两者均禁用时返回休眠服务。
    ``executor`` 为 ``None`` 时仅提供健康检查与静态页，不注册运行端点。``dialog_backend`` 是控制台
    「选择文件夹」的原生后端（``auto`` / ``tkinter`` / ``powershell`` / ``none``；默认 ``auto``（探测 tkinter 再退 powershell），
    与 ``heagent http-server --dialog-backend`` 同口径）——交互式入口据此把同名选项透传进来。
    """
    config = build_server_config(settings)
    workspace = WorkspacePaths.from_root(getattr(settings, "workspace_root", None) or os.getcwd())
    http_on = settings.http_enabled if http_enabled is None else http_enabled
    ws_on = settings.ws_enabled if ws_enabled is None else ws_enabled
    # 非 HttpAgentHandler（如测试替身）不假装支持多项目派生，项目内运行返回 project_unavailable。
    handler_factory = executor.for_workspace if isinstance(executor, HttpAgentHandler) else None
    stack = _assemble_web_stack(
        settings=settings,
        config=config,
        workspace=workspace,
        executor=executor,
        handler_factory=handler_factory,
        http_enabled=http_on,
        ws_enabled=ws_on,
        fallback_backend=getattr(executor, "sandbox_backend", None),
        dialog_backend=dialog_backend,
    )
    return EmbeddedHttpService(
        stack.http_server,
        stack.ws_servers,
        cli_hub=stack.cli_hub,
        notification_hub=stack.notification_hub,
        sandbox_backend=stack.sandbox_backend,
    )


_HTTP_STARTUP_OPTIONS: tuple[str, ...] = (
    "pick another port: --port <n> (or leave --port unset so auto-find can shift it)",
    "check nothing else is bound to that address: netstat -ano | findstr :<port>",
)
_WS_STARTUP_OPTIONS: tuple[str, ...] = (
    "pick another port: --ws-port <n> (two listeners shift independently)",
    "check the TLS files exist and form a complete cert/key pair",
)


def _announce_ws_listeners(ws_servers: tuple[Any, ...], sandbox_backend: str | None = None) -> None:
    """启动前逐 listener 输出暴露面告警（谁能连、认证态、TLS、非容器宿主执行）。"""
    for ws in ws_servers:
        ws_config = ws.config
        transport = "TLS" if ws_config.tls_enabled else "PLAINTEXT"
        host_note = _host_execution_note(ws_config, sandbox_backend)
        if ws_config.requires_auth:
            label = "external mode" if ws_config.mode == "external" else "local mode (WS_LOCAL_AUTH_ENABLED)"
            click.echo(
                f"[ws] WARNING: exposed on {ws_config.host}:{ws_config.port} "
                f"({label}; Bearer token required; {transport}{host_note})",
                err=True,
            )
        elif ws_config.mode == "lan":
            click.echo(
                f"[ws] WARNING: exposed on {ws_config.host}:{ws_config.port} "
                f"(lan mode; NO authentication; {transport}); any device on this network can drive the agent"
                f"{host_note}",
                err=True,
            )
        else:
            ws_warning = exposure_warning(ws_config.host)
            if ws_warning is not None:
                click.echo(f"[ws] WARNING: {ws_warning}", err=True)
    if any(ws.config.requires_auth and not ws.config.tls_enabled for ws in ws_servers):
        click.echo(
            "[ws] WARNING: auth-enforcing WS mode without TLS (plaintext); "
            "configure WS_TLS_CERT_FILE and WS_TLS_KEY_FILE to serve wss",
            err=True,
        )


_WS_CONFIG_OPTIONS: tuple[str, ...] = (
    "for a plaintext LAN entry bind a private IPv4 and opt in: WS_HOST=<lan-ip> + WS_LAN_NO_AUTH=true",
    "or keep WS_HOST on loopback (127.0.0.1) to stay in local mode",
    "for an auth-enforcing listener put WS_AUTH_TOKEN in ~/.heagent/setting.md (project .env is ignored)",
)
_DEPENDENCY_OPTIONS: tuple[str, ...] = (
    'install the extra: pip install "heagent[http]"',
    "or disable the entry for this run: --no-http / --no-ws",
)

_STARTUP_ERROR_SPECS: tuple[tuple[type[BaseException], str, tuple[str, ...]], ...] = (
    (HttpStartupError, "HTTP server failed to start: ", _HTTP_STARTUP_OPTIONS),
    (WsConfigError, "WS server configuration is invalid: ", _WS_CONFIG_OPTIONS),
    (WsStartupError, "WS server failed to start: ", _WS_STARTUP_OPTIONS),
    (HttpDependencyError, "", _DEPENDENCY_OPTIONS),
)


def embedded_http_error_message(exc: BaseException) -> str | None:
    """把启动/配置/依赖异常转成命令级提示文案；其它异常返回 ``None``（由调用方原样传播）。"""
    for exc_type, prefix, options in _STARTUP_ERROR_SPECS:
        if isinstance(exc, exc_type):
            return with_command_hints(f"{prefix}{exc}", options=options, anchor=ANCHOR_CLI_ERRORS)
    return None


def _raise_startup_error(exc: BaseException) -> NoReturn:
    """把已识别的启动/配置/依赖异常转成 ``click.ClickException`` 退出。"""
    message = embedded_http_error_message(exc)
    if message is None:
        raise exc
    raise click.ClickException(message)


@click.command("http-server")
@click.option(
    "--no-http",
    "no_http",
    is_flag=True,
    default=False,
    help="Do not start the HTTP listener for this process (WS listeners unaffected)",
)
@click.option(
    "--no-ws",
    "no_ws",
    is_flag=True,
    default=False,
    help="Do not start the WebSocket listeners for this process (HTTP listener unaffected)",
)
@click.option(
    "--host",
    default=None,
    help="Bind address (default: HTTP_HOST / 127.0.0.1). This entry is experimental and unsupported on non-loopback networks.",
)
@click.option(
    "--port",
    type=click.IntRange(min=1, max=65535),
    default=None,
    help="Bind port (default: HTTP_PORT / 9101)",
)
@click.option(
    "--max-connections",
    type=click.IntRange(min=1),
    default=None,
    help="Max simultaneous client connections (default: HTTP_MAX_CONNECTIONS / 16)",
)
@click.option(
    "--max-subscribers",
    type=click.IntRange(min=1),
    default=None,
    help="Max SSE subscribers per run; extra ones get 429 rate_limited (default: HTTP_MAX_SUBSCRIBERS / 16)",
)
@click.option(
    "--ws-host",
    default=None,
    help="WS listener bind address (default: WS_HOST / 127.0.0.1)",
)
@click.option(
    "--ws-port",
    type=click.IntRange(min=1, max=65535),
    default=None,
    help="WS listener bind port (default: WS_PORT / 9201)",
)
@click.option(
    "--ws-max-connections",
    type=click.IntRange(min=1),
    default=None,
    help="Max WebSocket connections (per run and CLI hub total; applied to every WS listener; "
    "default: WS_MAX_CONNECTIONS / 16)",
)
@click.option(
    "--max-inflight-runs",
    type=click.IntRange(min=1),
    default=None,
    help="Max concurrent agent runs; extra submissions get run_conflict (default: HTTP_MAX_INFLIGHT_RUNS / 1)",
)
@click.option(
    "--max-total-inflight",
    type=click.IntRange(min=0),
    default=None,
    help="Max concurrent agent runs across ALL projects; 0 = unlimited (default: HTTP_MAX_TOTAL_INFLIGHT / 0)",
)
@click.option(
    "--max-request-bytes",
    type=click.IntRange(min=1),
    default=None,
    help="Max size of one JSON request body in bytes (default: HTTP_MAX_REQUEST_BYTES / 65536)",
)
@click.option(
    "--event-buffer-size",
    type=click.IntRange(min=1),
    default=None,
    help="Max buffered SSE events per run (default: HTTP_EVENT_BUFFER_SIZE / 512)",
)
@click.option(
    "--run-history-size",
    type=click.IntRange(min=1),
    default=None,
    help="Max finished run records kept for SSE replay (default: HTTP_RUN_HISTORY_SIZE / 64)",
)
@click.option(
    "--request-timeout",
    type=click.FloatRange(min=0),
    callback=_reject_non_finite,
    default=None,
    help="Hard ceiling in seconds for one agent run; 0 = unlimited (default: HTTP_REQUEST_TIMEOUT / 0)",
)
@click.option(
    "--idle-timeout",
    type=click.FloatRange(min=0),
    callback=_reject_non_finite,
    default=None,
    help="Seconds without events or an in-flight tool before a run is treated as stalled; 0 = off "
    "(default: HTTP_IDLE_TIMEOUT / 300)",
)
@click.option(
    "--shutdown-timeout",
    type=click.FloatRange(min=0, min_open=True),
    callback=_reject_non_finite,
    default=None,
    help="Seconds to drain in-flight work on shutdown (default: HTTP_SHUTDOWN_TIMEOUT / 5)",
)
@click.option("--model", default=None, help="Model name (default: per-provider setting)")
@click.option("--system", default=None, help="System prompt applied to every run")
@click.option("--max-iterations", type=int, default=None, help="Max agent loop iterations per run")
@click.option("--soul", default=None, help="Path to custom SOUL.md personality file")
@click.option(
    "--sandbox",
    type=click.Choice(["auto", "passthrough", "firejail", "winjob", "docker"]),
    default=None,
    help="Sandbox backend for shell execution (default: auto = probe firejail)",
)
@click.option(
    "--dialog-backend",
    type=click.Choice(["auto", "tkinter", "powershell", "none"]),
    default="auto",
    help="Native folder picker for 'select directory' (default: auto = probe tkinter then "
    "powershell; pass none to disable)",
)
def http_server_cmd(
    no_http: bool,
    no_ws: bool,
    host: str | None,
    port: int | None,
    max_connections: int | None,
    max_subscribers: int | None,
    ws_host: str | None,
    ws_port: int | None,
    ws_max_connections: int | None,
    max_inflight_runs: int | None,
    max_total_inflight: int | None,
    max_request_bytes: int | None,
    event_buffer_size: int | None,
    run_history_size: int | None,
    request_timeout: float | None,
    idle_timeout: float | None,
    shutdown_timeout: float | None,
    model: str | None,
    system: str | None,
    max_iterations: int | None,
    soul: str | None,
    sandbox: str | None,
    dialog_backend: str,
) -> None:
    """Serve the built-in HeAgent web UI over HTTP (experimental; no authentication)."""
    # 函数内导入：console 在模块尾部导入本模块注册命令，模块级导入会成环。
    from heagent.cli.console import _prune_runtime_artifacts, _setup_logging  # noqa: PLC0415
    from heagent.pub.roles import load_agent_roles  # noqa: PLC0415

    _setup_logging()
    settings = load_startup_settings()
    http_on = settings.http_enabled and not no_http
    ws_on = settings.ws_enabled and not no_ws
    if not http_on and not ws_on:
        raise click.ClickException(
            "Both HTTP and WS entries are disabled - nothing to serve "
            "(check HTTP_ENABLED / WS_ENABLED, or drop --no-http / --no-ws); "
            "interactive mode runs fine with both off."
        )
    echo_web_entry_overrides(http_disabled=no_http, ws_disabled=no_ws)
    _prune_runtime_artifacts(settings)
    load_agent_roles()
    echo_sandbox_hint(sandbox or settings.sandbox_backend, settings, install_hint=True)
    provider = _build_provider(settings, model)
    config = build_server_config(
        settings,
        host=host,
        port=port,
        max_connections=max_connections,
        max_subscribers=max_subscribers,
        max_inflight_runs=max_inflight_runs,
        max_total_inflight=max_total_inflight,
        max_request_bytes=max_request_bytes,
        event_buffer_size=event_buffer_size,
        run_history_size=run_history_size,
        request_timeout=request_timeout,
        idle_timeout=idle_timeout,
        shutdown_timeout=shutdown_timeout,
    )
    handler = HttpAgentHandler(
        provider,
        settings,
        system=system,
        max_iterations=max_iterations,
        sandbox_backend=sandbox,
        soul_path=soul,
    )
    if _project_env_declares(WS_AUTH_TOKEN_KEY):
        click.echo(
            f"[ws] WARNING: {WS_AUTH_TOKEN_KEY.upper()} in the project .env is ignored"
            " (the WS token is read only from ~/.heagent/setting.md)",
            err=True,
        )
    workspace = WorkspacePaths.from_root(os.getcwd())
    try:
        # 独立服务无终端轮次与后台 cron 调度器，故关闭 CLI 旁路与通知推送。
        stack = _assemble_web_stack(
            settings=settings,
            config=config,
            workspace=workspace,
            executor=handler,
            handler_factory=handler.for_workspace,
            http_enabled=http_on,
            ws_enabled=ws_on,
            fallback_backend=sandbox or settings.sandbox_backend,
            dialog_backend=dialog_backend,
            cli_bypass=False,
            push_enabled=False,
            ws_host=ws_host,
            ws_port=ws_port,
            ws_max_connections=ws_max_connections,
        )
    except WsConfigError as exc:
        _raise_startup_error(exc)
    if stack.http_server is not None:
        warning = exposure_warning(config.host)
        if warning is not None:
            click.echo(f"[http] WARNING: {warning}", err=True)
    _announce_ws_listeners(stack.ws_servers, stack.sandbox_backend)
    try:
        asyncio.run(_serve_web(stack.http_server, stack.ws_servers, stack.sandbox_backend))
    except KeyboardInterrupt:
        click.echo("[http] stopped", err=True)
    except (HttpStartupError, WsStartupError, HttpDependencyError) as exc:
        _raise_startup_error(exc)


__all__ = [
    "EmbeddedHttpService",
    "HttpAgentHandler",
    "build_http_service",
    "build_server_config",
    "build_ws_server_config",
    "build_ws_servers",
    "embedded_http_error_message",
    "http_server_cmd",
]
