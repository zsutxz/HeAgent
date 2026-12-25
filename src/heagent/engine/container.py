"""运行时服务的依赖注入（DI）容器。

本模块属于 ``engine/`` 运行时治理层。``EngineContainer``
把全部运行时服务（策略 / 执行器 / 运行快照 / 幂等账本 / 事件总线）聚合到一个对象，
经 :meth:`EngineContainer.default` 装配后注入 :class:`~heagent.agent.loop.AgentLoop`：

- 主 Agent 经 ``engine=EngineContainer.default()`` 持有；
- 子 Agent 经 ``parent_run_id`` **继承父 engine**（运行时服务复用，仅按角色替换 PolicyEngine，
  见 ``docs/architecture/agent.md`` 4.2 / D4）。

V2 新增：``enable_file_locks`` 参数——开启后 ``RunStore``/``ExecutionLedger`` 的写操作
自动获取跨进程文件锁，防止多进程并发写同一运行态数据根时数据损坏。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from weakref import WeakValueDictionary

from heagent.config import ResolvedRuntimeConfig, Settings, resolve_runtime_config
from heagent.engine.context import RunContext, RunStatus
from heagent.engine.executor import ToolExecutor
from heagent.engine.hooks import HookManager
from heagent.engine.ledger import ExecutionLedger
from heagent.engine.observability import EventBus, LoggingObserver
from heagent.engine.policy import PolicyEngine
from heagent.engine.store import RunStore
from heagent.engine.tasks import configure_task_projection
from heagent.pub.types import SandboxDecision
from heagent.pub.workspace import WorkspacePaths

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from heagent.engine.approval import ApprovalHandler
    from heagent.tools.sandbox import CommandRunner

logger = logging.getLogger(__name__)

#: 本进程已播报过的 ``auto`` 解析结果。:meth:`EngineContainer.default` 会被多次调用
#: （CLI 主引擎 + 内嵌网页 handler 是刻意隔离的两个装配），同值重复播报只会让启动日志
#: 看起来像「同一件事打了两遍」。
_AUTO_BACKEND_REPORTED: set[str] = set()


def _report_auto_backend(backend: str) -> None:
    """``auto`` 档位的解析结果**每进程每值只播报一次**（解析值变化时仍会再报）。

    只影响日志，不影响解析结果；竞态最多让同一值多打一条，不值得为它加锁。
    """
    if backend in _AUTO_BACKEND_REPORTED:
        return
    _AUTO_BACKEND_REPORTED.add(backend)
    logger.info("sandbox backend 'auto' resolved to %r", backend)


def reset_auto_backend_report() -> None:
    """清空「已播报」记录（**测试隔离用**）。

    去重状态是进程级的（CLI 主引擎与内嵌网页 handler 是两个刻意隔离的装配，共享同一进程），
    因此断言启动播报的用例必须先调它——否则「同值只播一次」会让断言随 pytest 执行顺序假红。
    """
    _AUTO_BACKEND_REPORTED.clear()


def _resolve_loop_skill_root(workspace_root: str | None) -> Path | None:
    """返回当前生效的 loop 技能根目录，供容器只读挂载。"""
    from heagent.skills.skill_store import default_skill_roots

    for root in default_skill_roots(workspace_root or "."):
        candidate = Path(root).expanduser() / "loop"
        if (candidate / "SKILL.md").is_file():
            return candidate.resolve()
    return None


def _resolve_command_runner(
    settings: ResolvedRuntimeConfig, backend: str, workspace_root: str | None
) -> CommandRunner | None:
    """按沙箱后端名解析 ``CommandRunner``：``firejail`` / ``winjob`` / ``docker`` → 对应后端实例，其余透传 ``None``。

    winjob 探测失败（不可用）只告警并回退透传——诚实于实际隔离能力。
    """
    if backend == "firejail":
        from heagent.tools.sandbox import FirejailBackend

        return FirejailBackend(
            firejail_path=settings.sandbox_firejail_path,
            workspace_root=workspace_root,
            network=settings.sandbox_network,
            profiles=settings.sandbox_profiles_map,
            memory_limit_mb=settings.sandbox_memory_limit_mb,
            cpu_seconds=settings.sandbox_cpu_seconds,
            nproc_limit=settings.sandbox_nproc_limit,
        )
    if backend == "winjob":
        from heagent.tools.sandbox import WinJobBackend

        if WinJobBackend().available:
            return WinJobBackend(
                memory_limit_mb=settings.sandbox_memory_limit_mb,
                cpu_seconds=settings.sandbox_cpu_seconds,
                nproc_limit=settings.sandbox_nproc_limit,
            )
        logger.warning("WinJobBackend requested but not available; falling back to Passthrough")
    if backend == "docker":
        from heagent.tools.sandbox import DockerRunner

        # 可用性闸（对齐 winjob）：不可用只告警并回透传——装配期诚实于实际
        # 隔离能力，杜绝「请求 container 档、事件报 container 档、执行全裸」的降级错位
        # （run() 内的 Passthrough 兜底保留为纵深防御，不再是主降级路径）。
        # 网络档：SANDBOX_NETWORK=True 才 bridge；workspace_root 兜底挂载
        # （firejail --private 同型语义）；限额映射见 DockerRunner（cpu_seconds 无诚实映射）。
        runner = DockerRunner(
            image=settings.sandbox_docker_image,
            network="bridge" if settings.sandbox_network else "none",
            workspace=Path(workspace_root) if workspace_root else None,
            skill_root=_resolve_loop_skill_root(workspace_root),
            memory_limit_mb=settings.sandbox_memory_limit_mb,
            nproc_limit=settings.sandbox_nproc_limit,
            digest=settings.sandbox_docker_digest or None,
        )
        if settings.sandbox_cpu_seconds > 0:
            logger.warning(
                "SANDBOX_CPU_SECONDS=%d configured but docker backend has no honest CPU-time limit "
                "(--cpus is a rate cap, not CPU seconds); the limit is NOT enforced",
                settings.sandbox_cpu_seconds,
            )
        if not runner.available:
            logger.warning("DockerRunner requested but not available; falling back to Passthrough")
            return None
        return runner
    return None


@dataclass
class _PruneGate:
    """进程内 prune 去重门：置位先于 await（并发调用不会重复清理）；各门相互独立互不阻塞。"""

    done: bool = False


@dataclass
class EngineContainer:
    """跨多次 loop 执行共享的运行时服务集合。"""

    policy: PolicyEngine = field(default_factory=PolicyEngine)
    executor: ToolExecutor = field(default_factory=ToolExecutor)
    run_store: RunStore = field(default_factory=RunStore)
    ledger: ExecutionLedger = field(default_factory=ExecutionLedger)
    events: EventBus = field(default_factory=lambda: EventBus([LoggingObserver()]))
    workspace_root: str | None = None
    command_runner: CommandRunner | None = None
    approval_handler: ApprovalHandler | None = None
    hooks: HookManager | None = None
    enable_file_locks: bool = False
    # ledger 自动清理保留天数（0=禁用）；default() 从 Settings 读，手动构造默认 0。
    ledger_retention_days: int = 0
    # run 快照自动清理保留天数（0=禁用）；default() 从 Settings 读，手动构造默认 0。
    run_retention_days: int = 0
    # 陈旧 running 快照收尾的空闲阈值小时数（0=禁用收尾扫描）；default() 从 Settings 读，手动构造默认 0。
    run_stale_idle_hours: float = 0.0
    # 过期清理的跨进程节流秒数（0=每次都扫）；default() 从 Settings 读，手动构造默认 0（测试无节流）。
    prune_min_interval_seconds: int = 0
    # 沙箱会话目录开关：None = 跟随 Settings（env）；True/False = 显式覆盖
    # （CLI `--sandbox-session-workspace` / `--no-sandbox-session-workspace`）。
    sandbox_session_workspace: bool | None = None
    # 沙箱会话目录 teardown 保留开关：None = 跟随 Settings；True/False = 显式覆盖
    # （CLI `--sandbox-session-keep` / `--no-sandbox-session-keep`）。
    sandbox_session_keep: bool | None = None
    runtime_config: ResolvedRuntimeConfig | None = field(default=None, repr=False)
    sandbox_decision: SandboxDecision | None = None
    # 角色容器经 dataclasses.replace 派生，需共享登记；弱引用避免滞留未启动的上下文。
    _runs: WeakValueDictionary[str, RunContext] = field(default_factory=WeakValueDictionary, repr=False, compare=False)
    # 进程内去重门：同一容器 prune_*_once 仅首次 run 触发（sub agent 继承父 engine 时不重复扫）。
    # 两门相互独立：ledger 与 runs 各自的清理互不阻塞（陈旧快照收尾另有独立标志）。
    _ledger_gate: _PruneGate = field(default_factory=_PruneGate, init=False, repr=False)
    _runs_gate: _PruneGate = field(default_factory=_PruneGate, init=False, repr=False)
    _runs_stale_closed: bool = field(default=False, init=False, repr=False)

    def __post_init__(self) -> None:
        self.runtime_config = resolve_runtime_config(
            self.runtime_config,
            workspace_root=self.workspace_root,
            sandbox_session_workspace=self.sandbox_session_workspace,
            sandbox_session_keep=self.sandbox_session_keep,
        )
        self.sandbox_session_workspace = self.runtime_config.sandbox_session_workspace
        self.sandbox_session_keep = self.runtime_config.sandbox_session_keep
        # 注入 cross-process file locks
        if self.enable_file_locks:
            self.run_store._enable_locks = True
            self.ledger._enable_locks = True

        # 执行世界 runner 装配判定：executor.sandbox_runner **优先**
        # （executor 面是权威执行面——双 runner 并存时 command_runner 不会生效）；仅 executor
        # 未设时把 command_runner 装配进去（container 端显式 None = 「禁用
        # 沙箱」意图，不注入）。构造期显式判定，规则成文、冲突不再漂移进运行期，只留一条 INFO 痕迹。
        if self.executor.sandbox_runner is None and self.command_runner is not None:
            self.executor.sandbox_runner = self.command_runner
        elif self.executor.sandbox_runner is not None and self.command_runner is not None:
            # 冲突面观测点：判定已上提到构造期，但「我配的 runner 为什么
            # 没生效」仍需一条可检索的痕迹——降级为 INFO（不是告警：双 runner 并存是合法装配，
            # executor 面本就权威），文案保持原文，便于按旧日志检索。
            logger.info(
                "command_runner is set but executor.sandbox_runner is already %s; command_runner is ignored",
                type(self.executor.sandbox_runner).__name__,
            )

        # 审批降级需要读「当前沙箱后端」的档位与可用性。用惰性 provider 而不是
        # 构造期快照——runner 可能在注入后才被替换，快照会让放松判定与实际执行面漂移。
        self.policy.sandbox_runner_provider = lambda: self.executor.sandbox_runner

    def _session_workspace_enabled(self) -> bool:
        """沙箱会话目录是否开启（E40-D4）：容器显式值（CLI）优先，否则跟随 Settings（env）。

        与 executor 授权同源：开关开启即写 metadata（后端是否真吃该目录由 executor 判定）。
        """
        return bool(self.sandbox_session_workspace)

    def _session_keep_enabled(self) -> bool:
        """run 结束后是否保留沙箱会话目录（E40-D4）：同上，CLI 值优先于 Settings。"""
        return bool(self.sandbox_session_keep)

    async def _prune_once(self, prune: Callable[[], Awaitable[int]], *, label: str) -> int:
        """执行一次 prune 调用：``CancelledError`` / ``KeyboardInterrupt`` 不吞（透传取消/中断语义），其余 IO 故障只记 error。

        两处 prune（ledger / run 快照）的**故障立场一致**：清理是维护动作，失败不得中断 run。
        调用方负责「已跑过 / 保留期 <= 0」的短路与去重标志置位——两侧标志**相互独立**，互不阻塞。
        """
        try:
            return await prune()
        except (asyncio.CancelledError, KeyboardInterrupt):
            # 取消/中断时透传，不记录为清理失败
            raise
        except Exception as exc:
            logger.error("%s prune failed (%s: %s); skipping this run", label, type(exc).__name__, exc)
            return 0

    async def _prune_gate_once(
        self,
        gate: _PruneGate,
        *,
        label: str,
        subject: str,
        noun: str,
        retention_days: int,
        prune: Callable[[], Awaitable[int]],
    ) -> int:
        """ledger / run 快照两处 prune 的同构机制单处化：去重门 + 保留期闸 + 成功日志。

        去重标志**置位先于 await**（并发调用不会重复清理）；各门相互独立，互不阻塞。
        清理故障立场（取消透传、其余 IO 故障只记 error 返回 0）由 :meth:`_prune_once` 统一。
        ``subject``/``noun`` 只为保留逐字节的旧日志文案（"Ledger pruned … records" /
        "Run snapshots pruned … entries"），便于按旧日志检索。
        """
        if gate.done or retention_days <= 0:
            return 0
        gate.done = True
        n = await self._prune_once(prune, label=label)
        if n:
            logger.info("%s pruned %d expired %s (retention=%dd)", subject, n, noun, retention_days)
        return n

    async def prune_ledger_once(self) -> int:
        """首次调用时清理过期 ledger 记录，之后短路返回 0（去重）。

        ``ledger_retention_days <= 0`` 时禁用；清理 IO 故障不中断 run（容错哲学对齐
        ``persist.load_json_model``）；去重门见 :meth:`_prune_gate_once`。

        ``CancelledError`` 不吞（透传给调用方处理 task 取消语义）；其余 ``Exception``
        打含异常类型+消息的 error 日志并返回 0 继续 run。
        """
        return await self._prune_gate_once(
            self._ledger_gate,
            label="Ledger",
            subject="Ledger",
            noun="records",
            retention_days=self.ledger_retention_days,
            prune=lambda: self.ledger.prune(
                retention_days=self.ledger_retention_days, min_interval_seconds=self.prune_min_interval_seconds
            ),
        )

    async def prune_runs_once(self) -> int:
        """首次调用时清理过期 run 快照，之后短路返回 0（去重）。

        与 :meth:`prune_ledger_once` 共用 :meth:`_prune_gate_once` 的去重门与故障立场；
        ``run_retention_days <= 0`` 时禁用；门与门**相互独立**——互不阻塞。

        为什么需要它：``RunStore`` 每次 run 写 ``<run_id>.json`` + ``.json.lock``，而
        ``persist.py`` 刻意不删锁文件，若无人回收则 runs 目录随运行次数单调增长
        （实测 84 天积累 6 万个文件 / 700MB）。
        """
        return await self._prune_gate_once(
            self._runs_gate,
            label="Run snapshot",
            subject="Run snapshots",
            noun="entries",
            retention_days=self.run_retention_days,
            prune=lambda: self.run_store.prune(
                retention_days=self.run_retention_days, min_interval_seconds=self.prune_min_interval_seconds
            ),
        )

    async def close_stale_runs_once(self) -> list[str]:
        """首次调用时把陈旧 running 快照收尾为 FAILED，返回**本次**收尾的 ``run_id`` 清单。

        与 ``prune_runs_once`` 同构的维护动作：故障不中断 run（``CancelledError`` 不吞，
        其余异常打 error 日志后返回空清单）；去重标志与 ledger / run prune 两侧相互独立。

        为什么返回清单而不是计数：收尾当场就把快照改写成 FAILED 并删掉心跳，事后无法再从
        盘上重判「本次到底扫到了谁」——需要按 id 决定后续处置的调用方只能在此拿。

        清单口径三条：

        * **只含本次收尾的**：先前已是 FAILED 的快照不满足判据，不会出现在清单里；
          也不会因为「另一个进程收尾过」而重复出现。
        * **发现序**：逐条按 :meth:`RunStore.list_runs` 的遍历序追加，收尾顺序与清单顺序一致。
        * **去重**：单次遍历里同一个 ``run_id`` 只可能被追加一次。

        短路（本进程已收尾过 / ``run_stale_idle_hours <= 0``）与故障分支一律返回 ``[]``；
        ``_runs_stale_closed`` 单闸仍住在本容器内 ⇒ 同进程二次调用拿不到别人收过的 id。
        单条快照的写 FAILED / 回填时钟 / 删心跳 / 逐条 WARNING 与汇总 INFO 文案均未变，见
        :meth:`RunStore.close_stale_running` 的 docstring（含阈值 ``run_stale_idle_hours``，默认 6h、0=禁用）。
        """
        if self._runs_stale_closed or self.run_stale_idle_hours <= 0:
            return []
        self._runs_stale_closed = True
        try:
            closed = await self.run_store.close_stale_running(max_idle_hours=self.run_stale_idle_hours)
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception as exc:
            logger.error("Stale running sweep failed (%s: %s); skipping", type(exc).__name__, exc)
            return []
        if closed:
            logger.info(
                "Closed %d stale running snapshots as FAILED (idle > %sh)", len(closed), self.run_stale_idle_hours
            )
        return closed

    @classmethod
    def default(
        cls,
        *,
        workspace_root: str | None = None,
        sandbox_backend: str | None = None,
        sandbox_session_workspace: bool | None = None,
        sandbox_session_keep: bool | None = None,
        runtime_config: ResolvedRuntimeConfig | None = None,
        settings: Settings | None = None,
    ) -> EngineContainer:
        """为当前工作区创建默认装配的容器。

        读取 ``Settings.sandbox_backend`` 自动构造对应的 ``CommandRunner``（FR-S4）：
        - ``"passthrough"`` → ``command_runner=None``（透传快速路径）
        - ``"firejail"`` → ``FirejailBackend`` 实例
        - ``"winjob"`` → ``WinJobBackend`` 实例（FR-A3，Windows Job Objects）

        ``sandbox_backend`` 显式传入时优先于 Settings。``sandbox_session_workspace`` /
        ``sandbox_session_keep`` 为 ``None`` 时跟随 Settings（env），显式传值时覆盖
        （CLI 开关，E40-D4——三态语义使 ``--no-...`` 能反向覆盖 env 的 true）。
        """
        settings = resolve_runtime_config(
            runtime_config if runtime_config is not None else settings,
            workspace_root=workspace_root,
            sandbox_backend=sandbox_backend,
            sandbox_session_workspace=sandbox_session_workspace,
            sandbox_session_keep=sandbox_session_keep,
        )
        workspace_root = settings.workspace_root
        paths = WorkspacePaths.from_root(workspace_root) if workspace_root is not None else None
        if paths is not None:
            workspace_root = str(paths.root)
            settings = resolve_runtime_config(settings, workspace_root=workspace_root)
            # A56：后台任务投影到运行态数据根 ``<data_root>/tasks/``——同工作区的另一个进程（独立
            # ``http-server`` / cron 子进程）因此能在同一次 ``/api/tasks`` 里看到本进程的任务。
            configure_task_projection(paths.data_root / "tasks")
        backend = settings.sandbox_backend
        backend = backend.strip().lower()
        if backend == "auto":
            # 自动档只认 firejail（Linux/macOS 的真实 OS 级隔离）。Windows 的 Job
            # Objects 需显式指定——它无文件系统隔离，自动启用会改掉所有 shell 命令的进程
            # 语义而隔离收益有限（诚实取舍，见 docs/architecture/config.md 配置表）。
            import shutil as _shutil

            backend = "firejail" if _shutil.which(settings.sandbox_firejail_path) else "passthrough"
            _report_auto_backend(backend)
        command_runner = _resolve_command_runner(settings, backend, workspace_root)

        # 默认装配开启跨进程文件锁：CLI/GUI 可能多进程共享同一运行态数据根
        # （如 cron + 交互式实例并存），RunStore/ledger 写入需要跨进程互斥。
        # 锁文件由 persist.py 刻意保留（规避 unlink 竞态），回收时机是各自的 prune：
        # ledger 随过期记录、runs 随过期快照一并清理（见 engine/ledger.py、engine/store.py），
        # 故不会无限累积——但前提是 retention 未被禁用（0）。
        container = cls(
            workspace_root=workspace_root,
            run_store=RunStore(base_dir=str(paths.runs)) if paths is not None else RunStore(),
            ledger=ExecutionLedger(base_dir=str(paths.ledger)) if paths is not None else ExecutionLedger(),
            command_runner=command_runner,
            enable_file_locks=True,
            sandbox_session_workspace=sandbox_session_workspace,
            sandbox_session_keep=sandbox_session_keep,
            runtime_config=settings,
        )
        effective_backend = "passthrough"
        if command_runner is not None:
            if backend == "firejail":
                effective_backend = "firejail" if command_runner.available else "passthrough"
            else:
                # 非 firejail 分支按后端名通用化
                # （winjob 在 _resolve_command_runner 内已过可用性闸，语义不变）。
                effective_backend = backend if command_runner.available else "passthrough"
        container.sandbox_decision = SandboxDecision(
            requested_backend=settings.sandbox_backend,
            effective_backend=effective_backend,
            filesystem_isolation=effective_backend in {"firejail", "docker"},
            # 网络隔离事实源统一为 isolates_network()（Protocol 契约，四后端全实现）；
            # effective_backend 闸防「决策档与实际后端不符」的注入路径，getattr 兜底仅防
            # duck-typed runner 缺方法（fail-safe False）。
            network_isolation=command_runner is not None
            and command_runner.isolates_network()
            and effective_backend in {"firejail", "docker"},
            reason=(
                "passthrough explicitly selected"
                if settings.sandbox_backend.strip().lower() == "passthrough"
                else "backend unavailable or auto fallback"
                if effective_backend == "passthrough"
                else "capabilities detected at construction; execution not yet attempted"
            ),
        )
        container.ledger_retention_days = settings.ledger_retention_days
        container.run_retention_days = settings.run_retention_days
        container.run_stale_idle_hours = settings.run_stale_idle_hours
        container.prune_min_interval_seconds = settings.prune_min_interval_seconds
        # 权限档位：由 Settings 注入（非法值已在 sandbox_mode_resolved 回退 + 告警）。
        container.policy.sandbox_mode = settings.sandbox_mode_resolved
        if settings.approval_tool_list:
            container.policy.approval_tools = set(settings.approval_tool_list)
        # 沙箱强制：**仅在探测到真实后端时**把 shell 纳入沙箱工具集——passthrough
        # 平台保持零行为变更，不制造「命令已在沙箱里跑」的假象（诚实立场见 CLAUDE.md）。
        # 授权由 create_run_context 与策略同源写入 metadata，故不会出现「策略要求沙箱却
        # 未授权」导致 shell 全线被拒的整类故障。
        if settings.sandbox_enforce and command_runner is not None:
            container.policy.sandbox_tools.add("shell")
            # 告警豁免按实际网络能力判定：isolates_network() 为 Protocol 契约
            # （四后端全实现），「档位够高但网络档错配」（bridge runner + 网络关）不再靠
            # 档位集合豁免提示；daemon 不可达经 resolver 可用性闸已降级，不会走到这里。
            if not settings.sandbox_network and not command_runner.isolates_network():
                logger.info(
                    "SANDBOX_NETWORK=false but backend %r cannot restrict outbound traffic; "
                    "network isolation is NOT in effect",
                    backend,
                )
        # per-tool 沙箱 profile 映射：叠加进 policy 的 tool→profile
        # 表（默认空 dict），配合 FirejailBackend.profiles 使单个工具差异化选用参数集。
        # 无策略强制（passthrough / enforce=false）时纯配置零行为。
        tool_profiles = settings.sandbox_tool_profiles_map
        if tool_profiles:
            container.policy.sandbox_profiles.update(tool_profiles)
        # hooks 是用户自配置的本地命令：默认**不**加载（HOOKS_ENABLED=false），防不可信
        # 仓库投放的 .heagent/hooks.json 在 clone 后自动执行；路径按 workspace_root 解析
        # （缺省回退 CWD）。文件存在但未开启时告警，避免「配置了却不生效」的静默失效。
        hooks_path = Path(workspace_root or ".") / ".heagent" / "hooks.json"
        if settings.hooks_enabled:
            container.hooks = HookManager.load(hooks_path)
        elif hooks_path.exists():
            logger.warning("%s found but HOOKS_ENABLED is false; not loading (opt in via .env)", hooks_path)
        if workspace_root and not container.policy.workspace_root:
            container.policy.workspace_root = workspace_root
        return container

    def create_run_context(
        self,
        *,
        session_id: str | None = None,
        parent_run_id: str | None = None,
        source: str | None = None,
        metadata: dict[str, Any] | None = None,
        workspace_root: str | None = None,
        state_root: str | None = None,
        run_id: str | None = None,
    ) -> RunContext:
        """为一次 loop 执行造一个 ``RunContext``，并把沙箱授权写进它的 metadata。

        ``workspace_root`` 按「参数 → container → policy → 进程 cwd」回退，因为路径
        围栏与 per-run 沙箱目录都以它为基线（回退到 cwd 是最后一档，也是为了不让围栏
        失去锚点）。``state_root``（运行产物落盘根）默认钉在本容器的根——与
        ``run_store`` / ``ledger`` 同源；仅当调用方显式要求另一处落盘时才传，例如
        围栏根被换到 git worktree 时必须显式传主工作区，否则工具审计会随 worktree 移除丢失。
        授权只在真实沙箱后端在位时写入：passthrough 下不写等于保持
        「未授权即拒绝」的既有 fail-safe，而不是制造「已在沙箱里跑」的假象。会话目录
        创建失败直接抛错、不降级为无目录继续跑。

        ``run_id``（可选）让调用方**钉住**本次运行的 id，而不是由本方法生成：HTTP 入口用它把引擎
        侧 id 与传输层 ack 的 ``run_id`` 统一成同一个，从而让 ``<root>/.heagent/runs/<id>.json`` 与
        rollout 目录在**重启后**仍能按 ack 的 id 找回（此前是两个 id 空间，ack 的 id 查不到盘）。
        ``None`` = 保持既有行为（``RunContext`` 自己生成 uuid4），CLI / GUI / 子 Agent 全走这条。
        """
        root: str | None = workspace_root
        kind = (metadata or {}).get("kind")
        if kind == "cron" and root == "" and self.workspace_root is None:
            # 旧调度器用空串表示未配置根，沿用策略根或 cwd。
            root = None
        if source is None and kind in ("cron", "subagent"):
            source = kind
        if root is None:
            root = self.workspace_root
        if root is None:
            root = self.policy.workspace_root
        if root is None:
            root = str(Path.cwd().resolve())
        # 产物根与围栏根同源（container / policy 根，二者与 run_store、ledger 一致）；
        # 仅当围栏被换到别处（Story 的 git worktree 隔离）时 product root 仍留主工作区。
        product_root: str | None = state_root
        if product_root is None:
            product_root = self.workspace_root
        if product_root is None:
            product_root = self.policy.workspace_root
        if product_root is None:
            product_root = root
        fields: dict[str, Any] = {
            "session_id": session_id,
            "parent_run_id": parent_run_id,
            "source": (source or "").strip() or "unknown",
            "workspace_root": root,
            "state_root": product_root,
            "metadata": dict(metadata or {}),
        }
        if run_id is not None:
            # 只有显式钉 id 时才覆盖：不传键 ⇒ 仍由 RunContext 的 default_factory 生成 uuid4，
            # 与「传 None」区分开（模型字段是 str，不接受 None）。
            fields["run_id"] = run_id
        ctx = RunContext(**fields)
        self._check_identity(ctx)
        if self.sandbox_decision is not None:
            # 存模型本身而非 model_dump()：跨模块数据用 Pydantic（frozen），落盘时由
            # RunSnapshot.model_dump(mode="json") 统一降级成 dict，读回侧经模型校验取值。
            ctx.metadata["sandbox_decision"] = self.sandbox_decision
        # **仅在真实沙箱后端在位时**才自动授权（与 EngineContainer.default 的 enforce
        # 同条件）。后端缺席（passthrough）时不写该键——策略要求沙箱而无授权仍按既有
        # fail-safe 阻断，既不制造「已在沙箱里跑」的假象，也不放宽「未授权即拒绝」的契约。
        if self.executor.sandbox_runner is not None:
            sandboxed_tools = sorted(self.policy.sandbox_tools)
            if sandboxed_tools:
                ctx.metadata["sandboxed_tools"] = sandboxed_tools
        # 沙箱会话目录：开关开启时解析 per-run 目录并写入 metadata，
        # 由 ToolExecutor.execute_in_sandbox bind 给后端（Firejail --private 根 /
        # WinJob 子进程 cwd）。目录根锚定 workspace_root 回退链（root，上方已解析：
        # 参数→container→policy→cwd）而非进程 cwd——目录落在 file 工具围栏内；
        # 目标路径在 try 外预推导，except 严禁二次 Path.cwd() 重建（POSIX cwd 消失时
        # 二次推导会抛新异常掩盖原始错误）。目录创建失败（权限/磁盘）→ 显性失败，
        # 严禁静默降级为「无目录继续跑」。
        from heagent.tools.sandbox import sandbox_session_dir, sandbox_sessions_root

        if self._session_workspace_enabled():
            base = sandbox_sessions_root(Path(root))
            target = base / ctx.run_id
            try:
                ctx.metadata["sandbox_workspace"] = str(sandbox_session_dir(ctx.run_id, base=base))
            except OSError as exc:
                raise RuntimeError(
                    f"Failed to create sandbox session workspace {target} "
                    "(sandbox_session_workspace enabled; failing run start, no silent fallback)"
                ) from exc
        else:
            # 开关关闭：清除 caller 预含键——残留会使 executor 误 bind 过期目录。
            ctx.metadata.pop("sandbox_workspace", None)
        self._runs[ctx.run_id] = ctx
        return ctx

    def register_run_context(self, ctx: RunContext, *, locked_resume: bool = False) -> None:
        """预置或续跑上下文可能来自未经校验的 model_copy，执行前重新检查。"""
        RunContext.model_validate(vars(ctx))
        self._check_identity(ctx, locked_resume=locked_resume)
        self._runs[ctx.run_id] = ctx

    def _check_identity(self, ctx: RunContext, *, locked_resume: bool = False) -> None:
        """新运行只能关联同一引擎中仍在运行的父级。"""
        if ctx.parent_run_id is not None:
            parent = self._runs.get(ctx.parent_run_id)
            if parent is None or parent.status != RunStatus.RUNNING or ctx.parent_run_id == ctx.run_id:
                raise ValueError("parent_run_id must identify a running parent in this engine")
        existing = self._runs.get(ctx.run_id)
        if existing is None or existing is ctx:
            return
        if not locked_resume:
            raise ValueError("run_id already registered in this engine")
        # 续跑可更新进度，但不能借同名快照改变运行归属。
        for field_name in ("parent_run_id", "workspace_root", "state_root", "session_id", "started_at"):
            if getattr(existing, field_name) != getattr(ctx, field_name):
                raise ValueError(f"{field_name} does not match the registered run_id")

    def unregister_run_context(self, ctx: RunContext) -> None:
        """仅移除当前对象的登记，保留同 ID 的接替者和沙箱资源。"""
        if self._runs.get(ctx.run_id) is ctx:
            del self._runs[ctx.run_id]

    async def close_run(self, run_context: RunContext) -> None:
        """run 结束 teardown：清理该 run 的沙箱会话目录（保留/删除）。

        FR-4：正常结束路径（AgentLoop._persist_and_cache 调用）。crash 孤儿目录由
        ``housekeeping.prune_sandbox_dirs``（CLI/GUI 启动时，E40-D1）按保留期回收。
        会话非安全边界（须 OS 级沙箱兜底）。
        """
        from heagent.tools.sandbox import pop_session

        self.unregister_run_context(run_context)
        session = pop_session(run_context.run_id)
        if session is not None:
            await session.close(keep=self._session_keep_enabled())
