"""单次 / 交互模式执行：REPL 循环、斜杠命令族与内嵌 HTTP 服务挂载点。

分层：入口层，不反向导入 ``console.py``（避免与命令注册成环）；内嵌服务走函数内导入。
测试缝：``_run_prompt`` / ``_run_single`` 保留在本模块，供测试 patch。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import uuid
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

import heagent.tools.builtins  # noqa: F401
from heagent.agent.cancel_runtime import await_in_foreground
from heagent.agent.system_prompt import discard_rule_report
from heagent.cli.chat_input import predict, send_image, terminal_input
from heagent.cli.composition import (
    _build_dream_scheduler,
    _build_event_sink,
    _build_loop,
    _build_soul,
    _extract_routing,
    _prepare_engine,
)
from heagent.cli.display import (
    _echo_status,
    _format_status,
    _LineState,
    _print_stream_event,
    _print_usage,
    echo_cron_result,
    echo_web_entry_overrides,
    show_deferred_work,
    show_tool_activity,
)
from heagent.cli.goal import _goal_runner
from heagent.cli.goal.commands import GOAL_HELP
from heagent.cli.help_view import _render_command_help, _render_help_list
from heagent.cli.progress import EngineToolProgressAdapter, ToolProgress
from heagent.cli.rules_command import RulesCommand
from heagent.cli.slash import SlashRegistry, load_custom_commands
from heagent.cli.terminal import KeyInterruptMonitor
from heagent.cli.wiring import ensure_runtime_config
from heagent.config import Settings, get_settings, global_config_dir
from heagent.context.compressor import compression_progress
from heagent.context.session import SessionStore
from heagent.context.tokens import count_tokens
from heagent.engine.tasks import default_task_registry
from heagent.memory.facts import FactStore
from heagent.memory.profile import ProfileStore
from heagent.providers.router import active_model, display_reason
from heagent.providers.switchable import SwitchableProvider
from heagent.pub.exceptions import ERROR_FAMILIES, BudgetExceeded
from heagent.pub.safe_logging import safe_log
from heagent.pub.types import Message, Role
from heagent.pub.workspace import WorkspacePaths
from heagent.skills import SkillStore
from heagent.skills.skill_store import default_skill_roots
from heagent.tools.builtins.file import file_progress
from heagent.tools.mcp import MCPClientManager

# /mcp prompt 的形状：命令字 + 一个 server 名。
_MCP_PROMPT_ARITY = 2

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from contextlib import AbstractAsyncContextManager

    from heagent.agent.loop import AgentLoop
    from heagent.cli.wiring import CronNotifier
    from heagent.config import ResolvedRuntimeConfig
    from heagent.cron.jobs import JobStore
    from heagent.engine.container import EngineContainer
    from heagent.network.cli_event_hub import CliEventHub
    from heagent.network.http_protocol import CronResultStatus
    from heagent.providers.base import BaseProvider


def _report_mcp_discovery_failures(mcp_manager: object) -> None:
    """MCP 发现阶段失败的结构化呈报（单 server 隔离后仍可见，不隐藏发现错误）。

    manager 无失败时零输出；非 MCPClientManager（nullcontext 场景）不处理。
    """
    if not isinstance(mcp_manager, MCPClientManager):
        return
    for failure in mcp_manager.discovery_failures:
        click.echo(f"[mcp] server '{failure.server}' 连接/发现失败，已隔离：{failure.reason}", err=True)


# 用 contextvar 传递 CLI 旁路中枢：_run_prompt 签名被测试 patch 锁住，且作用域限于本次运行。
_CLI_HUB: ContextVar[CliEventHub | None] = ContextVar("heagent_cli_event_hub", default=None)

logger = logging.getLogger(__name__)


@contextlib.asynccontextmanager
async def _cli_hub_scope(http: Any) -> AsyncIterator[Any]:
    """把内嵌 HTTP 服务的旁路中枢绑定到当前任务的 contextvar；未开启时为 ``None``。"""
    hub = getattr(http, "cli_hub", None)
    token = _CLI_HUB.set(hub) if hub is not None else None
    try:
        yield hub
    finally:
        if token is not None:
            _CLI_HUB.reset(token)


def _hub_call(hub: CliEventHub | None, method: str, *args: Any, **kwargs: Any) -> None:
    """调用旁路中枢方法；任何异常降级为 WARNING，不干扰终端输出与主循环。"""
    if hub is None:
        return
    try:
        getattr(hub, method)(*args, **kwargs)
    except Exception:
        safe_log(logger, logging.WARNING, "cli_ws publish failed: method=%s", method, exc_info=True)


def _build_cron_notifier(service: Any, config: ResolvedRuntimeConfig) -> CronNotifier | None:
    """按 ``cron_push_enabled`` 与 ``cron_echo_to_terminal`` 两个独立开关构造 cron 投递回调。

    两者均关时返回 ``None``；单次调用的异常隔离由 ``wiring._notify`` 负责。
    """
    hub = getattr(service, "notification_hub", None)
    push = bool(config.cron_push_enabled) and hub is not None
    echo = bool(config.cron_echo_to_terminal)
    if bool(config.cron_push_enabled) and hub is None:
        safe_log(
            logger,
            logging.WARNING,
            "cron_push_enabled=true but no notification hub in this process "
            "(WS disabled or --no-ws); cron results will not be pushed",
        )
    if not push and not echo:
        return None

    def _notify(job_id: str, status: CronResultStatus, text: str) -> None:
        if push and hub is not None:
            hub.publish_cron_result(job_id=job_id, status=status, text=text)
        if echo:
            echo_cron_result(job_id, status, text)

    return _notify


def _listener_overrides(no_http: bool, no_ws: bool) -> dict[str, bool | None]:
    """把 ``--no-http`` / ``--no-ws`` 换算为装配覆盖字典（``None`` 表示沿用配置）。"""
    return {"http_enabled": False if no_http else None, "ws_enabled": False if no_ws else None}


@contextlib.asynccontextmanager
async def _embedded_http_service(
    settings: Settings,
    provider: BaseProvider,
    *,
    http_enabled: bool | None = None,
    ws_enabled: bool | None = None,
    dialog_backend: str = "auto",
) -> AsyncIterator[Any]:
    """默认 CLI 的内嵌 HTTP/WS 服务作用域（同进程共享 asyncio 生命周期）。

    启动失败直接抛出，避免「终端可用但网页入口悄悄失效」。
    ``dialog_backend`` 原样透传给网页控制台的「选择文件夹」后端（默认 ``auto`` = 探测 tkinter 再退 powershell，
    与 ``heagent http-server --dialog-backend`` 同口径）。
    函数内导入避免与 ``cli/http`` 成环，并保持 ``heagent.cli.http.build_http_service`` 的测试 patch 缝。
    """
    from heagent.cli.http import build_http_service  # noqa: PLC0415
    from heagent.cli.http_console import HttpAgentHandler  # noqa: PLC0415

    handler = HttpAgentHandler(provider, settings)
    echo_web_entry_overrides(http_disabled=http_enabled is False, ws_disabled=ws_enabled is False)
    async with build_http_service(
        settings,
        executor=handler,
        http_enabled=http_enabled,
        ws_enabled=ws_enabled,
        dialog_backend=dialog_backend,
    ) as service:
        yield service


@contextlib.asynccontextmanager
async def _single_run_progress(engine: EngineContainer, *, json_output: bool) -> AsyncIterator[ToolProgress | None]:
    """单次模式的工具进度作用域；``--json`` 时不装配订阅，确保 stdout JSONL 流干净。"""
    if json_output:
        yield None
        return
    progress = ToolProgress()
    adapter = EngineToolProgressAdapter(progress)
    engine.events.subscribe(adapter)
    try:
        with file_progress(progress.file_bridge.report):
            yield progress
    finally:
        # 先注销订阅再停表，防止收尾期后续事件继续触发计时。
        adapter.detach(engine.events)
        await progress.aclose()


async def _run_single(
    prompt: str,
    provider: BaseProvider,
    system: str | None,
    max_iterations: int,
    soul_path: str | None = None,
    mcp_ctx: AbstractAsyncContextManager[Any] | None = None,
    sandbox_backend: str | None = None,
    plan_mode: bool = False,
    json_output: bool = False,
    sandbox_session_workspace: bool | None = None,
    sandbox_session_keep: bool | None = None,
    no_http: bool = False,
    no_ws: bool = False,
    dialog_backend: str = "auto",
) -> None:
    """执行单次 prompt 并输出结果；``json_output=True`` 时 stdout 仅输出 JSONL 事件流。"""
    settings = get_settings()
    engine, system = _prepare_engine(
        sandbox_backend=sandbox_backend,
        sandbox_session_workspace=sandbox_session_workspace,
        sandbox_session_keep=sandbox_session_keep,
        plan_mode=plan_mode,
        system=system,
        tty_approval=True,
    )

    sink = _build_event_sink(settings, json_output=json_output)
    if sink is not None:
        engine.events.subscribe(sink)

    async with (
        _embedded_http_service(
            settings,
            provider,
            dialog_backend=dialog_backend,
            **_listener_overrides(no_http, no_ws),
        ) as http,
        _cli_hub_scope(http),
        mcp_ctx or contextlib.nullcontext() as mcp_manager,
    ):
        _report_mcp_discovery_failures(mcp_manager)
        hub = _CLI_HUB.get()
        _hub_call(hub, "begin_run")
        loop, _ = _build_loop(
            settings, provider, max_iterations, soul_path, engine=engine, sandbox_backend=sandbox_backend
        )
        try:
            async with _single_run_progress(engine, json_output=json_output):
                # 首次 Ctrl+C 在 asyncio.Runner 下取消主任务而非抛 KI：经 shield 先置取消意图再转交取消（A81）。
                result = await await_in_foreground(loop, loop.run(prompt, system=system))
            if sink is not None and json_output:
                sink.assistant_message(result)
            else:
                click.echo(result)
            _hub_call(hub, "publish_done", result)
            _print_usage(loop.last_usage, model=loop.provider.get_metadata().model)
        except BudgetExceeded as exc:
            click.echo(f"[budget exceeded] {exc.message}", err=True)
            _hub_call(hub, "publish_error", exc.message)
        except ERROR_FAMILIES as exc:
            # 显式列举直接子类，避免新增错误族被根类静默吞掉。
            click.echo(f"[error] {exc.message}", err=True)
            _hub_call(hub, "publish_error", exc.message)
        finally:
            from heagent.agent.run_lifecycle import settle_after_close  # noqa: PLC0415

            try:
                show_tool_activity(loop)
            except Exception as exc:
                safe_log(
                    logger, logging.WARNING, "run tail reporting failed (%s: %s)", type(exc).__name__, str(exc)[:200]
                )
            _hub_call(hub, "end_run")

            def _announce(pending: int) -> None:
                click.echo(f"[auto-resume] waiting for {pending} background task(s) to finish…", err=True)

            await settle_after_close(lambda: http.close(drain_auto_resume=False), announce=_announce)


def _setup_readline() -> None:
    """配置 readline 历史；不可用（如 Windows）时静默跳过。"""
    try:
        import readline  # noqa: PLC0415
    except ImportError:
        return
    config_dir = global_config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    histfile = config_dir / "history"
    with contextlib.suppress(OSError, FileNotFoundError):
        # unused-ignore 兼顾 Windows（缺属性）与 Linux（存在属性）的 strict mypy 检查。
        readline.read_history_file(str(histfile))  # type: ignore[attr-defined, unused-ignore]
    readline.set_history_length(1000)  # type: ignore[attr-defined, unused-ignore]
    import atexit  # noqa: PLC0415

    atexit.register(readline.write_history_file, str(histfile))  # type: ignore[attr-defined, unused-ignore]


def _resolve_session_id(
    session: SessionStore,
    *,
    continue_session: bool = False,
    resume_session: str | None = None,
) -> str:
    """决定本次交互会话的 session_id：指定复用 > 最近会话 > 新建随机 id。"""
    if resume_session:
        return resume_session
    if continue_session:
        recent = session.recent_session_ids(1)
        if recent:
            click.echo(f"[session] Continuing most recent session: {recent[0]}", err=True)
            return recent[0]
        click.echo("[session] No prior session found; starting a new one.", err=True)
    return uuid.uuid4().hex[:8]


async def _run_chat(
    provider: BaseProvider,
    system: str | None,
    max_iterations: int,
    soul_path: str | None = None,
    mcp_ctx: AbstractAsyncContextManager[Any] | None = None,
    sandbox_backend: str | None = None,
    continue_session: bool = False,
    resume_session: str | None = None,
    plan_mode: bool = False,
    sandbox_session_workspace: bool | None = None,
    sandbox_session_keep: bool | None = None,
    no_http: bool = False,
    no_ws: bool = False,
    dialog_backend: str = "auto",
) -> None:
    """运行交互式对话模式。"""
    _setup_readline()
    settings = get_settings()
    engine, system = _prepare_engine(
        sandbox_backend=sandbox_backend,
        sandbox_session_workspace=sandbox_session_workspace,
        sandbox_session_keep=sandbox_session_keep,
        plan_mode=plan_mode,
        system=system,
    )

    # 交互模式同样受 EVENTS_ROLLOUT_ENABLED 控制，但不启用 stdout JSONL 流。
    sink = _build_event_sink(settings, json_output=False)
    if sink is not None:
        engine.events.subscribe(sink)

    async with (
        _embedded_http_service(
            settings,
            provider,
            dialog_backend=dialog_backend,
            **_listener_overrides(no_http, no_ws),
        ) as http,
        _cli_hub_scope(http),
        mcp_ctx or contextlib.nullcontext() as mcp_manager,
    ):
        _report_mcp_discovery_failures(mcp_manager)
        paths = WorkspacePaths.from_root(os.getcwd())
        session = SessionStore(str(paths.sessions))
        session_id = _resolve_session_id(session, continue_session=continue_session, resume_session=resume_session)
        # 共享记忆存储实例，使 DreamScheduler 回写对主 loop 立即可见。
        skills = SkillStore(default_skill_roots(paths.root), audit_root=paths.data_root / "audit")
        facts = FactStore(str(paths.memory_file))
        profile = ProfileStore(str(paths.profile_file))
        soul = _build_soul(soul_path)
        loop, scheduler = _build_loop(
            settings,
            provider,
            max_iterations,
            soul_path,
            session=session,
            engine=engine,
            sandbox_backend=sandbox_backend,
            skills=skills,
            facts=facts,
            profile=profile,
            soul=soul,
            cron_notifier=_build_cron_notifier(http, ensure_runtime_config(engine)),
        )
        dream_scheduler = _build_dream_scheduler(settings, provider, engine, session, skills, facts, profile, soul)
        rules = RulesCommand()
        registry = _build_slash_registry(
            provider, mcp_manager, session, session_id, loop, system, loop.cron_store, skills, rules
        )
        click.echo(
            f"HeAgent interactive mode (session: {session_id}). Type your message (Esc to pause, Enter to resume, double Esc to interrupt, Ctrl+C to exit)."
        )
        if getattr(http, "is_dormant", False):
            click.echo("[web] zero listeners in this process (HTTP and WS disabled); terminal only", err=True)

        try:
            if scheduler:
                await scheduler.start()
            if dream_scheduler:
                await dream_scheduler.start()
            while True:
                # 每轮检查内嵌服务健康度，避免网页/WS 挂掉后终端假可用。
                if http.failure is not None:
                    click.echo(f"[web] service stopped unexpectedly: {http.failure}", err=True)
                    break
                try:
                    status = _format_status(loop)
                    user_input = await asyncio.to_thread(terminal_input, f"{status}\n> ", registry)
                except (KeyboardInterrupt, EOFError):
                    click.echo("\nBye!")
                    break

                registry.preview = ""
                if not user_input.strip():
                    continue

                if user_input.startswith("/"):
                    handled = await _dispatch_slash_interactive(user_input, registry)
                    if handled:
                        continue

                with rules.request():
                    registry.preview = await _run_prompt(loop, user_input, system, session_id)
        finally:
            if dream_scheduler:
                await dream_scheduler.stop()
            if scheduler:
                await scheduler.stop()


# ── 斜杠命令路由（CLI 交互模式）──


def _pause_loop(loop: AgentLoop, line_state: _LineState) -> None:
    """暂停当前 run（幂等，已暂停则无操作）。"""
    if not loop.is_paused:
        loop.pause()
        _echo_status("[paused] Run paused (Enter to resume).", line_state)
        # 补一行状态：暂停常发生在长工具中途，把在途工具显示出来才知道卡在哪。
        _echo_status(_format_status(loop), line_state)


def _resume_loop(loop: AgentLoop, line_state: _LineState) -> None:
    """恢复被暂停的 run（幂等，未暂停则无操作）。"""
    if loop.is_paused:
        loop.unpause()
        _echo_status("[paused] Run resumed.", line_state)
        _echo_status(_format_status(loop), line_state)


async def _run_prompt(loop: AgentLoop, prompt: str, system: str | None, session_id: str) -> str:
    """把一条用户消息提交给 loop 流式执行并打印结果（自定义斜杠命令复用）。

    运行期间后台监听按键：
      - 单击 Esc 暂停当前 run（暂停不取消，恢复后从挂起点继续）；
      - Enter 恢复被暂停的 run；
      - 双击 Esc 取消当前 run、回到交互输入状态（程序不退出）。
    """
    monitor = KeyInterruptMonitor()
    monitor.start(asyncio.get_running_loop())
    line_state = _LineState()
    run_task = asyncio.create_task(_consume_stream(loop, prompt, system, session_id, line_state))
    interrupt_wait: asyncio.Task[bool] | None = None
    pause_wait: asyncio.Task[bool] | None = None
    resume_wait: asyncio.Task[bool] | None = None
    interrupted_by_esc = False
    try:
        if monitor.active:
            interrupt_wait = asyncio.create_task(monitor.interrupted.wait())
            while not run_task.done():
                pause_wait = asyncio.create_task(monitor.pause_toggle.wait())
                resume_wait = asyncio.create_task(monitor.resume.wait())
                done, _ = await asyncio.wait(
                    {run_task, interrupt_wait, pause_wait, resume_wait},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if run_task.done():
                    break
                if interrupt_wait in done:
                    interrupted_by_esc = True
                    discard_rule_report()
                    # 双 Esc = 用户取消：先置意图再取消，运行栈据此把 ``metadata["cancelled"]``
                    # 落盘（A81），这条 run 之后不会被自动续跑。
                    loop.mark_user_cancelled()
                    run_task.cancel()
                    break
                if pause_wait in done:
                    _pause_loop(loop, line_state)
                    monitor.pause_toggle.clear()
                if resume_wait in done:
                    _resume_loop(loop, line_state)
                    monitor.resume.clear()
                for task in (pause_wait, resume_wait):
                    task.cancel()
        try:
            # 用 shield 隔断「父任务被取消 ⇒ asyncio 先连带取消 run_task」：否则非 tty 路径里
            # run_task 先走完取消分支、跳过 finally 的 mark_user_cancelled，快照落不下 cancelled 标记（A81）。
            return await asyncio.shield(run_task)
        except asyncio.CancelledError:
            # Ctrl+C 经 asyncio.Runner 的 SIGINT 处理器同样落在这里（主任务 cancel），与双 Esc 区分开。
            discard_rule_report()
            if interrupted_by_esc:
                _echo_status("[interrupted] Run interrupted by double Esc.", line_state)
            else:
                _echo_status("[interrupted] Run interrupted by Ctrl+C.", line_state)
    finally:
        monitor.stop()
        # 无论正常、双 Esc 还是 Ctrl+C/KI 退出，都必须取消并 await run_task，防止后台继续打印或遗漏未取回异常。
        if not run_task.done():
            # 走到这里说明这条 run 还没跑完就被打断了（Ctrl+C 经 SIGINT 取消主协程）⇒ 用户取消，
            # 先置意图再取消（A81；关停面不在 CLI 侧，见 ``run_lifecycle.record_user_cancel``）。
            loop.mark_user_cancelled()
            run_task.cancel()
        try:
            with contextlib.suppress(asyncio.CancelledError, KeyboardInterrupt):
                await run_task
        finally:
            waiters = [task for task in (interrupt_wait, pause_wait, resume_wait) if task is not None]
            for waiter in waiters:
                waiter.cancel()
            if waiters:
                await asyncio.gather(*waiters, return_exceptions=True)
    return ""


async def _consume_stream(
    loop: AgentLoop, prompt: str, system: str | None, session_id: str, line_state: _LineState
) -> str:
    """消费 ``loop.run_stream`` 并打印，同时镜像到 CLI 旁路；业务异常在此收口，``CancelledError`` 透传。"""
    hub = _CLI_HUB.get()
    _hub_call(hub, "begin_run")
    progress = ToolProgress()
    answer = ""
    try:
        with file_progress(progress.file_bridge.report):
            async for event in loop.run_stream(prompt, system=system, session_id=session_id):
                progress.on_event(event)
                _print_stream_event(event, line_state)
                _mirror_stream_event(hub, event)
                if event.type == "done":
                    answer = event.final_answer
        if not line_state.at_line_start:
            click.echo("")
            line_state.at_line_start = True
        _print_usage(loop.last_usage, model=loop.provider.get_metadata().model)
        return predict(prompt, answer)
    except asyncio.CancelledError:
        _hub_call(hub, "publish_cancelled")
        raise
    except BudgetExceeded as exc:
        discard_rule_report()
        click.echo(f"[budget exceeded] {exc.message}", err=True)
        _hub_call(hub, "publish_error", exc.message)
    except ERROR_FAMILIES as exc:
        discard_rule_report()
        click.echo(f"[error] {exc.message}", err=True)
        _hub_call(hub, "publish_error", exc.message)
    finally:
        await progress.aclose()
        _hub_call(hub, "end_run")
    return ""


def _mirror_stream_event(hub: CliEventHub | None, event: Any) -> None:
    """把 ``StreamEvent`` 镜像到旁路事件。"""
    if hub is None:
        return
    if event.type == "text":
        _hub_call(hub, "publish_text", event.text)
    elif event.type == "tool_call":
        _hub_call(hub, "publish_tool_call", event.tool_name, event.tool_target)
    elif event.type == "tool_result":
        _hub_call(hub, "publish_tool_result", event.tool_name, event.tool_result_content, is_error=event.tool_error)
    elif event.type == "done":
        _hub_call(hub, "publish_done", event.final_answer)


async def _compact_session(
    loop: AgentLoop | None,
    session: SessionStore | None,
    session_id: str,
) -> None:
    """``/compact`` 主体：压缩或摘要当前会话并保守合并写回。"""
    if session is None or not session_id:
        click.echo("[compact] 无会话存储，无法压缩。", err=True)
        return
    prior = await asyncio.to_thread(session.load, session_id)
    convo = [m for m in prior if m.role != Role.SYSTEM]
    if not convo:
        click.echo("[compact] 会话历史为空，无需压缩。", err=True)
        return
    if loop is not None and loop.compressor is not None:
        # token_count/max_tokens 传 1/1 绕过阈值，强制执行手动压缩。
        with (
            default_task_registry().scope("context_compression", message="compacting session") as task,
            compression_progress(task.report),
        ):
            seed = await loop.compressor.compress(convo, token_count=1, max_tokens=1)
    elif loop is not None and loop.window_reset is not None:
        summary = await loop.window_reset.summarize(convo)
        # 摘要落非 SYSTEM 角色：载入会话时会剔除旧 SYSTEM 消息。
        seed = [
            Message(role=Role.USER, content=f"[Conversation summary]\n{summary}"),
            Message(role=Role.ASSISTANT, content="已加载进度摘要，继续。"),
        ]
    else:
        click.echo("[compact] 未配置上下文管理策略（compressor / window_reset）。", err=True)
        return
    # base=prior 防止覆盖并发写者追加的消息。
    await asyncio.to_thread(session.save, session_id, seed, base=prior)
    if loop is not None:
        loop.last_context_tokens = count_tokens(seed)
    click.echo(f"[compact] 已压缩：{len(prior)} -> {len(seed)} 条消息。", err=True)


def _build_slash_registry(
    provider: BaseProvider,
    mcp_manager: Any,
    session: SessionStore | None,
    session_id: str,
    loop: AgentLoop,
    system: str | None,
    cron_store: JobStore | None = None,
    skills: SkillStore | None = None,
    rules: RulesCommand | None = None,
) -> SlashRegistry:
    """构造斜杠命令注册表：内置命令 + 用户自定义命令。"""
    registry = SlashRegistry()
    rules_command = rules or RulesCommand()
    rules_command.register(registry)

    async def _send_image(args: str) -> None:
        send_image(_CLI_HUB.get(), args)

    registry.register_command("send-image", "发送工作区图片到 CLI WS", _send_image, usage="/send-image <path>")

    async def _provider(args: str) -> None:
        await _handle_provider_cmd(["/provider", *args.split()], provider)

    async def _model(args: str) -> None:
        await _handle_model_cmd(provider, args)

    async def _mcp_prompt(args: str) -> None:
        await _handle_mcp_prompt(f"/mcp-prompt {args}".strip(), mcp_manager)

    async def _clear(args: str) -> None:
        rules_command.report = None
        if session is not None:
            session.delete(session_id)
        if loop is not None:
            # 计数器挂在 loop 上，不随 session 删除更新；不归零则状态行滞留旧值。
            loop.last_context_tokens = 0
        click.echo("[clear] Session history cleared. Next message starts fresh.", err=True)

    async def _compact(args: str) -> None:
        await _compact_session(loop, session, session_id)

    async def _help(args: str) -> None:
        target = args.strip().split()[0].lstrip("/") if args.strip() else ""
        if target:
            _render_command_help(registry, target)
        else:
            _render_help_list(registry)

    registry.register_command(
        "provider",
        "切换 LLM provider",
        _provider,
        usage="/provider\n/provider <name>",
        arguments="<name>  provider 池内的条目名（省略时列出全部条目并标出当前生效项）。",
        examples=["/provider", "/provider deepseek"],
    )
    registry.register_command(
        "model",
        "智能路由状态 / 强制模型 (<name>|auto)",
        _model,
        usage="/model\n/model <池内名|auto>",
        arguments="<池内名>  强制路由到该档位（fast/mid/pro 等池内声明名）。\nauto      清除强制，恢复自动路由。",
        examples=["/model", "/model pro", "/model auto"],
    )
    registry.register_command(
        "mcp-prompt",
        "调度 MCP prompt",
        _mcp_prompt,
        usage="/mcp-prompt\n/mcp-prompt <server>\n/mcp-prompt <server> <prompt> [k=v ...]",
        arguments=(
            "<server>  MCP server 名（省略时列出全部 server 下的 prompt）。\n"
            "<prompt>  prompt 名。\n"
            "k=v       传给 prompt 的具名参数，可多个（无 = 的 token 被忽略）。"
        ),
        examples=["/mcp-prompt", "/mcp-prompt filesystem", "/mcp-prompt filesystem summarize path=src"],
    )

    async def _deferred(args: str) -> None:
        show_deferred_work(Path.cwd())

    registry.register_command(
        "deferred",
        "列出 deferred-work 台账（遗留项登记）",
        _deferred,
        usage="/deferred",
        arguments="无参数（读取当前目录的 deferred-work 台账，列出最近 10 条）。",
        examples=["/deferred"],
    )
    registry.register_command(
        "clear",
        "清空当前会话上下文",
        _clear,
        usage="/clear",
        arguments="无参数（删除当前会话历史，下一条消息从新会话开始）。",
        examples=["/clear"],
    )
    registry.register_command(
        "compact",
        "摘要并压缩当前会话上下文",
        _compact,
        usage="/compact",
        arguments="无参数（手动压缩，不看出水线；会话历史为空时提示无需压缩）。",
        examples=["/compact"],
    )
    registry.register_command(
        "help",
        "列出所有斜杠命令",
        _help,
        usage="/help\n/help <command>",
        arguments="<command>  要查看详细帮助的命令名（省略时列出全部命令）。",
        examples=["/help", "/help goal"],
    )

    async def _goal(args: str) -> None:
        await _goal_runner(provider, loop.engine, args, cron_store=cron_store)

    registry.register_command(
        "goal",
        "目标驱动开发（new/next/run/status 等，详见 /help goal）",
        _goal,
        usage="/goal <子命令> [参数...]",
        arguments=GOAL_HELP,
        examples=["/goal new 实现用户登录", "/goal status", "/goal doctor"],
    )

    if skills is not None:
        from heagent.cli.skill_merge import register_skill_merge

        register_skill_merge(registry, skills)

    _register_extensions(registry, rules_command, skills, loop, system, session_id)
    return registry


def _register_extensions(
    registry: SlashRegistry,
    rules_command: RulesCommand,
    skills: SkillStore | None,
    loop: AgentLoop,
    system: str | None,
    session_id: str,
) -> None:
    custom_commands = load_custom_commands()
    for command in custom_commands:
        prompt = command.prompt

        async def _custom(args: str, prompt: str = prompt) -> None:
            with rules_command.request():
                registry.preview = await _run_prompt(loop, _render_command_prompt(prompt, args), system, session_id)

        registry.register_command(command.name, command.description, _custom, custom=True)

    skill_names = skills.list_skills() if skills is not None else []
    if skills is not None:
        for name in skill_names:
            if registry.has(name):
                continue

            async def _skill(args: str, name: str = name) -> None:
                content = skills.load(name)
                if content is None:
                    click.echo(f"[skill] Skill '{name}' is unavailable.", err=True)
                    return
                with rules_command.request():
                    registry.preview = await _run_prompt(
                        loop, _render_command_prompt(content, args), system, session_id
                    )

            registry.register_command(name, "执行技能", _skill)

    # 自定义命令与磁盘技能都可以提供分组别名，显式注册的名称始终优先。
    for command_name in {cmd.name for cmd in custom_commands} | set(skill_names):
        group, separator, leaf = command_name.partition("-")
        alias = f"{group}:{leaf}"
        if separator and group and leaf and not registry.has(alias):

            async def _alias(args: str, original: str = command_name) -> None:
                await registry.dispatch(original, args)

            registry.register_command(alias, registry.describe(command_name), _alias)
            registry.grouped.add(command_name.lower())


def _render_command_prompt(prompt: str, args: str) -> str:
    """把用户参数注入自定义命令正文：``$ARGUMENTS`` 占位替换；无占位符且参数非空时追加为末尾一段。

    无占位符且参数为空白时正文逐字不变（存量命令零行为变化）；占位符存在时替换原样发生
    （参数为空白即替换为空串——声明了占位符就按占位符语义走，不做静默回退）。
    """
    if "$ARGUMENTS" in prompt:
        return prompt.replace("$ARGUMENTS", args)
    if args.strip():
        return f"{prompt}\n\n{args}"
    return prompt


async def _handle_slash(user_input: str, registry: SlashRegistry) -> bool:
    """经注册表路由斜杠命令；已处理返回 True，需透传返回 False。"""
    parts = user_input.split(maxsplit=1)
    cmd = parts[0].lower() if parts else ""
    if not cmd.startswith("/"):
        return False
    name = cmd[1:]
    args = parts[1] if len(parts) > 1 else ""
    return await registry.dispatch(name, args)


async def _dispatch_slash_interactive(user_input: str, registry: SlashRegistry) -> bool:
    """分发一条交互式斜杠命令，同时保留取消语义。"""
    try:
        return await _handle_slash(user_input, registry)
    except asyncio.CancelledError:
        raise
    except KeyboardInterrupt:
        click.echo("[interrupted] Slash command interrupted; state is preserved.", err=True)
        return True
    except Exception as exc:
        click.echo(f"[error] Slash command failed: {exc}", err=True)
        return True


async def _handle_provider_cmd(parts: list[str], provider: BaseProvider) -> None:
    """处理 /provider 斜杠命令，在运行时切换 LLM provider。"""
    if not isinstance(provider, SwitchableProvider):
        click.echo("[provider] Only one provider configured; switching not available.", err=True)
        return

    if len(parts) == 1:
        info = provider.info()
        click.echo("Available providers:", err=True)
        for name, meta in info.items():
            marker = "->" if meta.active else " "
            display_model = active_model(provider.providers[name]) or meta.model
            click.echo(f"  [{marker}] {name}  ({display_model})", err=True)
        return

    name = parts[1]
    try:
        await provider.switch(name)
        display_model = active_model(provider.current) or provider.get_metadata().model
        click.echo(f"[provider] Switched to {name} ({display_model})", err=True)
    except ValueError as exc:
        click.echo(f"[provider] {exc}", err=True)


async def _handle_model_cmd(provider: BaseProvider, args: str = "") -> None:
    """Handle /model slash command: show/force smart-routing model.

    ``/model``           显示路由池 + 最近决策 + 当前强制状态；
    ``/model <name>``    强制固定使用池内某个模型（后续调用跳过启发式路由）；
    ``/model auto``      清除强制，恢复自动路由。
    """
    routing, hint = _extract_routing(provider)
    if routing is None:
        if hint:
            click.echo(f"[model] {hint}", err=True)
        else:
            click.echo("[model] Smart routing not enabled (configure ROUTING_POOLS).", err=True)
        return

    arg = (args or "").strip().lower()
    if arg == "auto":
        routing.set_force(None)
        click.echo("[model] Forced model cleared; back to auto routing.", err=True)
        return
    if arg:
        if arg in routing.names:
            try:
                routing.set_force(arg)
            except ValueError as exc:
                click.echo(f"[model] {exc}", err=True)
                return
            click.echo(f"[model] Forced model -> {arg} ({routing.current_model})", err=True)
            return
        click.echo(f"[model] Unknown argument {arg!r} (use: {' | '.join(routing.names)} | auto).", err=True)
        return

    click.echo("Smart routing pool:", err=True)
    click.echo(f"  models: {routing.get_metadata().model}", err=True)
    if routing.force is not None:
        click.echo(f"  forced: {routing.force} ({routing.current_model})", err=True)
    if routing.last_decision is not None:
        # 与状态行同一展示策略：兜底理由（default_fast）不展示——它不解释任何东西，
        # 还容易被误读成模型名。原始 reason 仍可查（日志 / active_route_reason）。
        line = f"  last decision: {routing.last_decision.provider}"
        reason = display_reason(routing.last_decision.reason)
        if reason:
            line += f" ({reason})"
        click.echo(line, err=True)
    else:
        click.echo("  last decision: (none yet)", err=True)


def _format_prompt_args(args: list[dict[str, Any]]) -> str:
    """把 MCP Prompt 参数列表格式化成展示用文本。"""
    if not args:
        return "(no args)"
    return " ".join(f"{a['name']}=..." if a.get("required") else f"{a['name']}?" for a in args)


async def _handle_mcp_prompt(user_input: str, mcp_manager: Any) -> None:
    """在对话模式下处理 /mcp-prompt 斜杠命令。"""
    if mcp_manager is None or not hasattr(mcp_manager, "list_prompts"):
        click.echo("[mcp] No MCP server connected.", err=True)
        return

    parts = user_input.split()

    if len(parts) == 1:
        result = await mcp_manager.list_prompts()
        data = json.loads(result)
        if not data:
            click.echo("[mcp-prompt] No prompts available.")
            return
        for p in data:
            server = p["server"]
            name = p["name"]
            desc = p.get("description", "")
            arg_str = _format_prompt_args(p.get("arguments", []))
            click.echo(f"  [{server}] {name}: {desc} ({arg_str})")
        return

    if len(parts) == _MCP_PROMPT_ARITY:
        server = parts[1]
        result = await mcp_manager.list_prompts(server)
        data = json.loads(result)
        if not data:
            click.echo(f"[mcp-prompt] No prompts on server '{server}'.")
            return
        for p in data:
            name = p["name"]
            desc = p.get("description", "")
            arg_str = _format_prompt_args(p.get("arguments", []))
            click.echo(f"  {name}: {desc} ({arg_str})")
        return

    server = parts[1]
    prompt_name = parts[2]
    arguments: dict[str, str] = {}
    for arg in parts[3:]:
        if "=" in arg:
            k, v = arg.split("=", 1)
            arguments[k] = v
    try:
        text = await mcp_manager.get_prompt(server, prompt_name, arguments or None)
        guarded = _guard_mcp_content(text)
        click.echo(guarded)
    except Exception as exc:
        click.echo(f"[mcp-prompt error] {exc}", err=True)


def _guard_mcp_content(text: str) -> str:
    """对 MCP prompt 输出施加启发式注入防护（非桥接路径，仅 CLI）。"""
    from heagent.tools.mcp.mapping import guard_content  # noqa: PLC0415

    return guard_content(text)
