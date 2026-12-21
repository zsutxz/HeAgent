"""HeAgent 的命令行入口。"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
from copy import copy
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

import heagent.tools.builtins  # noqa: F401
from heagent.cli.display import (
    _print_banner,
    echo_sandbox_hint,
)
from heagent.cli.errors import (
    ANCHOR_CLI_ERRORS,
    exit_with_command_hints,
    report_with_command_hints,
)
from heagent.cli.wiring import _build_provider, load_startup_settings
from heagent.config import Settings, get_settings
from heagent.context.session import validate_session_id
from heagent.events.sink import read_rollout, render_event
from heagent.providers.router import active_model
from heagent.providers.switchable import SwitchableProvider
from heagent.pub.exceptions import HeAgentError, ToolError
from heagent.pub.log_config import TEXT_DATE_FORMAT, TEXT_FORMAT, make_formatter
from heagent.pub.roles import load_agent_roles
from heagent.pub.safe_logging import install_logging_fault_guard, redact_secrets
from heagent.tools.mcp import MCPClientManager, StdioSandboxSpec, load_mcp_config

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from contextlib import AbstractAsyncContextManager

logger = logging.getLogger(__name__)


class _ConsoleTextFormatter(logging.Formatter):
    """终端只显示异常摘要，文件处理器仍可读取同一条记录的完整调用栈。"""

    def format(self, record: logging.LogRecord) -> str:
        if not record.exc_info:
            return super().format(record)
        exc = record.exc_info[1]
        # Formatter 会缓存 exc_text，不能改动共享记录，也不能复用其他处理器缓存的栈。
        brief = copy(record)
        brief.exc_info = None
        brief.exc_text = None
        line = super().format(brief)
        if exc is None:
            return line
        summary = type(exc).__name__
        if isinstance(exc, HeAgentError) and exc.message.strip():
            summary += f" — {redact_secrets(exc.message.strip().splitlines()[0])[:240]}"
        return f"{line} ({summary})"


def _setup_logging() -> None:
    """Configure logging for CLI mode (stderr console + file).

    同时安装进程级日志故障守卫（:func:`~heagent.pub.safe_logging.install_logging_fault_guard`）：
    handler 写失败只降级成「少一条日志」，不得让成功的 run 因日志设施故障而失败。

    行格式由 :func:`heagent.pub.log_config.make_formatter` 决定（``LOG_FORMAT``，默认 text）；
    HTTP 入口复用本函数，因此三个入口的 json 口径天然一致。
    """
    install_logging_fault_guard()
    _settings = get_settings()
    _console_level = getattr(logging, _settings.log_level.upper(), logging.INFO)
    _file_level = getattr(logging, (_settings.log_file_level or _settings.log_level).upper(), _console_level)
    if _settings.debug_mode:
        # 调试模式压过 LOG_LEVEL：排障时不该还要再改一个键才看得到中间变量插桩。
        _console_level = logging.DEBUG
        _file_level = logging.DEBUG
    _log_dir = Path(_settings.log_dir)
    _log_dir.mkdir(parents=True, exist_ok=True)
    _log_file = _log_dir / f"heagent-{datetime.now().strftime('%Y%m%d-%H%M%S')}.log"

    _formatter = make_formatter(_settings.log_format)

    _console_handler = logging.StreamHandler(sys.stderr)
    _console_handler.setLevel(_console_level)
    if _settings.log_format == "text" and not _settings.debug_mode:
        _console_handler.setFormatter(_ConsoleTextFormatter(TEXT_FORMAT, datefmt=TEXT_DATE_FORMAT))
    else:
        _console_handler.setFormatter(_formatter)
    _file_handler = logging.FileHandler(str(_log_file), encoding="utf-8")
    _file_handler.setLevel(_file_level)
    _file_handler.setFormatter(_formatter)

    logging.basicConfig(
        level=min(_console_level, _file_level),
        handlers=[_console_handler, _file_handler],
        force=True,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if _settings.debug_mode:
        logger.info(
            "DEBUG_MODE enabled — log level forced to DEBUG (console=%s, file=%s), CLI errors will carry tracebacks",
            logging.getLevelName(_console_level),
            logging.getLevelName(_file_level),
        )


def _prune_runtime_artifacts(settings: Settings) -> None:
    """启动时回收运行时产物（日志 / 会话 / 编辑快照 / 沙箱会话目录 / 已停止容器）+ 记忆归档：best-effort，绝不阻断启动。

    具体实现在 ``heagent.housekeeping``（单独成模块便于直接测试）；这里只做「失败不上抛」。
    记忆归档由 ``heagent.memory.auto_archive`` 处理。
    """
    from heagent.housekeeping import prune_runtime_artifacts_best_effort

    prune_runtime_artifacts_best_effort(settings)

    # 记忆自动归档（独立 try-except，确保失败不影响其他清理）
    try:
        from heagent.memory.auto_archive import maybe_archive_old_facts

        result = maybe_archive_old_facts(settings=settings)
        if not result["skipped"] and result["archived"] > 0:
            logger.info(
                "Memory auto-archive: archived %d facts, kept %d facts",
                result["archived"],
                result["kept"],
            )
    except Exception:
        logger.warning("memory auto-archive failed; continuing", exc_info=True)


async def _prompt_startup_provider(provider: SwitchableProvider) -> None:
    """启动时提示用户选择 provider（交互模式）。

    .env 里的 ACTIVE_PROVIDER 决定默认项（回车即接受）。
    """
    if not sys.stdin.isatty():
        return

    info = provider.info()
    names = list(info.keys())

    if len(names) <= 1:
        return

    default_idx = names.index(provider.active) + 1

    click.echo("Multiple providers available. Choose one:", err=True)
    for i, name in enumerate(names, 1):
        meta = info[name]
        # 智能路由条目（RoutingProvider）：只显示默认模型（如 deepseek-flash），而非池内全部模型列表。
        display_model = active_model(provider.providers[name]) or meta.model
        marker = "<- default" if i == default_idx else ""
        click.echo(f"  [{i}] {name}  ({display_model})  {marker}", err=True)

    while True:
        try:
            raw = click.prompt("Select (number)", type=str, default=str(default_idx))
            try:
                choice = int(raw)
                if 1 <= choice <= len(names):
                    await provider.switch(names[choice - 1])
                    display_model = active_model(provider.current) or provider.get_metadata().model
                    click.echo(f"  -> Using {provider.active} ({display_model})", err=True)
                    return
                click.echo(f"  Please enter 1-{len(names)}", err=True)
            except ValueError:
                # 非数字输入重问，不当 Abort 退整个 CLI（越界数字本来就重问，口径一致）。
                click.echo(f"  Please enter a number (1-{len(names)})", err=True)
        except click.Abort:
            raise SystemExit(0) from None


def _stdio_sandbox_spec(settings: Settings) -> StdioSandboxSpec | None:
    """按 Settings 构造 MCP stdio 进容器的规格（台账 D53-1）。

    只在 ``SANDBOX_BACKEND=docker`` 时启用：其它后端（passthrough / job / firejail）没有
    容器档能力，套上 docker 包裹等于违背用户选择；后端不可用的降级由
    :mod:`heagent.tools.mcp.stdio_sandbox` 内部按「显性降级 + 每次 WARNING」处理。
    """
    if settings.sandbox_backend.strip().lower() != "docker":
        return None
    return StdioSandboxSpec(
        image=settings.sandbox_docker_image,
        network="bridge" if settings.sandbox_network else "none",
        workspace=str(Path.cwd()),
        memory_limit_mb=settings.sandbox_memory_limit_mb,
        pids_limit=settings.sandbox_nproc_limit,
    )


def _mcp_lifecycle(settings: Settings) -> AbstractAsyncContextManager[Any]:
    """按当前设置返回 MCP 生命周期上下文管理器。"""
    if not settings.mcp_enabled:
        logger.info("MCP disabled via settings")
        return contextlib.nullcontext()
    config = load_mcp_config(settings.mcp_config_path)
    if config.is_empty:
        return contextlib.nullcontext()
    return MCPClientManager(config, stdio_sandbox=_stdio_sandbox_spec(settings))


def _run_with_embedded_http(awaitable_factory: Callable[[], Coroutine[Any, Any, None]]) -> None:
    """跑默认 CLI 的 asyncio 生命周期（单次 / 交互），把内嵌 HTTP 的启动失败转成命令错误。

    用**工厂**而不是现成 coroutine：``asyncio.run`` 自建事件循环，awaitable 必须在它内部创建，
    否则会以「attached to a different loop」这类 `RuntimeError` 的形式炸出来。
    """
    from heagent.cli.http import embedded_http_error_message  # noqa: PLC0415

    try:
        asyncio.run(awaitable_factory())
    except Exception as exc:
        message = embedded_http_error_message(exc)
        if message is None:
            raise
        # 绑定冲突 / 缺可选依赖：一行可诊断文案 + 非零退出（exit 1），不吐 traceback。
        raise click.ClickException(message) from None


# ── CLI 核心实现（run 子命令与默认路径共用）──


def _run_cli_impl(
    prompt: str | None,
    model: str | None,
    system: str | None,
    max_iterations: int | None,
    soul: str | None,
    sandbox: str | None,
    continue_session: bool = False,
    resume_session: str | None = None,
    plan_mode: bool = False,
    json_output: bool = False,
    sandbox_session_workspace: bool | None = None,
    sandbox_session_keep: bool | None = None,
    no_http: bool = False,
    no_ws: bool = False,
    dialog_backend: str = "auto",
) -> None:
    """CLI 核心流程——日志、provider、MCP，分派到单次或对话模式。"""
    if resume_session:
        # id 直接决定会话文件路径，且是**用户输入**：先按存储侧同一判据校验并在命令层给可读错误。
        # 否则 `--resume NUL` 在 Windows 上写向空设备：不报错、不落盘、也不出现在会话列表（静默丢数据）。
        try:
            validate_session_id(resume_session)
        except ValueError as exc:
            exit_with_command_hints(
                f"invalid --resume session id: {exc}",
                options=(
                    "use a session id copied from the session list (it must not contain path separators)",
                    "omit --resume to start a fresh session",
                ),
                anchor=ANCHOR_CLI_ERRORS,
            )

    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    _setup_logging()
    _print_banner()

    # 走可读失败包装：坏 `.env` 不该把裸 pydantic 长报文甩给用户。
    settings = load_startup_settings(get_settings)
    # 启动时回收运行时产物（日志 / 会话 / 编辑快照）：best-effort，失败只记日志不阻断启动。
    _prune_runtime_artifacts(settings)
    resolved_iterations = max_iterations or settings.max_iterations
    resolved_plan = plan_mode or settings.plan_mode
    provider = _build_provider(settings, model)

    # 函数内导入（**函数内**才能让缝生效）：`_run_single` / `_run_chat` 住在 cli/interactive.py，
    # 与其调用方同模块的缝纪律要求「调用期按模块属性查找」——模块级导入会在本模块绑定一份副本，
    # 测试 patch `heagent.cli.interactive._run_single` 就打不中。
    from heagent.cli.interactive import _run_chat, _run_single  # noqa: PLC0415

    # 加载配置文件驱动的自定义角色：.heagent/agents/*.md + ~/.heagent/agents/*.md
    load_agent_roles()

    # ── 沙箱告警 ──
    echo_sandbox_hint(sandbox or settings.sandbox_backend, settings, install_hint=True)

    # ── 启动期交互式 provider 选择 ──
    if isinstance(provider, SwitchableProvider):
        asyncio.run(_prompt_startup_provider(provider))

    try:
        mcp_ctx = _mcp_lifecycle(settings)
    except ToolError as exc:
        # 捕获面收窄到 MCP 面的真实抛出面（``load_mcp_config`` 的 ToolError 家族 +
        # 缺 SDK 的 McpSdkMissingError）：其它异常不归因成「MCP 配置错」，交给上层兜底。
        report_with_command_hints(
            f"[mcp config error] {exc.message}",
            options=(
                "fix the JSON in .mcp.json (or MCP_CONFIG_PATH)",
                "or set MCP_ENABLED=false to start without MCP servers",
            ),
            anchor=ANCHOR_CLI_ERRORS,
        )
        raise SystemExit(1) from None

    if prompt:
        _run_with_embedded_http(
            lambda: _run_single(
                prompt,
                provider,
                system,
                resolved_iterations,
                soul_path=soul,
                mcp_ctx=mcp_ctx,
                sandbox_backend=sandbox,
                plan_mode=resolved_plan,
                json_output=json_output,
                sandbox_session_workspace=sandbox_session_workspace,
                sandbox_session_keep=sandbox_session_keep,
                no_http=no_http,
                no_ws=no_ws,
                dialog_backend=dialog_backend,
            )
        )
    else:
        _run_with_embedded_http(
            lambda: _run_chat(
                provider,
                system,
                resolved_iterations,
                soul_path=soul,
                mcp_ctx=mcp_ctx,
                sandbox_backend=sandbox,
                continue_session=continue_session,
                resume_session=resume_session,
                plan_mode=resolved_plan,
                sandbox_session_workspace=sandbox_session_workspace,
                sandbox_session_keep=sandbox_session_keep,
                no_http=no_http,
                no_ws=no_ws,
                dialog_backend=dialog_backend,
            )
        )


# ── Click 命令组（DefaultGroup 让 "heagent msg" 保持向后兼容）──

_RUN_OPTIONS = [
    click.argument("prompt", required=False),
    click.option("--model", default=None, help="Model name (default: per-provider setting)"),
    click.option("--system", default=None, help="System prompt"),
    click.option("--max-iterations", type=int, default=None, help="Max agent loop iterations"),
    click.option("--soul", default=None, help="Path to custom SOUL.md personality file"),
    click.option(
        "--sandbox",
        type=click.Choice(["auto", "passthrough", "firejail", "winjob", "docker"]),
        default=None,
        help="Sandbox backend for shell execution (default: auto = probe firejail)",
    ),
    click.option(
        "--sandbox-session-workspace/--no-sandbox-session-workspace",
        "sandbox_session_workspace",
        default=None,
        help="Per-run sandbox session dir for shell (default: SANDBOX_SESSION_WORKSPACE env)",
    ),
    click.option(
        "--sandbox-session-keep/--no-sandbox-session-keep",
        "sandbox_session_keep",
        default=None,
        help="Keep the per-run sandbox session dir after the run (default: SANDBOX_SESSION_KEEP env)",
    ),
    click.option(
        "--continue",
        "continue_session",
        is_flag=True,
        default=False,
        help="Continue the most recent session (interactive mode)",
    ),
    click.option(
        "--resume",
        "resume_session",
        default=None,
        help="Resume a specific session by id (interactive mode)",
    ),
    click.option(
        "--plan",
        "plan_mode",
        is_flag=True,
        default=False,
        help="Plan mode: read-only (no write tools / shell)",
    ),
    click.option(
        "--json",
        "json_output",
        is_flag=True,
        default=False,
        help="Single-shot: emit a JSONL event stream on stdout (human output stays on stderr)",
    ),
    click.option(
        "--dialog-backend",
        type=click.Choice(["auto", "tkinter", "powershell", "none"]),
        default="auto",
        help="Native folder picker for the web console's 'select directory' "
        "(default: auto = probe tkinter then powershell; pass none to disable)",
    ),
    click.option(
        "--no-http",
        "no_http",
        is_flag=True,
        default=False,
        help="Do not start the embedded HTTP web entry for this process (WS listeners unaffected)",
    ),
    click.option(
        "--no-ws",
        "no_ws",
        is_flag=True,
        default=False,
        help="Do not start the embedded WebSocket listeners for this process (HTTP entry unaffected)",
    ),
]


def _apply_options(fn: Callable[..., Any]) -> Callable[..., Any]:
    """装饰器：把共享 CLI 选项套到 Click 命令上。"""
    for opt in reversed(_RUN_OPTIONS):
        fn = opt(fn)
    return fn


class DefaultGroup(click.Group):
    """未知命令名时回退到 ``default_command``（而非抛 ``NoSuchCommand``）的 Click Group。

    这让 ``heagent "hello"`` 被当作 ``heagent run "hello"`` 处理，
    同时显式子命令（``gui``、``run``）依然优先。
    """

    _default_command: str | None = None

    def set_default_command(self, name: str) -> None:
        self._default_command = name

    def resolve_command(
        self, ctx: click.Context, args: list[str]
    ) -> tuple[str | None, click.Command | None, list[str]]:
        """已注册子命令优先；其余一律回退到默认命令 run 解析。

        ``heagent "prompt"`` 依赖该回退。注意 click 8 的 Group **先**解析自身选项，因此带选项的
        形态（``heagent --model X "prompt"``）不成立——那类调用要写成 ``heagent run --model X …``。
        """
        if args and args[0] in self.commands:
            return super().resolve_command(ctx, args)
        default = self._default_command
        if default is not None and default in self.commands:
            return default, self.commands[default], args
        return super().resolve_command(ctx, args)


@click.command(cls=DefaultGroup, invoke_without_command=True)
@click.pass_context
def main(ctx: click.Context) -> None:
    """HeAgent — A self-improving AI Agent core framework.

    Run without arguments for interactive chat mode, or provide a prompt
    for single-shot execution.

    \b
    Examples:
      heagent                        # interactive chat
      heagent "analyze this file"    # single-shot
      heagent run "prompt"           # explicit run subcommand
      heagent init                   # create global config in ~/.heagent
      heagent gui                    # launch terminal UI
    """
    if ctx.invoked_subcommand is None:
        # 无子命令 -> 进入交互模式
        ctx.invoke(run, prompt=None)


@main.command("run")
@_apply_options
def run(
    prompt: str | None,
    model: str | None,
    system: str | None,
    max_iterations: int | None,
    soul: str | None,
    sandbox: str | None,
    continue_session: bool,
    resume_session: str | None,
    plan_mode: bool,
    json_output: bool = False,
    sandbox_session_workspace: bool | None = None,
    sandbox_session_keep: bool | None = None,
    no_http: bool = False,
    no_ws: bool = False,
    dialog_backend: str = "auto",
) -> None:
    """Run HeAgent in single-shot or interactive mode."""
    _run_cli_impl(
        prompt,
        model,
        system,
        max_iterations,
        soul,
        sandbox,
        continue_session,
        resume_session,
        plan_mode,
        json_output=json_output,
        sandbox_session_workspace=sandbox_session_workspace,
        sandbox_session_keep=sandbox_session_keep,
        no_http=no_http,
        no_ws=no_ws,
        dialog_backend=dialog_backend,
    )


@main.command("replay")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--json", "as_json", is_flag=True, default=False, help="Emit raw JSONL instead of rendered lines")
def replay_cmd(path: Path, as_json: bool) -> None:
    """Replay a rollout / JSONL event file (from ``--json`` or ``EVENTS_ROLLOUT_ENABLED``)."""
    events = read_rollout(path)
    if not events:
        report_with_command_hints(
            f"[replay] no events in {path}",
            options=(
                "point replay at a rollout file: <workspace>/.heagent/runs/<run_id>/rollout.jsonl "
                "(under the workspace root HeAgent was started in)",
                "or at a --json capture written by `heagent run --json`",
                "enable EVENTS_ROLLOUT_ENABLED=true if you expected rollout files to exist",
            ),
            anchor=ANCHOR_CLI_ERRORS,
        )
        return
    for event in events:
        click.echo(event.to_jsonl() if as_json else render_event(event))


# Init 子命令在 cli/init.py（cli/wiring.py 先例：模板文案与命令定义随配置项变，与交互编排变化原因不同）。
# 尾部导入而非模块顶部：`main` 命令组要先定义，子模块才能挂命令（模块级互导会成环）。
from heagent.cli.init import init_cmd  # noqa: E402

main.add_command(init_cmd)

# 配置诊断：只读，不启服务、不调模型；同样尾部导入以保持 `main` 先定义。
from heagent.cli.doctor import doctor_cmd  # noqa: E402

main.add_command(doctor_cmd)

# 定时任务：status 只读 jobs.json（不启调度器），故不需要 engine 运行时。
from heagent.cli.cron_cmd import cron_cmd  # noqa: E402

main.add_command(cron_cmd)

# 审计面：list / export / verify 只读审计 JSONL（不启运行时，也不导入 agent/engine）。
from heagent.cli.audit_cmd import audit_cmd  # noqa: E402

main.add_command(audit_cmd)

# TLS 身份材料：签发 / 轮换 / 指纹 / 校验（只碰材料文件，不启服务、不导入运行栈）。
from heagent.cli.tls_cmd import tls_cmd  # noqa: E402

main.add_command(tls_cmd)

# 运行清单：`runs auto-resume` 只读已收尾快照重算可续清单（不启运行时、不写盘、不发事件）。
from heagent.cli.runs_cmd import runs_cmd  # noqa: E402

main.add_command(runs_cmd)


# 把 run 设为默认命令（heagent "hello" -> run "hello"）
main.set_default_command("run")

# 注册轻量 GUI 命令包装；Textual 本体保持惰性导入。
from heagent.gui.cli import gui_cmd  # noqa: E402

main.add_command(gui_cmd)

# HTTP 网页入口子命令：只有显式调用该命令才导入
# 可选 HTTP 栈（`heagent[http]`）并绑定端口；普通 CLI 用法、gui、init、replay 都不监听 HTTP，
# 也都不因缺 starlette/uvicorn 而失败。默认 CLI 会**在同一进程内**另起 HTTP 服务，
# 而显式 http-server 永远只起这一份（不派生子实例）。
from heagent.cli.http import http_server_cmd  # noqa: E402

main.add_command(http_server_cmd)
