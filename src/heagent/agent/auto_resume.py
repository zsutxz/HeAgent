"""主循环崩溃后的自动续跑：判定器 + 扫描器。

分层口径（机制细节见 ``docs/architecture/agent.md``）：

- **续跑资格只认 engine 的 sweep 产出**：``EngineContainer.close_stale_runs_once()`` 返回的
  ``run_id`` 清单是唯一来源。收尾当场已写 FAILED 并删心跳，事后重判「status==RUNNING /
  闲置超阈 / 心跳不新鲜」必假 —— 故本模块**不**二次扫盘、**不**重新发现 RUNNING。
- 本模块只补 sweep 拿不到的三类否决：``metadata["cancelled"]`` 旁路标记（写入侧在运行栈：
  用户取消时由 ``run_lifecycle.record_user_cancel`` 落盘）、被新 run 取代（``superseded_by``，
  至今无写入侧 ⇒ 生产不可达，A81 保持 frozen）、
  **在途工具证据**（fail-closed：宁可漏报，也不静默重放不可逆副作用）。
- 单一执行者分两层：进程内「已占位 / 已开跑」集合 + **按 run** 的跨进程文件锁（锁内二次
  ``load`` 复核）；不碰 ``prune``。
- 可见性只走既有通道：不新增 ``RunEventKind`` / ``RunStatus`` 取值、不改 ``SCHEMA_VERSION``、
  不复用 ``run_resumed``（那是暂停/恢复）；落点是 ``trigger="auto"`` / ``resumed_from_iteration`` / WARNING。

依赖方向：``agent → engine.store``（快照与心跳）/ ``agent → pub.types``（跨模块模型）；
``engine/`` 侧不认识 resume。``AgentLoop`` 只在函数内延迟导入 —— ``loop.py`` 运行期导入
``run_lifecycle``，后者运行期导入本模块，模块级反向导入即成环。
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import logging
from contextlib import AsyncExitStack
from pathlib import Path
from typing import TYPE_CHECKING

from heagent.engine import RunStatus
from heagent.pub.exceptions import AgentResumeError
from heagent.pub.persist import LockReplacedError, file_lock
from heagent.pub.types import AutoResumeReport, AutoResumeVerdict, Message, ResumeCandidate, Role
from heagent.pub.workspace import WorkspacePaths

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from heagent.agent.loop import AgentLoop
    from heagent.config import Settings
    from heagent.engine import RunContext
    from heagent.engine.container import EngineContainer
    from heagent.engine.store import RunSnapshot

logger = logging.getLogger(__name__)

# ── 常数与档位 ──

#: 本进程启动最多续跑几次。**安全护栏，刻意不设配置键**（``docs/architecture/config.md`` 与
#: ``config/__init__.py`` 均前向引用本名）：崩溃 run 的手工重放不该被无意放大成循环。
AUTO_RESUME_MAX_PER_PROCESS = 1

#: 三档的合法取值，与 ``Settings.run_auto_resume_mode`` 的 ``Literal`` 同域。
AUTO_RESUME_MODES: tuple[str, ...] = ("off", "report", "resume")

#: 抢锁超时（秒）。被挡下的一方快速失败并落 ``cross_process_claimed``：续跑是后台动作，让第二个
#: 进程等一次完整 ``resume()``（可能是分钟级）没有收益，下一批 sweep 自然会再扫到同一条。
AUTO_RESUME_LOCK_TIMEOUT = 5.0

# ── 判定理由（``reason`` 的取值；带冒号的是「原因:主体」，主体供人工定位） ──
#
# 本组常量必须保持 ``REASON_`` 前缀，并与 ``docs/architecture/agent.md`` 的拒绝面枚举逐项相等
# （``test_documented_reject_reasons_match_the_code`` 守卫）。

REASON_OK = "ok"  # 三信号干净且无在途证据 ⇒ 进入续跑路径
REASON_IN_FLIGHT_TOOL = "in_flight_tool"  # 在途工具证据（fail-closed，默认拒）
REASON_CANCELLED = "cancelled"  # metadata["cancelled"] 为真（用户已取消）
REASON_SUPERSEDED = "superseded_by"  # 已被更新的 run 取代（带取代者 run_id）
REASON_COMPLETED = "already_completed"  # 快照已 COMPLETED，续跑只会拿到缓存答案
# 以下两条只由「已收尾快照重算」判据（``judge_closed_auto_resume``）产出：
REASON_NOT_CLOSED = "not_closed"  # 快照仍是 RUNNING：sweep 还没收尾，重算不当它可续
REASON_ALREADY_RESUMED = "already_resumed"  # 盘上留着自动续跑痕迹（标记或重放起点），不再续
# 以下只在扫描/投递层出现（判定器不产出）：
REASON_ALREADY_ATTEMPTED = "already_attempted"  # 本进程已占位
REASON_MAX_PER_PROCESS = "max_per_process"  # 触到 AUTO_RESUME_MAX_PER_PROCESS
REASON_SNAPSHOT_MISSING = "snapshot_missing"  # 二次 load 找不到快照
REASON_JUDGE_ERROR = "judge_error"  # 判定器抛错（单 run 级降级，不外抛）
REASON_RESUME_FAILED = "resume_failed"  # resume() 自身抛错（占位保留、不重试）
REASON_CANCELLED_BY_SHUTDOWN = "cancelled_by_shutdown"  # 标记已落盘后续跑被关停/取消打断
# 三个占位/互斥值排查方向不同，刻意分开：按 run 的跨进程占位 / 本进程已占位 / 整批级互斥。
REASON_CROSS_PROCESS_CLAIMED = "cross_process_claimed"  # 另一进程持有这条 run 的续跑锁
REASON_WORKSPACE_BUSY = "workspace_busy"  # 同一 workspace 有前台 run，整批让行（可重试，见 requeue）

# ── 可见性标记（只走 details / metadata / 日志三条**既有**通道） ──
#
# 写入侧 = 本模块 ``_mark_auto_resume``（落盘后 resume，metadata 随 ``_ResumeState`` 进入续跑）；
# 读侧 = ``run_lifecycle.init_or_resume``（details）与 ``on_run_failed``（error 前缀）。

#: 快照 ``metadata`` 上的「本次是一次**自动**续跑」标记键（读侧真值口径）。
AUTO_RESUME_METADATA_KEY = "auto_resume"
#: 快照 ``metadata`` 上的「**用户**已显式取消过这条 run」标记键。
#:
#: 读侧在本模块（``_rejection`` 的真值判定，命中即 ``REASON_CANCELLED``）；写入侧在运行栈
#: （``run_lifecycle.record_user_cancel``，取消分支持本 run 的执行权锁写盘）——两侧共用一个
#: 常量，避免字符串口径分裂。写入只发生在**用户发起**的取消（HTTP/WS ``cancel_run``、GUI
#: ``bridge.cancel``、CLI 双 Esc / Ctrl+C）；服务关停 / drain / 看门狗超时的取消**不写**
#: （那些 run 的续跑兜底仍是 sweep + ``already_resumed``，A81 / 2026-12-08 裁定）。
CANCELLED_METADATA_KEY = "cancelled"
#: 重放起点所在的 ``metadata`` 键：最近轮边界（``AutoResumeVerdict.resumed_from_iteration``）。
RESUMED_FROM_ITERATION_KEY = "resumed_from_iteration"
#: ``run_started.details["trigger"]`` 的取值；手工 ``resume()`` 不带该键。
AUTO_RESUME_TRIGGER = "auto"
#: 自动续跑自身失败时 ``error`` 的前缀（唯一落点：``run_lifecycle.on_run_failed``）。
AUTO_RESUME_ERROR_PREFIX = "auto-resume attempted:"


def _exc_brief(exc: BaseException, *, limit: int = 200) -> str:
    """把异常压成**有界**的一行（``类型: 截断后的消息``），只用于日志。

    ``AgentResumeError`` / provider 侧异常的消息里可能带快照字段或模型输出片段，而逐 run 日志的
    定位只需要「哪类错、大意在说什么」—— 异常原文整段落盘换不来可检索性，反成内容泄漏面。
    """
    text = str(exc)
    if len(text) > limit:
        text = f"{text[:limit]}…(truncated {len(text)} chars)"
    return f"{type(exc).__name__}: {text}"


def _log_run_skip(reason: str, run_id: str, exc: BaseException) -> None:
    """逐 run 降级的唯一日志出口：七处调用点同形（warning 级，reason / run_id / error 三字段）。"""
    logger.warning("run_auto_resume reason=%s run_id=%s error=%s", reason, run_id, _exc_brief(exc))


def is_auto_resume(run_context: RunContext | None) -> bool:
    """该 run 上下文是否带「本次是自动续跑」标记（键缺失 / 假值 = 手工路径）。

    读侧只有本函数一处，各可见性落点不各写一遍判定。
    """
    if run_context is None:
        return False
    metadata = run_context.metadata or {}
    return bool(metadata.get(AUTO_RESUME_METADATA_KEY))


# ── 进程内状态（单一执行者的进程内那一半） ──
#
# 模块级而非容器级：两个扫描器实例可能由不同容器/不同入口装配（CLI 主引擎与内嵌网页
# handler 就是刻意隔离的两套），而「同一 run 在本进程最多一个执行者」是**进程**级承诺。
_ATTEMPTED_RUN_IDS: set[str] = set()

#: 本进程**真正开跑**过的续跑集合 —— ``AUTO_RESUME_MAX_PER_PROCESS`` 只按它计数。
#:
#: 与 ``_ATTEMPTED_RUN_IDS`` 必须分开：占位发生在抢跨进程锁**之前**，被 ``cross_process_claimed`` /
#: 锁内 ``already_resumed`` / ``not_closed`` 挡下的候选一次都没真续跑；额度若按占位计，这些路径会
#: 白烧掉唯一额度，后续候选全落 ``max_per_process`` 且不回灌（回灌只挂在 ``workspace_busy``）
#: ⇒ 这批候选永久丢失。额度只在 ``resume()`` 真正被调用的那一刻记，失败的 ``resume()`` 仍计（不重试）。
_RESUMED_RUN_IDS: set[str] = set()


def reset_auto_resume_state() -> None:
    """清空「本进程已占位 / 已开跑」两份集合（进程启动时天然为空；测试逐例隔离用）。"""
    _ATTEMPTED_RUN_IDS.clear()
    _RESUMED_RUN_IDS.clear()


def attempted_run_ids() -> frozenset[str]:
    """本进程已占位的 ``run_id`` 快照（只读；判据与排障用）。"""
    return frozenset(_ATTEMPTED_RUN_IDS)


def resumed_run_ids() -> frozenset[str]:
    """本进程**真开跑**过的 ``run_id`` 快照（只读；额度判据与排障用）。"""
    return frozenset(_RESUMED_RUN_IDS)


def effective_mode(config: object) -> str:
    """把「总开关 + 档位」归一化为**生效**档位：``enabled`` 为假 ⇒ 一律 ``off``。

    ``run_auto_resume_enabled`` 管「有没有」，``run_auto_resume_mode`` 管「做到哪」；关掉总开关
    时档位键可能残留上一次的 ``resume``。归一化只在**这一处**求值（配置层刻意不实现，避免
    两处判定漂移）。

    认不出的输入（缺键 / 怪值 / 非 Settings）一律按 ``off`` 处理 —— fail-closed，不猜。
    """
    if not getattr(config, "run_auto_resume_enabled", False):
        return "off"
    mode = getattr(config, "run_auto_resume_mode", "off")
    return mode if mode in AUTO_RESUME_MODES else "off"


# ── 判定器（纯函数） ──


def _in_flight_tool_id(messages: Sequence[Message]) -> str | None:
    """返回一条「已发出但无对应结果」的工具调用 id；全部配对则 ``None``。

    口径：assistant 消息 ``tool_calls`` 里的每个 ``call.id`` 都要求**其后**存在
    ``role=tool`` 且 ``tool_call_id == call.id`` 的消息；先到结果、后发调用不算配对。
    快照只在轮边界 checkpoint，故「带 tool_calls 却缺结果」正是「崩溃停在工具执行中」的形状
    —— 此时续跑会重放那个 call（ledger 只对记账过的调用幂等），默认必须拒。
    """
    pending: dict[str, None] = {}  # 保序集合：按出现顺序记未配对 id
    for message in messages:
        if message.role is Role.ASSISTANT:
            for call in message.tool_calls or ():
                pending[call.id] = None
        elif message.role is Role.TOOL and message.tool_call_id:
            pending.pop(message.tool_call_id, None)
    return next(iter(pending), None)


def _rejection(
    snapshot: RunSnapshot,
    messages: Sequence[Message],
    *,
    superseded_by: str | None,
) -> AutoResumeVerdict | None:
    """两个判定器共用的前四项否决（风险最高的排最前）；都未命中返回 ``None``。"""
    iteration = snapshot.context.iteration
    in_flight = _in_flight_tool_id(messages)
    if in_flight is not None:
        return AutoResumeVerdict(
            resumable=False,
            reason=f"{REASON_IN_FLIGHT_TOOL}:{in_flight}",
            resumed_from_iteration=iteration,
            in_flight_tool=True,
        )
    if bool((snapshot.context.metadata or {}).get(CANCELLED_METADATA_KEY)):
        return AutoResumeVerdict(resumable=False, reason=REASON_CANCELLED, resumed_from_iteration=iteration)
    if superseded_by:
        return AutoResumeVerdict(
            resumable=False,
            reason=f"{REASON_SUPERSEDED}:{superseded_by}",
            resumed_from_iteration=iteration,
        )
    if snapshot.context.status is RunStatus.COMPLETED:
        return AutoResumeVerdict(resumable=False, reason=REASON_COMPLETED, resumed_from_iteration=iteration)
    return None


def judge_auto_resume(
    snapshot: RunSnapshot,
    messages: Sequence[Message],
    *,
    superseded_by: str | None,
) -> AutoResumeVerdict:
    """判定一个**已收尾**快照能否自动续跑；纯函数，无 I/O、不读时钟。

    刻意**不**检查 ``status == RUNNING`` / 闲置时长 / 心跳：sweep 收尾当场已写 FAILED 并删心跳，
    这些信号事后必假。唯一读取的状态是 ``COMPLETED`` —— 续跑只会拿到缓存答案，重判必须仍然拒
    （``scan_once`` 幂等的另一半）。

    否决顺序（多信号同时命中时 ``reason`` 取第一个，**风险最高的排最前**）：
    ``in_flight_tool`` → ``cancelled`` → ``superseded_by`` → ``already_completed``。

    ``cancelled`` 走**真值口径**而非 ``is True``：``metadata["cancelled"]`` 的写入侧只在运行栈
    （用户取消时 ``run_lifecycle.record_user_cancel`` 落盘），键缺失或为假值 = 无取消标记 ⇒ 放行；
    一旦有真值（含无法解释的怪值）就按「判到取消」拒续 —— fail-closed 侧永不误放。

    ``messages`` 由调用方给（扫描器传 ``snapshot.messages``）：判定器的可测性不依赖 store。
    """
    rejected = _rejection(snapshot, messages, superseded_by=superseded_by)
    if rejected is not None:
        return rejected
    return AutoResumeVerdict(resumable=True, reason=REASON_OK, resumed_from_iteration=snapshot.context.iteration)


def judge_closed_auto_resume(
    snapshot: RunSnapshot,
    messages: Sequence[Message],
    *,
    resumed_from_iteration_key: str = RESUMED_FROM_ITERATION_KEY,
) -> AutoResumeVerdict:
    """判定一个**已在盘上收尾**的快照能否续跑；纯函数，无 I/O、不读时钟。

    与 :func:`judge_auto_resume` 分成两个函数：那个判据的入参是 sweep 当场返回的清单，靠
    「不在清单里 ⇒ 不可续」承载三信号；本函数的调用方只有盘上快照、没有清单 —— **可续资格必须由
    快照自己证明**，故这里要求 ``status == FAILED``（已收尾）并要求盘上不留自动续跑痕迹。合成一个
    函数会把「清单缺席」误读成「三信号不满足」，也会让 sweep 路径多出「重算」分支。

    否决顺序（多信号同时命中取第一个，风险最高的排最前；前四项与 ``judge_auto_resume`` 共用 ``_rejection``）：
    ``in_flight_tool`` → ``cancelled`` → ``superseded_by`` → ``already_completed`` →
    ``not_closed`` → ``already_resumed``。

    另一进程**正在**续跑时会先命中 ``not_closed``（``init_or_resume`` 进主循环前先落一次 ``RUNNING`` 检查点）：
    「谁在跑」由锁层回答，「快照还能不能续」由本函数回答；收尾后再重算才读到 ``already_resumed``。

    ``already_resumed`` 的判据是「盘上有痕迹」：``AUTO_RESUME_METADATA_KEY`` 为真，或
    ``resumed_from_iteration`` 键**存在**（用 ``is not None`` —— 第 0 轮边界是合法重放起点，真值判据
    会把它漏成可续）。痕迹残留只会让重算少报，不会重复投递。
    """
    rejected = _rejection(snapshot, messages, superseded_by=_superseded_by(snapshot))
    if rejected is not None:
        return rejected
    iteration = snapshot.context.iteration
    if snapshot.context.status is not RunStatus.FAILED:
        return AutoResumeVerdict(resumable=False, reason=REASON_NOT_CLOSED, resumed_from_iteration=iteration)
    metadata = snapshot.context.metadata or {}
    if is_auto_resume(snapshot.context) or metadata.get(resumed_from_iteration_key) is not None:
        return AutoResumeVerdict(resumable=False, reason=REASON_ALREADY_RESUMED, resumed_from_iteration=iteration)
    return AutoResumeVerdict(resumable=True, reason=REASON_OK, resumed_from_iteration=iteration)


def _downgrade_when_trace_present(snapshot: RunSnapshot, verdict: AutoResumeVerdict) -> AutoResumeVerdict:
    """扫描层补一道**盘面**判据：判可续但盘上留着自动续跑痕迹 ⇒ 改判 ``already_resumed``。

    放在扫描层而不改 :func:`judge_auto_resume`：那个判定器的契约是「只看 sweep 清单 + 快照三信号」，
    而扫描层正是把「清单」与「盘面」两份证据合起来的地方。少了这一步，``report`` 档会把一条
    **已被自动续跑、随后被杀、再被 sweep 收尾**的 run 报成 ``resumable``，而 ``resume`` 档在锁内
    按 :func:`judge_closed_auto_resume` 判成 ``already_resumed`` 跳过 ⇒ 两档结论相反。

    痕迹判据与 :func:`judge_closed_auto_resume` 的 ``already_resumed`` 同口径。
    """
    if not verdict.resumable:
        return verdict
    metadata = snapshot.context.metadata or {}
    if is_auto_resume(snapshot.context) or metadata.get(RESUMED_FROM_ITERATION_KEY) is not None:
        return AutoResumeVerdict(
            resumable=False,
            reason=REASON_ALREADY_RESUMED,
            resumed_from_iteration=verdict.resumed_from_iteration,
            in_flight_tool=verdict.in_flight_tool,
        )
    return verdict


def _executed_entries(report: AutoResumeReport) -> list[str]:
    """把 ``executed`` 渲染成 ``<run_id>@<重放起点>`` 条目，与 ``report`` 档 ``resumable`` 栏同形。

    重放起点只带在 ``report.resumable`` 的条目上；``executed ⊆ resumable`` 故回查恒能命中，落空时
    退化成裸 ``run_id``，不让汇总行因一个字段丢失而消失。
    """
    boundaries = {c.run_id: c.resumed_from_iteration for c in report.resumable}
    return [f"{run_id}@{boundaries[run_id]}" if run_id in boundaries else run_id for run_id in report.executed]


def _superseded_by(snapshot: RunSnapshot) -> str | None:
    """读取代标记（「同工作区已有更新 run」的 run_id）；写入侧不在本模块。

    只认非空字符串，其余形态一律当「无标记」—— 判不出取代就不判，续跑资格仍由 sweep 清单承载。
    """
    raw = (snapshot.context.metadata or {}).get("superseded_by")
    return raw if isinstance(raw, str) and raw else None


# ── 跨进程占位锁 ──


def _lock_dir(workspace_root: str | Path | None = None) -> Path:
    """跨进程锁根 = 工作区的运行态数据根（``workspace_root`` 缺省取进程 cwd）。

    锁文件是工作区根的纯函数（与 ``RunStore.execution_lock_path`` 同一推导口径）：共享同一数据根的进程
    无论从哪个 cwd 启动都算到同一把锁；项目树里不留锁文件。它保护的快照自 2026-12-09 起落在项目声明区
    （``<root>/.heagent/runs/``）——两者由同一个工作区根推导，落点不同：本锁留数据根，快照随项目走。
    """
    root = Path(workspace_root).expanduser().resolve() if workspace_root else Path.cwd().resolve()
    return WorkspacePaths.from_root(root).data_root


def _claim_lock_path(run_id: str, workspace_root: str | Path | None = None) -> Path:
    """跨进程占位锁文件：**按 run** 一文件（``<数据根>/auto_resume-<run_id>.lock``）。

    数据根按 ``workspace_root`` 推导（:func:`_lock_dir`；缺省 = 进程 cwd）。**调用方必须传它保护的那条
    快照所在的工作区根**：占位锁与它保护的 ``<root>/.heagent/runs/<run_id>.json`` 必须由同一个工作区根推导
    （落点不同：锁在数据根，快照在项目声明区），否则从子目录启动的进程（``cwd`` ≠ 工作区根）会把占位锁
    落进另一个数据根，按 run 的跨进程互斥对它就失效了
    —— 闸门锁（:func:`workspace_lock_path`）一直按工作区根推导，两把锁的落点口径必须一致。

    按 run 而不是「整批一把锁」：临界区含分钟级的 ``resume()``，整批一把锁会让「A 进程正在续
    run-1」把 B 进程**所有** run 的续跑一起挡掉，而它们互不相干；按 run 分文件后被挡下的只有同一个 run。

    ``run_id`` 直接参与文件名：本模块的调用方只有 ``sweep`` 输出的清单，而 ``RunStore.list_runs()``
    取的是磁盘文件名的 stem ⇒ 不可能带路径分隔符。**保证的边界**：``RunContext.run_id`` 与
    ``RunStore`` 都不做单段校验 —— 若将来接到用户可控的 run_id，拼路径即成写越界面，入口处须先校验。

    锁文件**刻意不删**（同 ``file_lock`` 的 unlink 竞态；advisory 锁随进程退出自动释放，不留死锁）。
    """
    return _lock_dir(workspace_root) / f"auto_resume-{run_id}.lock"


def workspace_lock_path(workspace_root: str | Path | None = None) -> Path:
    """workspace 闸门锁文件：**唯一推导点** ``<数据根>/workspace-<sha256(root)[:16]>.lock``。

    前台 run（``run_lifecycle._hold_workspace_lock``）与续跑批次（``AutoResumeScanner._resume_all``）
    **必须**算出同一个文件名，否则闸门形同不存在 —— 故推导只此一处，别在调用点各写一份 ``sha256``。
    进文件名的是摘要而非路径本体：Windows 路径含 ``:`` / 空格，整条路径还会撑爆文件名长度上限。

    ``workspace_root`` 缺省 = 当前进程 cwd（「workspace = 进程 cwd」的既有约定），两侧不传也算到
    同一把锁。落点由**同一个** ``workspace_root`` 推导（:func:`_lock_dir`）⇒ 锁文件是它的纯函数，
    与各自 cwd 无关：显式传根的入口与从工作区根启动的入口算到同一个文件。
    一条边界：**跨机器**的两个进程（NFS 等）不共享此锁（advisory 锁靠本地文件系统语义）。
    """
    root = Path(workspace_root).expanduser().resolve() if workspace_root else Path.cwd().resolve()
    digest = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:16]
    return _lock_dir(root) / f"workspace-{digest}.lock"


# ── 扫描器 ──


class AutoResumeScanner:
    """可续扫描器：``report`` 档只列不跑（``scan_once``）、``resume`` 档投递续跑（``submit``）。

    两个入口都只吃 **sweep 返回的 run_id 清单**，候选集不来自二次扫盘。实例状态只有
    ``last_report``（给可见性日志读，不重算第二遍）；执行者状态住模块级集合（进程级，跨实例共享）。
    """

    def __init__(
        self,
        config: Settings,
        container: EngineContainer,
        loop_factory: Callable[[], AgentLoop],
        *,
        workspace_root: str | None = None,
        requeue: Callable[[list[str]], None] | None = None,
    ) -> None:
        """``config`` 只用来求生效档位；``container`` 提供 run_store；``loop_factory`` 延迟到
        真要续跑时才被调用（``report`` 档恒定零构造）。

        ``workspace_root`` 是 workspace 闸门的键（见 ``workspace_lock_path``）：缺省（老构造点）
        与 ``run_lifecycle._hold_workspace_lock`` 同法回落 cwd ⇒ 两侧仍算到同一把锁。
        ``requeue`` 是闸门忙时的**回灌**回调（见字段注释）：不给就只记 skip、候选不再重试。
        """
        self._config = config
        self._container = container
        self._loop_factory = loop_factory
        self._workspace_root = workspace_root
        #: 闸门忙时把候选**回灌**给调用方（生产装配 = 灌回 ``loop._pending_auto_resume``）。
        #: 挂起清单只在内存里，而本进程的 sweep 单闸不会再来一次、快照也已是 FAILED（下一进程的
        #: sweep 只收 RUNNING）⇒ 不回灌的候选彻底没有消费者。缺省 ``None`` = 不回灌。
        self._requeue = requeue
        self.mode = effective_mode(config)
        #: 最近一次扫描/投递的产出；未跑过为 ``None``。
        self.last_report: AutoResumeReport | None = None

    # ── report 档唯一入口 ──

    async def scan_once(self, candidate_ids: Sequence[str]) -> AutoResumeReport:
        """只产出可续清单，**零执行**（不调 ``loop_factory``、不调 ``resume``）。

        可重复调用且同一输入结果幂等：判定是纯函数的，读的又是同一份已收尾快照。

        产出后打**一条** WARNING —— ``report`` 档的**唯一可见性出口**（该档不写事件、不跑
        ``resume``），从 ``logs/`` 一行就能读出「可续清单 + 重放起点 + 拒绝原因」。``resume`` 档的
        清单出口是 ``_resume_all`` 收尾那条同形汇总行（``resumable`` 栏换成 ``executed``）。

        空清单不产日志（sweep 没东西可续是稳态）。带在途工具证据的候选判拒，其工具 id 随
        ``skipped`` 栏的 ``in_flight_tool:<call_id>`` 落盘。
        """
        report = AutoResumeReport(candidate_ids=list(candidate_ids))
        for run_id in candidate_ids:
            await self._judge_into(report, run_id)
        self.last_report = report
        if report.candidate_ids:
            self._log_summary(report, "resumable", [f"{c.run_id}@{c.resumed_from_iteration}" for c in report.resumable])
        return report

    # ── resume 档唯一入口 ──

    def submit(self, candidate_ids: Sequence[str]) -> asyncio.Task[AutoResumeReport] | None:
        """把候选交给**单个**后台 task（扫描与投递在 task 内串行，逐条判定→占位→续跑）。

        同步方法：本方法自身不占位（占位在 task 体内的 ``_claim``），「两扫描器并发只有一个
        进入续跑」靠的是 ``_claim`` 的**同步原子性**（先 ``add`` 再投递、整段无 ``await``），
        而不是「本方法没有 await」—— 别把 ``_claim`` 挪出 ``_resume_all`` 或给它加 await 前置。
        ``mode != "resume"`` 或无候选 ⇒ 返 ``None``，一个 ``AgentLoop`` 都不构造。
        """
        if self.mode != "resume" or not candidate_ids:
            return None
        return asyncio.create_task(self._resume_all(list(candidate_ids)))

    # ── 内部：判定 / 占位 / 续跑 ──

    def _log_summary(
        self, report: AutoResumeReport, column: str, entries: Sequence[str], *, cancelled: bool = False
    ) -> None:
        """打一条批次汇总行（各档的清单出口）；四处汇总行同形，栏名与取消标记是仅有的差异。"""
        template = "run_auto_resume mode=%s candidates=%d " + column + "=[%s] skipped=[%s]"
        if cancelled:
            template += " cancelled=true"
        logger.warning(
            template,
            self.mode,
            len(report.candidate_ids),
            " ".join(entries),
            " ".join(f"{c.run_id}:{c.reason}" for c in report.skipped),
        )

    async def _judge_into(self, report: AutoResumeReport, run_id: str) -> AutoResumeVerdict | None:
        """load + judge 一条候选并把结果落进 ``report``；拿不到快照或判定器抛错返 ``None``。

        判定器之后立刻过一道 :func:`_downgrade_when_trace_present`：``report`` 与 ``resume`` 两档
        共用本方法，痕迹在这里统一生效，两档对同一条 run 的结论才不会相反。
        """
        try:
            snapshot = await self._container.run_store.load(run_id)
            if snapshot is None:
                report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_SNAPSHOT_MISSING))
                return None
            verdict = judge_auto_resume(snapshot, snapshot.messages, superseded_by=_superseded_by(snapshot))
            verdict = _downgrade_when_trace_present(snapshot, verdict)
        except Exception as exc:  # 单 run 级降级：读快照与判定都不外抛（架构「失败处理」）
            _log_run_skip(REASON_JUDGE_ERROR, run_id, exc)
            report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_JUDGE_ERROR))
            return None
        entry = ResumeCandidate(
            run_id=run_id,
            resumed_from_iteration=verdict.resumed_from_iteration,
            in_flight_tool=verdict.in_flight_tool,
            reason=verdict.reason,
        )
        (report.resumable if verdict.resumable else report.skipped).append(entry)
        return verdict

    def _claim(self, run_id: str) -> str | None:
        """进程内占位：**先 add 再投递**（投递失败也保留）；返回挡下它的原因，``None`` = 抢到。

        ``already_attempted`` 读占位集合，``max_per_process`` 读**已开跑**集合 —— 额度不按占位计数，
        理由见 ``_RESUMED_RUN_IDS`` 的定义处。
        """
        if run_id in _ATTEMPTED_RUN_IDS:
            return REASON_ALREADY_ATTEMPTED
        if len(_RESUMED_RUN_IDS) >= AUTO_RESUME_MAX_PER_PROCESS:
            return REASON_MAX_PER_PROCESS
        _ATTEMPTED_RUN_IDS.add(run_id)
        return None

    async def _confirm_under_lock(self, run_id: str) -> AutoResumeVerdict | None:
        """跨进程锁内的**二次确认**：重新 load + 按「已收尾快照」口径判定，不写 ``report``。

        第一次判定发生在抢锁之前，两个进程可能在同一窗口各自判出「可续」—— 真正的裁决点在锁
        **里面**：谁先写下 ``metadata["auto_resume"]`` 标记，谁就拥有这条 run；后进来的一方在锁内
        重读盘，看到标记即落 ``already_resumed``。

        必须用 :func:`judge_closed_auto_resume`：``judge_auto_resume`` **不读**盘上的续跑痕迹（三信号
        靠 sweep 清单承载），拿它做二次确认会漏判「另一进程刚写完标记」⇒ 同一 run 被续两遍。

        返回 ``None`` = 这一轮拿不到可用判定（快照消失 / 判定器抛错），由调用方记
        ``snapshot_missing``（降级口径与 ``_judge_into`` 一致，但不往 ``report`` 重复写）。
        """
        try:
            snapshot = await self._container.run_store.load(run_id)
            if snapshot is None:
                return None
            return judge_closed_auto_resume(snapshot, snapshot.messages)
        except Exception as exc:  # 单 run 级降级：锁内判定同样不外抛
            _log_run_skip(REASON_JUDGE_ERROR, run_id, exc)
            return None

    async def _mark_auto_resume(self, run_id: str, verdict: AutoResumeVerdict) -> bool:
        """把「本次是自动续跑」与重放起点写进快照 ``metadata``，**先落盘再** ``resume()``。

        为什么落在盘上而不是 ``resume_runtime.build_resume_state`` 里：``build_resume_state``
        载入的是**磁盘**快照，其 ``context`` 会被原样当作 ``_ResumeState.run_context`` 交给
        ``init_or_resume`` / ``on_run_failed`` ⇒ metadata 随行即三处可见性自然成立，无须改
        ``resume_runtime``（其它 entry 的写集）。

        **锁覆盖整段读改写**（2026-12-08 审查 L5）：标记写与「人工续跑者刚落的 init checkpoint」
        是同一份快照上的两次读改写；本方法只持**跨进程占位锁**（它保护的是「谁拥有这条 run」），
        不持执行权锁 ⇒ 两者交错时整体后写的赢：标记被覆写（终态一致，代价是这条 run 从此被
        ``already_resumed`` 排除、漏续一次）或反向留「FAILED + 标记」。故与
        :meth:`_record_failed_before_start` 同形：取 ``execution_lock_path``（非阻塞）后一直持有到
        写完盘；拿不到即说明另一个执行者正在这条 run 上干活，**一个字都不写**、返回 ``False``，
        由调用方落 ``cross_process_claimed``（并发现实，不是失败）。

        返回 ``True`` = 标记已落盘（或快照已消失——那由 ``resume()`` 自己以 ``AgentResumeError``
        显性失败，属既有口径）；``False`` = 执行权被别人持有，本进程什么都没写。

        写失败由调用方归入 ``resume_failed``（占位保留、不重试，INV-7）。
        """
        stack = AsyncExitStack()
        try:
            await stack.enter_async_context(file_lock(self._container.run_store.execution_lock_path(run_id), timeout=0))
        except OSError as exc:
            # 逐 run 日志走模块唯一出口（与 ``_handle_resume_refusal`` 同形、同 reason）：并发现实，
            # 不是故障——汇总行里它与「resume() 抢不到执行权锁」不可区分，这正是想要的。
            _log_run_skip(REASON_CROSS_PROCESS_CLAIMED, run_id, exc)
            return False
        try:
            snapshot = await self._container.run_store.load(run_id)
            if snapshot is None:
                return True  # 快照在判定后消失：交给 ``resume()`` 显性失败（既有口径）
            snapshot.context.metadata[RESUMED_FROM_ITERATION_KEY] = verdict.resumed_from_iteration
            snapshot.context.metadata[AUTO_RESUME_METADATA_KEY] = True
            await self._container.run_store.save(snapshot)
            return True
        finally:
            try:
                await stack.aclose()
            except Exception:  # 释放失败不改变「标记已落盘」的结论（advisory 锁随进程退出释放）
                logger.debug("auto-resume mark: releasing execution lock of %s failed", run_id, exc_info=True)

    async def _record_failed_before_start(self, run_id: str) -> None:
        """``resume()`` 在**进入** ``run()`` 之前就失败时的善后：补 error 前缀 + 摘标记。

        ``run_lifecycle.on_run_failed`` 只在已经进了 ``run()`` 之后才有机会加前缀；而
        ``build_resume_state`` 抛 ``AgentResumeError``（快照被并发 prune / 不可解析）时根本没有 run
        生命周期，``_mark_auto_resume`` 却已把标记落盘 ⇒ 不补这一手，盘上会留「带自动标记但不带
        前缀」的形态，事后人工 ``resume()`` 同一 run 还会被误标成 ``trigger="auto"``。

        **另一执行者持有时一个字都不写**：本方法最常见的触发成因就是「这条 run 已经有人在跑」
        （人工续跑抢先拿到执行权锁，``run_lifecycle._acquire_execution_lock`` 抛 ``AgentResumeError``），
        那时盘上那份快照归在途的 run 所有——往上写 ``error`` 只会让一条正跑着的 RUNNING 快照
        看起来「失败过」。

        **锁覆盖整段读改写，不是「探一下就放」**：探针式（拿到即放）会在探测与 ``save`` 之间留一个窗口
        —— 对方恰好在这个窗口取锁开跑并 checkpoint，本方的 ``save`` 就会用探测时读到的旧快照把对方
        刚落的进度整份覆写，正是执行权锁要消灭的形状。故取锁后一直持有到写完盘（与执行者用同一把锁
        ``RunStore.execution_lock_path``，非阻塞、拿不到即整段跳过）。
        """
        stack = AsyncExitStack()
        try:
            await stack.enter_async_context(file_lock(self._container.run_store.execution_lock_path(run_id), timeout=0))
        except OSError as exc:
            logger.debug(
                "auto-resume cleanup skipped: run %s is held by another executor (%s)", run_id, _exc_brief(exc)
            )
            return
        # 善后本身失败不该盖住原始失败：``_apply_failed_before_start`` 内部已逐处记条，释放失败也只记 debug。
        try:
            await self._apply_failed_before_start(run_id)
        finally:
            try:
                await stack.aclose()
            except Exception:  # 释放失败不改变善后结论（advisory 锁随进程退出释放）
                logger.debug("auto-resume cleanup: releasing execution lock failed for %s", run_id, exc_info=True)

    async def _apply_failed_before_start(self, run_id: str) -> None:
        """持有执行权锁期间真正做的善后：摘标记 + 补 ``error`` 前缀（见 :meth:`_record_failed_before_start`）。"""
        try:
            snapshot = await self._container.run_store.load(run_id)
        except Exception as exc:  # 善后读盘失败只记一条，不掩盖原始失败
            _log_run_skip("cleanup_failed", run_id, exc)
            return
        if snapshot is None or not is_auto_resume(snapshot.context):
            return
        if snapshot.context.status is RunStatus.COMPLETED:
            # 这条 run 已在别处跑完（我们只输在起跑线上）：善后无事可做，往成功快照里写 `error`
            # 只会伪造一次失败。
            return
        snapshot.context.metadata.pop(AUTO_RESUME_METADATA_KEY, None)
        error = snapshot.error or ""
        if not error.startswith(AUTO_RESUME_ERROR_PREFIX):
            snapshot.error = f"{AUTO_RESUME_ERROR_PREFIX} {error}".strip()
        try:
            await self._container.run_store.save(snapshot)
        except Exception as exc:
            _log_run_skip("cleanup_failed", run_id, exc)

    async def _execution_lock_is_held(self, run_id: str) -> bool:
        """这条 run 的执行权锁是否被**别人**持有（非阻塞探一次，拿到即放）。

        只服务一件事：把「并发现实」与「真失败」分开。``resume()`` 抛 ``AgentResumeError`` 既可能是
        快照缺失（真失败，要补 error 前缀），也可能是「另一执行者正跑这条 run」
        （``run_lifecycle._acquire_execution_lock`` 的 fail-closed）。两者记同一个 ``resume_failed``
        会让正常并发看起来像故障。探测拿到锁 ⇒ 无人持有 ⇒ ``False``。

        探针本身**不写盘**（只 ``open`` + 锁 + 释放）：不能借用 :meth:`_record_failed_before_start`
        那条路径，它的语义是「持锁写善后」，调用方这里是「先别写、只判」。
        """
        try:
            async with file_lock(self._container.run_store.execution_lock_path(run_id), timeout=0):
                return False
        except OSError as exc:
            if isinstance(exc, LockReplacedError):
                # 拿不到不一定是「有人在跑」：回收方在取锁窗口里换掉了锁文件也会走到这里。
                # 处置不变（按「已有人管」跳过，下一批 sweep 自然重来），只是日志要能分辨。
                logger.debug("execution lock of %s was replaced while probing (%s)", run_id, _exc_brief(exc))
            return True

    async def _handle_resume_refusal(self, report: AutoResumeReport, run_id: str, exc: BaseException) -> None:
        """``resume()`` 抛 ``AgentResumeError`` 之后的分流：并发现实 vs 真失败。

        两种成因共用一个异常类型：快照缺失（真失败，要补 ``error`` 前缀）与「另一执行者正跑这条
        run」（``run_lifecycle._acquire_execution_lock`` 的 fail-closed）。后者**一个字都不写**
        ——往在途快照写 ``error`` 或摘标记都会覆写对方的 checkpoint——只把 reason 记成
        ``cross_process_claimed``（与占位锁被拒同族），不烧额度、不记失败（否则正常并发在汇总行
        里长得像故障）。抽成方法只为把这条分流从 ``_resume_candidates`` 的分支密度里拿出来。
        """
        if await self._execution_lock_is_held(run_id):
            _log_run_skip(REASON_CROSS_PROCESS_CLAIMED, run_id, exc)
            report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_CROSS_PROCESS_CLAIMED))
            return
        await self._record_resume_failure(report, run_id, exc)

    async def _record_resume_failure(self, report: AutoResumeReport, run_id: str, exc: BaseException) -> None:
        """``resume()`` / 标记落盘失败的回流：一条逐 run 失败日志 + error 前缀善后 + 记 skip。

        抽出来的原因：``OSError`` 一族在**抢锁**与**执行**两处都会出现，而处置相反（前者
        ``cross_process_claimed`` 跳过、后者 ``resume_failed`` 善后）。调用方用「锁是否已拿到」
        分流后，两条路径共用这一处善后，免得同一段善后抄两遍、只改了其中一处。
        """
        _log_run_skip(REASON_RESUME_FAILED, run_id, exc)
        # 进 ``run()`` 就失败的形态（``build_resume_state`` 抛错）没有 ``on_run_failed`` 加前缀 ⇒ 这里补。
        await self._record_failed_before_start(run_id)
        report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_RESUME_FAILED))

    async def _clear_auto_resume_mark(self, run_id: str) -> bool:
        """摘掉 ``metadata["auto_resume"]``（取消路径专用：**不加** error 前缀、**不**改状态）。

        与 :meth:`_record_failed_before_start` 的差异是刻意的：**取消不是失败**（不改状态：续跑开跑时快照已落
        RUNNING，之后由陈旧收尾收成 FAILED；不加 error 前缀），且**不碰** ``resumed_from_iteration``（对事后人工
        ``resume()`` 仍是有效线索）。

        调用方**必须**用 ``asyncio.shield`` 包住本协程：取消中的任务直接 ``await`` 会被立刻二次
        取消，清理跑不完 ⇒ 盘上留 ``auto_resume=True``，事后人工 ``resume()`` 同一 run 会被误标
        ``trigger="auto"`` 并吃 error 前缀。

        返回 ``True`` = 真摘了标记（恰好写盘一次）；``False`` = 快照已消失 / 本就没有标记 /
        摘标记失败。``Exception`` 不外抛（善后失败不该盖住原始 ``CancelledError``）；
        ``CancelledError`` 是 ``BaseException``，仍按取消语义向上传播。
        """
        try:
            snapshot = await self._container.run_store.load(run_id)
            if snapshot is None or not is_auto_resume(snapshot.context):
                return False
            snapshot.context.metadata.pop(AUTO_RESUME_METADATA_KEY, None)
            await self._container.run_store.save(snapshot)
        except Exception as exc:  # 善后写盘失败只记一条，不掩盖原始取消
            _log_run_skip("cleanup_cancelled", run_id, exc)
            return False
        return True

    async def _resume_all(self, candidate_ids: list[str]) -> AutoResumeReport:
        """后台 task 体：逐条 判定 → 占位 → 标记 → ``resume()``；单条失败只记条，不掉整批。

        收尾打**一条**汇总 WARNING（``executed=[<run_id>@<iter>]`` + ``skipped=[<run_id>:<reason>]``）——
        ``resume`` 档的**清单出口**，与 ``report`` 档 ``scan_once`` 那条同形（一条 ``grep`` 读两档）。
        逐 run 日志只记「真进了续跑」的那条，被拒候选全靠这一行留痕，否则事后无法回答
        「这次扫到 4 条、为什么只续了 1 条」。空候选不产日志。

        取消分支另发一条同形汇总行（带 ``cancelled=true``）：``CancelledError`` 直穿会让收尾那条
        永不执行。同时 shield 摘掉已落盘的标记 —— 取消不是失败，不走 ``_record_failed_before_start``。

        **workspace 闸门**：最外层先非阻塞抢 ``workspace_lock_path()`` 那把**整批**锁，抢不到就整批
        落 ``workspace_busy``；拿得到才进 ``_resume_candidates``。嵌套次序固定为 **workspace 锁在外 /
        按 run 的 claim 锁在内** —— 反过来会让一条慢续跑把整批挡在闸门外。
        """
        report = AutoResumeReport(candidate_ids=list(candidate_ids))
        # workspace 闸门：**整批一把**、非阻塞、包在按 run 的 claim 锁**外面**。它只管「同一 workspace
        # 上有前台 run 正在跑吗」；前台侧同样非阻塞、拿不到就照常跑，故这里拿不到只说明有人正在
        # 同一 workspace 上干活，整批让行。用 ``AsyncExitStack`` 而不是 ``async with``：只有**取锁**
        # 失败才落 ``workspace_busy``，临界区里逃出的 OSError 属 per-run 失败面，不能误记成「闸门忙」。
        stack = AsyncExitStack()
        try:
            await stack.enter_async_context(file_lock(workspace_lock_path(self._workspace_root), timeout=0))
        except OSError as exc:
            await stack.aclose()
            return self._record_workspace_busy(report, exc)
        try:
            await self._resume_candidates(report, candidate_ids)
        finally:
            await stack.aclose()
        # 与 ``scan_once`` 同序：先落 ``last_report`` 再记日志，不留「内存里已有报告、日志未打」的窗口。
        self.last_report = report
        if report.candidate_ids:
            self._log_summary(report, "executed", _executed_entries(report))
        return report

    def _record_workspace_busy(self, report: AutoResumeReport, exc: OSError) -> AutoResumeReport:
        """整批被 workspace 闸门挡下：逐条记 ``workspace_busy`` + **一条**与收尾同形的汇总行。

        ``report.skipped`` 是「这批候选最终归属」的唯一表，故逐条记；日志面收敛成一条（闸门忙是
        **整批**的同一个事实）。占位集合与按 run 的 claim 锁**都没碰**：闸门在它们外面，被挡下的一批
        不烧本进程的续跑额度，也不在快照与占位集合上留痕。

        闸门忙**可重试**（前台 run 一结束锁就释放）：整批候选交 ``requeue`` 灌回
        ``loop._pending_auto_resume``，由下一次 run 的终结侧再投；回调缺省时只记 skip。
        """
        logger.debug("run_auto_resume workspace gate busy error=%s", _exc_brief(exc))
        for run_id in report.candidate_ids:
            report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_WORKSPACE_BUSY))
        self.last_report = report
        if report.candidate_ids:
            self._log_summary(report, "executed", [])
        if self._requeue is not None and report.candidate_ids:
            # 整批回灌：占位与标记都没动过 ⇒ 下一次投递会重走「判定 → 占位 → 标记 → resume」全程。
            self._requeue(list(report.candidate_ids))
        return report

    async def _resume_candidates(self, report: AutoResumeReport, candidate_ids: list[str]) -> None:
        """``_resume_all`` 的临界区主体：逐条 判定 → 占位 → 跨进程占位 → 标记 → ``resume()``。

        逐条失败只记进 ``report``、绝不外抛（单条坏档不得让整批掉线）；唯一例外是
        ``CancelledError``（关停 / 用户取消）—— 那条路径补发汇总、摘标记后原样上传。
        """
        for run_id in candidate_ids:
            verdict = await self._judge_into(report, run_id)
            if verdict is None or not verdict.resumable:
                continue
            blocked = self._claim(run_id)
            if blocked is not None:
                report.skipped.append(ResumeCandidate(run_id=run_id, reason=blocked))
                continue
            held = False
            try:
                # 跨进程占位：锁覆盖「二次判定 → 写标记 → ``resume()``」整段，抢不到的一方在
                # ``timeout`` 后落 ``cross_process_claimed`` 并跳过本 run。
                async with file_lock(_claim_lock_path(run_id, self._workspace_root), timeout=AUTO_RESUME_LOCK_TIMEOUT):
                    held = True
                    confirmed = await self._confirm_under_lock(run_id)
                    if confirmed is None or not confirmed.resumable:
                        # 用**锁内**的判定记 skip，不用锁外那份陈旧结论：最常见的是另一进程刚写完标记
                        # （``already_resumed``），也可能是快照被 prune 掉或已被对方续成 RUNNING
                        # （``not_closed``）。刻意**不**把锁外那一条从 ``resumable`` 摘掉：``resumable``
                        # 记「锁外判定认为可续」，``skipped`` 记最终归属，两栏语义不同、并存（既有的
                        # ``already_attempted`` / ``max_per_process`` 被拒路径同样两栏并存）。
                        report.skipped.append(
                            ResumeCandidate(
                                run_id=run_id,
                                reason=confirmed.reason if confirmed is not None else REASON_SNAPSHOT_MISSING,
                            )
                        )
                        continue
                    if not await self._mark_auto_resume(run_id, confirmed):
                        # 执行权被别人持有 ⇒ 标记一个字都没写（见 ``_mark_auto_resume``）；
                        # 与 ``_handle_resume_refusal`` 同一处置：并发现实、不烧额度、不记失败。
                        report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_CROSS_PROCESS_CLAIMED))
                        continue
                    # 一条 WARNING 公告「这个 run 正在被自动续跑」：事后从 logs/ 就能还原，不必翻快照。
                    logger.warning(
                        "run_auto_resume run_id=%s resumed_from_iteration=%d mode=%s",
                        run_id,
                        confirmed.resumed_from_iteration,
                        self.mode,
                    )
                    _RESUMED_RUN_IDS.add(run_id)  # 额度只记**真开跑**（被拒路径不烧，见 ``_RESUMED_RUN_IDS``）
                    await self._loop_factory().resume(run_id)
            except asyncio.CancelledError:
                if not held:
                    # 连锁都没拿到：盘上没有本进程写的标记，无善后可做，不记 ``cancelled_by_shutdown``。
                    raise
                # 进程退出 / 容器关闭：占位保留（不重试）、**不写额外终态**（在途 run 保持开跑时落盘的
                # RUNNING；``mark_terminal`` 不允许二次写）。**标记必须摘**，理由与 shield 约束见
                # ``_clear_auto_resume_mark``。已知边界：``held`` 在进 ``async with`` 时即置真，取消落在
                # ``_confirm_under_lock`` 上也会记一次 ``cancelled_by_shutdown``（那时标记尚未落盘，
                # 多记一次「被打断」+ 一次空摘；语义仍正确：这条 run 本进程不再尝试）。
                report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_CANCELLED_BY_SHUTDOWN))
                # 补发汇总：``CancelledError`` 直穿会让收尾那条汇总行永不执行。同步 logger 不需要
                # shield，放在 shield 之前，二次取消也至少留一行。
                self.last_report = report
                self._log_summary(report, "executed", _executed_entries(report), cancelled=True)
                await asyncio.shield(self._clear_auto_resume_mark(run_id))
                raise
            except OSError as exc:
                if held:
                    # 锁已拿到 ⇒ 这个 OSError 来自标记写盘或 ``resume()`` 自身，走既有失败回落。
                    await self._record_resume_failure(report, run_id, exc)
                    continue
                # 抢锁超时（``file_lock`` 到点抛 ``OSError``）：另一进程正占着这条 run 的续跑。
                _log_run_skip(REASON_CROSS_PROCESS_CLAIMED, run_id, exc)
                report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_CROSS_PROCESS_CLAIMED))
                continue
            except AgentResumeError as exc:
                await self._handle_resume_refusal(report, run_id, exc)
                continue
            except Exception as exc:
                await self._record_resume_failure(report, run_id, exc)
                continue
            report.executed.append(run_id)


def clone_loop_for_resume(loop: AgentLoop) -> AgentLoop:
    """为一次续跑装配一个**独立**的 ``AgentLoop``（复用 provider / 记忆；engine 走浅投影）。

    模板 loop 可能正跑着前台 run —— 在同一个 loop 上再 ``resume()`` 会让 messages / active_tool /
    暂停态互相踩，故必须新建。延迟导入 ``AgentLoop`` 是为避免运行期成环（``loop.py`` 运行期导入
    ``run_lifecycle``、后者运行期导入本模块）。

    上下文管理策略（``compressor`` / ``window_reset``）随迁：续跑跑得比主 run 更久时同样需要
    压缩/清窗，丢了会让长 run 在续跑段爆上下文。

    **刻意不随迁**的三项：``session`` 与 ``engine.approval_handler`` 见下；
    ``steering_callback`` / ``follow_up_callback`` —— 后台续跑取不到用户输入，搬过来只会抢前台
    run 的排队消息。
    """
    from heagent.agent.loop import AgentLoop as _AgentLoop  # 见 docstring：避免运行期成环

    # 审批面**不**随迁：``engine`` 是共享可变对象，CLI 装配期会往里塞 ``ConsoleApprovalHandler``；
    # 照搬会让后台续跑在用户正交互的终端上抢 stdin，而提示里没有 run 标识 ⇒ 用户可能替一条已
    # 崩溃的 run 授权高危工具。浅拷贝一份并把 handler 置 ``None`` ⇒ ``APPROVAL_REQUIRED`` 走
    # executor 既有的「未注入 handler = 等同阻断」路径（见 ``engine/approval.py``）。
    # ``copy.copy`` 不过 ``__post_init__``（不重跑 runner 装配判定），且浅拷贝共享 ``_PruneGate`` /
    # ``_runs_stale_closed`` 等进程内单闸 ⇒ 不会因多一份容器而二次清理/二次 sweep。
    engine = copy.copy(loop.engine)
    engine.approval_handler = None

    return _AgentLoop(
        loop.provider,
        registry=loop.registry,
        guard=loop.guard,
        middlewares=list(loop.middlewares),
        max_iterations=loop.max_iterations,
        skills=loop.skills,
        facts=loop.facts,
        profile=loop.profile,
        soul=loop.soul,
        # 会话**不**随迁：续跑**不拥有**会话文件。入口屏蔽（``run_lifecycle.mask_session_id_on_resume``）
        # 挡住 ``save(base=None)`` 整份覆盖，克隆不共享 ``session`` 是第二道，挡住「后台写掉前台
        # 正在进行的会话」。续跑内容的落点 = run 快照（``/api/runs/<id>``）+ 事件流。
        session=None,
        compressor=loop.compressor,
        window_reset=loop.window_reset.config if loop.window_reset is not None else None,
        cron_store=loop.cron_store,
        engine=engine,
        context_dir=loop.context_dir,
        runtime_config=loop._runtime,
        # 委派面随迁：续跑段若再委派子 Agent，深度闸门与进度横幅应与模板 loop 同口径，
        # 否则「续跑里的委派」会以 depth=0 绕过递归上限、且横幅不出现在任何父级。
        delegation_depth=loop.delegation_depth,
        subagent_announcer=loop.subagent_announcer,
    )


__all__ = [
    "AUTO_RESUME_LOCK_TIMEOUT",
    "AUTO_RESUME_MAX_PER_PROCESS",
    "AUTO_RESUME_MODES",
    "AutoResumeScanner",
    "REASON_ALREADY_RESUMED",
    "REASON_CANCELLED_BY_SHUTDOWN",
    "REASON_CROSS_PROCESS_CLAIMED",
    "REASON_NOT_CLOSED",
    "REASON_WORKSPACE_BUSY",
    "attempted_run_ids",
    "clone_loop_for_resume",
    "effective_mode",
    "judge_auto_resume",
    "judge_closed_auto_resume",
    "reset_auto_resume_state",
    "resumed_run_ids",
    "workspace_lock_path",
]
