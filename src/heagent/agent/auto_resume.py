"""主循环崩溃后的自动续跑：判定器 + 扫描器（E80；判定/扫描刻意住 agent 层）。

分层口径（来源：``docs/Goal-5/architecture-crash-auto-resume/``）：

- **续跑资格只认 engine 的 sweep 产出**（AD-80-1）：``EngineContainer.close_stale_runs_once()``
  返回的 ``run_id`` 清单是唯一来源。收尾当场已写 FAILED 并删心跳，事后重判「status==RUNNING /
  闲置超阈 / 心跳不新鲜」必假 —— 故本模块**不**二次扫盘、**不**重新发现 RUNNING。
- 本模块只补 sweep 拿不到的三类否决：``metadata["cancelled"]`` 旁路标记、被新 run 取代、
  **在途工具证据**（AD-80-4 fail-closed：宁可漏报，也不静默重放不可逆副作用）。
- 单一执行者只用进程内状态（AD-80-6）：模块级「本进程已续集合」+ 投递前二次 ``load`` 复核；
  不做跨进程 claim、不新增文件类型、不碰 ``prune``。
- 可见性只走既有通道（AD-80-7）：本模块不新增 ``RunEventKind``、不改 ``RunStatus``、
  不复用 ``run_resumed``；``trigger="auto"`` / ``resumed_from_iteration`` / WARNING 属 80.4。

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
from heagent.pub.persist import file_lock
from heagent.pub.types import AutoResumeReport, AutoResumeVerdict, Message, ResumeCandidate, Role

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from heagent.agent.loop import AgentLoop
    from heagent.config import Settings
    from heagent.engine import RunContext
    from heagent.engine.container import EngineContainer
    from heagent.engine.store import RunSnapshot

logger = logging.getLogger(__name__)

# ── 常数与档位 ──

#: 本进程启动最多续跑几次。**安全护栏，刻意不设配置键**（``docs/frame/config.md`` 与
#: ``config/__init__.py`` 均前向引用本名）：崩溃 run 的手工重放不该被无意放大成循环。
AUTO_RESUME_MAX_PER_PROCESS = 1

#: 三档的合法取值，与 ``Settings.run_auto_resume_mode`` 的 ``Literal`` 同域。
AUTO_RESUME_MODES: tuple[str, ...] = ("off", "report", "resume")

#: 跨进程占位的锁根。**cwd 锚定**（与 ``goal/mutex.py`` 的 ``.heagent/goal.lock`` 同口径）：
#: 同一 workspace 里的 CLI 与 GUI/daemon 从同一个 cwd 启动 ⇒ 算到同一个目录、互相看得见。
#: 两个 cwd 不同但共享同一 runs 目录的进程**不共享**这把锁 —— 该边界由「一个 workspace 一个
#: 运行时状态区」这条既有约定兜底，不在本模块猜 runs 目录（``RunStore`` 没有公开的路径访问器）。
AUTO_RESUME_LOCK_DIR = Path(".heagent")
#: 抢锁超时（秒）。被挡下的一方快速失败并落 ``cross_process_claimed``：续跑是后台动作，让第二个
#: 进程等一次完整 ``resume()``（可能是分钟级）没有收益，下一批 sweep 自然会再扫到同一条。
AUTO_RESUME_LOCK_TIMEOUT = 5.0

# ── 判定理由（``reason`` 的取值；带冒号的是「原因:主体」，主体供人工定位） ──

REASON_OK = "ok"  # 三信号干净且无在途证据 ⇒ 进入续跑路径
REASON_IN_FLIGHT_TOOL = "in_flight_tool"  # 在途工具证据（AD-80-4，默认拒）
REASON_CANCELLED = "cancelled"  # metadata["cancelled"] 为真（用户已取消）
REASON_SUPERSEDED = "superseded_by"  # 已被更新的 run 取代（带取代者 run_id）
REASON_COMPLETED = "already_completed"  # 快照已 COMPLETED，续跑只会拿到缓存答案
# 以下两条只由「已收尾快照重算」判据（``judge_closed_auto_resume``）产出：
REASON_NOT_CLOSED = "not_closed"  # 快照仍是 RUNNING：sweep 还没收尾，重算不当它可续
REASON_ALREADY_RESUMED = "already_resumed"  # 盘上留着自动续跑痕迹（标记或重放起点），不再续
# 以下只在扫描/投递层出现（判定器不产出）：
REASON_ALREADY_ATTEMPTED = "already_attempted"  # 本进程已占位（R7 单一执行者）
REASON_MAX_PER_PROCESS = "max_per_process"  # 触到 AUTO_RESUME_MAX_PER_PROCESS
REASON_SNAPSHOT_MISSING = "snapshot_missing"  # 二次 load 找不到快照
REASON_JUDGE_ERROR = "judge_error"  # 判定器抛错（单 run 级降级，不外抛）
REASON_RESUME_FAILED = "resume_failed"  # resume() 自身抛错（占位保留、不重试）
#: 批次被取消 / 关停打断时，**当前那一条**的 skip 原因（E81-S03）。它只出现在 ``_resume_all``
#: 的取消汇总行与 ``report.skipped`` 里（判定器不产出），用来回答「这批扫到 N 条、为什么最后
#: 一条既不在 ``executed`` 也不在既有 skip 原因里」。
#:
#: 为什么也叫 ``REASON_*``：拒绝面枚举有跨产物判据（``test_documented_reject_reasons_match_the_code``
#: 要求 ``REASON_*`` 常量与 ``docs/frame/agent.md`` 的枚举**逐项相等**）——用别的前缀躲开守卫，
#: 等于给「所有 reason 取值都必须进文档」这条判据开一个口子。故本常量与 ``docs/frame/agent.md``
#: 的枚举**同批**落地（宿主裁定 2026-11-29：S03 越写该文件的一行枚举，S09 再做完整文档同步）。
REASON_CANCELLED_BY_SHUTDOWN = "cancelled_by_shutdown"
#: 另一**进程**已占住这条 run 的续跑（E81-S06 / A79 上半）。与 ``already_attempted``（本进程已
#: 占位，R7）刻意分开：前者是跨进程文件锁抢不到，后者是进程内集合命中，两者的处置与排查方向
#: 不同（前者要问「另一个进程是谁」，后者只关乎本进程的 ``AUTO_RESUME_MAX_PER_PROCESS``）。
REASON_CROSS_PROCESS_CLAIMED = "cross_process_claimed"
#: 整批被 **workspace 闸门**挡下（E81-S07 / A79 下半，形态 B）：同一 workspace 上已有前台 run
#: 在跑，续跑批次拿不到 ``.heagent/workspace-<hash>.lock`` ⇒ 整批跳过、一条都不执行。与两个
#: 同族值刻意分开，三者排查方向不同：``cross_process_claimed`` 是**按 run** 的跨进程占位、
#: ``already_attempted`` 是**本进程**已占位，而本值是**整批**级的前台/后台互斥（前台 run 一结束，
#: 下一批投递就能拿到锁，故它是异常路径而非常态）。
REASON_WORKSPACE_BUSY = "workspace_busy"

# ── 可见性标记（AD-80-7：只走 details / metadata / 日志三条**既有**通道） ──
#
# 不新增 ``RunEventKind``、不给 ``RunStatus`` 加值、不改 ``SCHEMA_VERSION``、不复用
# ``run_resumed``（那是暂停/恢复，语义不同）。三处落点各有唯一实现：
# 写入侧 = 本模块 ``_mark_auto_resume``（落盘后 resume，metadata 随 ``_ResumeState`` 进入续跑）；
# 读侧 = ``run_lifecycle.init_or_resume``（details）与 ``on_run_failed``（error 前缀）。

#: 快照 ``metadata`` 上的「本次是一次**自动**续跑」标记键（读侧真值口径）。
AUTO_RESUME_METADATA_KEY = "auto_resume"
#: 重放起点所在的 ``metadata`` 键：最近轮边界（``AutoResumeVerdict.resumed_from_iteration``）。
RESUMED_FROM_ITERATION_KEY = "resumed_from_iteration"
#: ``run_started.details["trigger"]`` 的取值；手工 ``resume()`` 不带该键。
AUTO_RESUME_TRIGGER = "auto"
#: 自动续跑自身失败时 ``error`` 的前缀（唯一落点：``run_lifecycle.on_run_failed``）。
AUTO_RESUME_ERROR_PREFIX = "auto-resume attempted:"


def _exc_brief(exc: BaseException, *, limit: int = 200) -> str:
    """把异常压成**有界**的一行（``类型: 截断后的消息``），只用于日志。

    为什么截断：``AgentResumeError`` / provider 侧异常的消息里可能带快照字段或模型输出片段，
    而 ``run_auto_resume`` 这两条逐 run 行的定位只需要「哪类错、大意在说什么」——异常原文整段
    落盘既换不来可检索性，又把这批日志变成内容泄漏面（E80 三审镜头二 F2）。
    """
    text = str(exc)
    if len(text) > limit:
        text = f"{text[:limit]}…(truncated {len(text)} chars)"
    return f"{type(exc).__name__}: {text}"


def is_auto_resume(run_context: RunContext | None) -> bool:
    """该 run 上下文是否带「本次是自动续跑」标记。

    真值口径与 ``judge_auto_resume`` 的 ``cancelled`` 一致：键缺失 / 假值 = 手工路径
    （默认关档下逐字不变，守 INV-1）。读侧只有本函数一处，避免三处可见性各写一遍判定。
    """
    if run_context is None:
        return False
    metadata = run_context.metadata or {}
    return bool(metadata.get(AUTO_RESUME_METADATA_KEY))


# ── 进程内「本进程已续集合」（AD-80-6：唯一执行者只用内存状态） ──
#
# 模块级而非容器级：两个扫描器实例可能由不同容器/不同入口装配（CLI 主引擎与内嵌网页
# handler 就是刻意隔离的两套），而「同一 run 在本进程最多一个执行者」是**进程**级承诺。
_ATTEMPTED_RUN_IDS: set[str] = set()

#: 本进程**真正开跑**过的续跑集合 —— ``AUTO_RESUME_MAX_PER_PROCESS`` 只按它计数。
#:
#: 为什么必须与 ``_ATTEMPTED_RUN_IDS`` 分开（E81 三审 F1）：占位的语义是「这条 run 本进程不再
#: 尝试」（INV-7 不重试），它发生在抢跨进程锁**之前**；而额度语义是「本进程最多续跑几次」。把两者
#: 合成一个集合，会让「抢锁失败（``cross_process_claimed``）/ 锁内被判 ``already_resumed`` /
#: ``not_closed``」这些**一次都没真续跑**的路径白烧掉唯一额度 ⇒ 同一进程里后续所有候选一律
#: ``max_per_process``，且它们不回灌（回灌只挂在 ``workspace_busy``）⇒ 这批候选永久丢失。
#: 额度只在 ``resume()`` 真正被调用的那一刻记 —— 失败的 ``resume()`` 仍计（INV-7：不重试）。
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

    口径（AD-80-4）：assistant 消息 ``tool_calls`` 里的每个 ``call.id`` 都要求**其后**存在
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


def judge_auto_resume(
    snapshot: RunSnapshot,
    messages: Sequence[Message],
    *,
    superseded_by: str | None,
) -> AutoResumeVerdict:
    """判定一个**已收尾**快照能否自动续跑；纯函数，无 I/O、不读时钟。

    刻意**不**检查 ``status == RUNNING`` / 闲置时长 / 心跳（AD-80-1）：sweep 收尾当场已写
    FAILED 并删心跳，这些信号事后必假。唯一读取的状态是 ``COMPLETED`` —— 它表达「这 run 已经
    跑完了」，续跑只会拿到缓存答案，重判必须仍然拒（``scan_once`` 幂等的另一半）。

    否决顺序（多信号同时命中时 ``reason`` 取第一个，**风险最高的排最前**）：
    ``in_flight_tool`` → ``cancelled`` → ``superseded_by`` → ``already_completed``。

    ``cancelled`` 走**真值口径**而非 ``is True``：``metadata["cancelled"]`` 的写入侧本 goal 不
    实现（Decision 2026-11-29「只读不写」），故键缺失或为假值 = 无取消标记 ⇒ 放行；一旦有真值
    （含无法解释的怪值）就按「判到取消」拒续 —— fail-closed 侧永不误放。

    ``messages`` 由调用方给（扫描器传 ``snapshot.messages``）：判定器的可测性不依赖 store。
    """
    iteration = snapshot.context.iteration
    in_flight = _in_flight_tool_id(messages)
    if in_flight is not None:
        return AutoResumeVerdict(
            resumable=False,
            reason=f"{REASON_IN_FLIGHT_TOOL}:{in_flight}",
            resumed_from_iteration=iteration,
            in_flight_tool=True,
        )
    if bool(snapshot.context.metadata.get("cancelled")):
        return AutoResumeVerdict(resumable=False, reason=REASON_CANCELLED, resumed_from_iteration=iteration)
    if superseded_by:
        return AutoResumeVerdict(
            resumable=False,
            reason=f"{REASON_SUPERSEDED}:{superseded_by}",
            resumed_from_iteration=iteration,
        )
    if snapshot.context.status is RunStatus.COMPLETED:
        return AutoResumeVerdict(resumable=False, reason=REASON_COMPLETED, resumed_from_iteration=iteration)
    return AutoResumeVerdict(resumable=True, reason=REASON_OK, resumed_from_iteration=iteration)


def judge_closed_auto_resume(
    snapshot: RunSnapshot,
    messages: Sequence[Message],
    *,
    resumed_from_iteration_key: str = RESUMED_FROM_ITERATION_KEY,
) -> AutoResumeVerdict:
    """判定一个**已在盘上收尾**的快照能否续跑；纯函数，无 I/O、不读时钟（E81-S04 / A83②）。

    为什么要第二个判据函数（不复用 :func:`judge_auto_resume`）：那个判据的入参是 sweep 当场返回
    的清单，它靠「不在清单里 ⇒ 不可续」承载三信号（AD-80-1）；而本函数的调用方只有盘上快照，
    没有清单——**可续资格必须由快照自己证明**，故这里要求 ``status == FAILED``（已收尾）却**反向**
    要求盘上不留自动续跑痕迹。两者口径互补（一个信清单、一个信盘面），合成一个函数会让
    「清单缺席」被误读成「三信号不满足」，也会让 sweep 路径凭空多出「重算」分支。

    否决顺序（多信号同时命中取第一个，风险最高的排最前，与 ``judge_auto_resume`` 同序）：
    ``in_flight_tool`` → ``cancelled`` → ``superseded_by`` → ``already_completed`` →
    ``not_closed`` → ``already_resumed``。

    另一进程**正在**续跑时会先命中 ``not_closed``（``resume_runtime`` 把快照写回 ``RUNNING`` 后才进 run）——
    此时「谁在跑」由锁层回答，「快照还能不能续」由本函数回答，两者不冲突；收尾后再重算才会读到
    ``already_resumed``。

    ``already_resumed`` 的判据是「盘上有痕迹」而非「这次是本进程续的」：``AUTO_RESUME_METADATA_KEY``
    为真，或 ``resumed_from_iteration`` 键**存在**（用 ``is not None`` 而不是真值——第 0 轮边界是
    合法重放起点，真值判据会把「从第 0 轮重放」漏成可续）。这条同时覆盖 A82 的已知残留（被取消的
    自动续跑 run 盘上留着标记）：痕迹残留只会让重算少报，不会让它重复投递。

    ``cancelled`` 走真值口径、``superseded_by`` 只认非空字符串——与 ``judge_auto_resume`` 逐字同
    口径（fail-closed 侧永不误放）。
    """
    iteration = snapshot.context.iteration
    in_flight = _in_flight_tool_id(messages)
    if in_flight is not None:
        return AutoResumeVerdict(
            resumable=False,
            reason=f"{REASON_IN_FLIGHT_TOOL}:{in_flight}",
            resumed_from_iteration=iteration,
            in_flight_tool=True,
        )
    metadata = snapshot.context.metadata or {}
    if bool(metadata.get("cancelled")):
        return AutoResumeVerdict(resumable=False, reason=REASON_CANCELLED, resumed_from_iteration=iteration)
    superseded_by = _superseded_by(snapshot)
    if superseded_by:
        return AutoResumeVerdict(
            resumable=False,
            reason=f"{REASON_SUPERSEDED}:{superseded_by}",
            resumed_from_iteration=iteration,
        )
    if snapshot.context.status is RunStatus.COMPLETED:
        return AutoResumeVerdict(resumable=False, reason=REASON_COMPLETED, resumed_from_iteration=iteration)
    if snapshot.context.status is not RunStatus.FAILED:
        return AutoResumeVerdict(resumable=False, reason=REASON_NOT_CLOSED, resumed_from_iteration=iteration)
    if is_auto_resume(snapshot.context) or metadata.get(resumed_from_iteration_key) is not None:
        return AutoResumeVerdict(resumable=False, reason=REASON_ALREADY_RESUMED, resumed_from_iteration=iteration)
    return AutoResumeVerdict(resumable=True, reason=REASON_OK, resumed_from_iteration=iteration)


def _downgrade_when_trace_present(snapshot: RunSnapshot, verdict: AutoResumeVerdict) -> AutoResumeVerdict:
    """扫描层补一道**盘面**判据：判可续但盘上留着自动续跑痕迹 ⇒ 改判 ``already_resumed``。

    为什么加在扫描层而不改 :func:`judge_auto_resume`：那个判定器的契约是「只看 sweep 清单 + 快照
    三信号」（AD-80-1，纯函数、不读盘上痕迹），改它会破坏 E80 已定稿的判定口径；而扫描层正是把
    「清单」与「盘面」两份证据合起来的地方。少了这一步，``report`` 档会把一条**已被自动续跑、
    随后被杀、再被 sweep 收尾**的 run 报成 ``resumable``，而 ``resume`` 档在锁内按
    :func:`judge_closed_auto_resume` 判成 ``already_resumed`` 跳过 ⇒ 两档结论相反（E81 三审 F3），
    事后照 ``report`` 行去查「为什么没续」会一无所获。

    痕迹判据与 :func:`judge_closed_auto_resume` 的 ``already_resumed`` 逐字同口径：标记为真，
    或重放起点键**存在**（``is not None``，第 0 轮是合法起点，真值判据会漏报）。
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

    为什么要回查：``executed`` 是 ``list[str]``（只存 run_id），重放起点只在 ``report.resumable``
    的条目上带 —— 两栏拼起来才是「续跑了谁 + 从第几轮重放」，这条汇总行才够同口径 ``grep``。

    为什么回查恒能命中：``executed`` 只在判定可续并占位成功后追加，而可续判定同时把条目写进
    ``resumable``（``executed ⊆ resumable``）。回查落空时退化成裸 ``run_id``：宁可少一个起点，
    也不让整条汇总行因为一个字段丢失而消失。
    """
    boundaries = {c.run_id: c.resumed_from_iteration for c in report.resumable}
    return [f"{run_id}@{boundaries[run_id]}" if run_id in boundaries else run_id for run_id in report.executed]


def _superseded_by(snapshot: RunSnapshot) -> str | None:
    """读取代标记（「同工作区已有更新 run」的 run_id）；写入侧不在本 goal（80.4 接线）。

    ``metadata`` 是旁路标记的唯一落点（Decision 2026-11-29）：只认非空字符串，其余形态一律
    当「无标记」—— 判不出取代就不判，续跑资格仍由 sweep 清单本身承载（AD-80-1）。
    """
    raw = (snapshot.context.metadata or {}).get("superseded_by")
    return raw if isinstance(raw, str) and raw else None


# ── 跨进程占位锁 ──


def _claim_lock_path(run_id: str) -> Path:
    """跨进程占位锁文件：**按 run** 一文件（``.heagent/auto_resume-<run_id>.lock``）。

    粒度为什么按 run 而不是「整批一把锁」：锁覆盖的临界区是「二次判定 → 写标记 → ``resume()``」，
    其中 ``resume()`` 是分钟级的真执行。整批一把锁意味着「A 进程正在续 run-1」会把 B 进程
    **所有** run 的续跑一起挡掉（每次都要白等一个超时），而它们本来互不相干；按 run 分文件后，
    被挡下的只有同一个 run —— 这也正是 A79 描述的症状（同一 run 被执行两次），不多不少。

    ``run_id`` 直接参与文件名：本模块的调用方只有 ``sweep`` 输出的清单，而 ``RunStore.list_runs()`` 取的是
    磁盘文件名的 stem ⇒ 不可能带路径分隔符。**注意真实保证的边界**：``RunContext.run_id`` 本身没有
    ``pattern`` 校验、``RunStore`` 也不校验（``self._base / f"{run_id}.json"``）—— 若将来把本函数接到
    用户可控的 run_id（HTTP 的「按 id 续跑」一类），拼路径即成写越界面，届时要在入口处先做单段校验。
    锁文件**刻意不删**（同 ``file_lock`` / ``goal_mutex`` 的 unlink 竞态论证；advisory 锁随进程退出
    自动释放，crash 不留死锁）。
    """
    return AUTO_RESUME_LOCK_DIR / f"auto_resume-{run_id}.lock"


def workspace_lock_path(workspace_root: str | Path | None = None) -> Path:
    """workspace 闸门锁文件：**唯一推导点** ``.heagent/workspace-<sha256(root)[:16]>.lock``。

    这是 A79 下半（E81-S07，形态 B）的锁键：前台 run（``run_lifecycle._hold_workspace_lock``）与
    续跑批次（``AutoResumeScanner._resume_all``）**必须**算出同一个文件名，否则闸门形同不存在 ——
    故推导只此一处，两边都经本函数取路径，别在调用点各写一份 ``sha256``。摘要而非路径本体进
    文件名：Windows 路径含 ``:`` / 空格、整条路径还会撑爆文件名长度上限。

    边界与 ``_claim_lock_path`` 同口径（**cwd 锚定**，见 ``AUTO_RESUME_LOCK_DIR``）：锁根不看
    runs 目录。``workspace_root`` 缺省 = 当前进程 cwd —— 与「workspace = 进程 cwd」这条既有
    约定一致，也保证 ``context_dir`` 未设的 loop 两侧仍算到同一把锁。

    两条边界，读之前先认：① 同一 workspace 上**跨机器**的两个进程（NFS 等）不共享此锁（advisory 锁靠
    本地文件系统语义），与跨进程 claim 锁同界；② 锁**文件**住 cwd 相对的 `AUTO_RESUME_LOCK_DIR`，
    故**同机不同 cwd** 的两个入口（一个从仓库根起、一个 `cd` 到别处起）虽然键相同却是两把文件 ⇒
    闸门对它们不生效。这条边界来自「workspace = 进程 cwd」的既有约定（`AUTO_RESUME_LOCK_DIR` 与
    `goal/mutex.py` 同口径），改它要连带改锁根策略，不在 E81-S07 内做。
    """
    root = Path(workspace_root).resolve() if workspace_root else Path.cwd().resolve()
    digest = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:16]
    return AUTO_RESUME_LOCK_DIR / f"workspace-{digest}.lock"


# ── 扫描器 ──


class AutoResumeScanner:
    """可续扫描器：``report`` 档只列不跑（``scan_once``）、``resume`` 档投递续跑（``submit``）。

    两个入口都只吃 **sweep 返回的 run_id 清单**（INV-3）；候选集不来自二次扫盘。
    实例状态只有 ``last_report``（给可见性日志与判据读，不重算第二遍），执行者状态住
    模块级 ``_ATTEMPTED_RUN_IDS``（进程级，跨实例共享）。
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
        #: 闸门忙时把候选**回灌**给调用方（生产装配 = ``loop._pending_auto_resume.extend``）。
        #: 这一点是「宁可少续一次」与「永远不续」的分界：形态 B 的清单是纯内存挂起，投递一次失败
        #: 若不回灌，本进程的 sweep 单闸（``_runs_stale_closed``）不会再来一次、快照也已是 FAILED
        #: （下一进程的 sweep 只收 RUNNING）⇒ 候选彻底没有消费者。缺省 ``None`` = 不回灌（单元
        #: 用例与临时构造点用，代价由调用方自担）。
        self._requeue = requeue
        self.mode = effective_mode(config)
        #: 最近一次扫描/投递的产出；未跑过为 ``None``。
        self.last_report: AutoResumeReport | None = None

    # ── report 档唯一入口 ──

    async def scan_once(self, candidate_ids: Sequence[str]) -> AutoResumeReport:
        """只产出可续清单，**零执行**（不调 ``loop_factory``、不调 ``resume``）。

        可重复调用且同一输入结果幂等：判定是纯函数的，读的又是同一份已收尾快照。

        产出后打**一条** WARNING —— 这是 ``report`` 档的**唯一可见性出口**（该档不写事件、
        不跑 ``resume``，故 AD-80-7 的三处通道一处也走不到），也是 E80-S07 真机承兑的判据来源：
        真机 ``logs/`` 里一条行就能读出「可续清单 + 重放起点 + 拒绝原因」，不必翻快照。
        对称地，``resume`` 档的清单出口 = ``_resume_all`` 收尾那条汇总行（字段口径与本行同形，
        只把 ``resumable`` 栏换成 ``executed``）。

        两个刻意留白：**空清单不产日志**（sweep 没东西可续是稳态，打日志只会淹掉真信号；
        ``off`` 档根本不构造扫描器，故本行恒 ``mode=report``）；**在途证据不进 ``resumable`` 栏**
        —— 带在途工具证据的候选按 AD-80-4 fail-closed 判定即拒，其工具 id 随 ``skipped`` 栏的
        ``in_flight_tool:<call_id>`` 一起落盘，一处落点即可反查。
        """
        report = AutoResumeReport(candidate_ids=list(candidate_ids))
        for run_id in candidate_ids:
            await self._judge_into(report, run_id)
        self.last_report = report
        if report.candidate_ids:
            logger.warning(
                "run_auto_resume mode=%s candidates=%d resumable=[%s] skipped=[%s]",
                self.mode,
                len(report.candidate_ids),
                " ".join(f"{c.run_id}@{c.resumed_from_iteration}" for c in report.resumable),
                " ".join(f"{c.run_id}:{c.reason}" for c in report.skipped),
            )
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
            logger.warning(
                "run_auto_resume reason=%s run_id=%s error=%s",
                REASON_JUDGE_ERROR,
                run_id,
                _exc_brief(exc),
            )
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

        两道判据刻意分开：``already_attempted`` 读占位集合（同一条 run 本进程不再尝试），
        ``max_per_process`` 读**已开跑**集合（``_RESUMED_RUN_IDS``）。额度**不**按占位计数 ——
        占位发生在抢锁之前，被 ``cross_process_claimed`` / 锁内 ``already_resumed`` / ``not_closed``
        挡下的候选一次都没真续跑，按占位计额会让「一条被别进程占住的 run」把本进程剩余候选
        全判成 ``max_per_process``（E81 三审 F1）。
        """
        if run_id in _ATTEMPTED_RUN_IDS:
            return REASON_ALREADY_ATTEMPTED
        if len(_RESUMED_RUN_IDS) >= AUTO_RESUME_MAX_PER_PROCESS:
            return REASON_MAX_PER_PROCESS
        _ATTEMPTED_RUN_IDS.add(run_id)
        return None

    async def _confirm_under_lock(self, run_id: str) -> AutoResumeVerdict | None:
        """跨进程锁内的**二次确认**：重新 load + 按「已收尾快照」口径判定，不写 ``report``。

        为什么判定要做两遍：第一次判定发生在抢锁之前（候选清单是 sweep 给的，判定纯函数），
        但两条进程可能在同一窗口各自判出「可续」—— 真正的裁决点在锁**里面**：谁先写下
        ``metadata["auto_resume"]`` 标记，谁就拥有这条 run；后进来的一方在锁内重读盘，看到标记
        即落 ``already_resumed``。这也是 brief R3「续跑前重新载入快照二次确认」的落点。

        为什么用 :func:`judge_closed_auto_resume` 而不是第一次那个判定器：``judge_auto_resume``
        的入参是 sweep 当场返回的清单，它靠「不在清单里」承载「已收尾 / 无在途 / 心跳过期」三个
        信号（AD-80-1）⇒ 它**不读**盘上的续跑痕迹，拿它做二次确认会让「另一进程刚写完标记」漏判
        （实测：判据 2 直接转红，run 被续了两遍）。锁内只有盘面可依，正好是 ``judge_closed_auto_resume``
        的口径（``already_resumed`` / ``not_closed`` / ``in_flight_tool`` 都由快照自己证明）。

        返回 ``None`` 表示这一轮拿不到可用判定（快照消失 / 判定器抛错），由调用方按
        ``snapshot_missing`` 记 —— 与 ``_judge_into`` 的降级口径一致，但不重复往 ``report`` 里写。
        """
        try:
            snapshot = await self._container.run_store.load(run_id)
            if snapshot is None:
                return None
            return judge_closed_auto_resume(snapshot, snapshot.messages)
        except Exception as exc:  # 单 run 级降级：锁内判定同样不外抛
            logger.warning(
                "run_auto_resume reason=%s run_id=%s error=%s",
                REASON_JUDGE_ERROR,
                run_id,
                _exc_brief(exc),
            )
            return None

    async def _mark_auto_resume(self, run_id: str, verdict: AutoResumeVerdict) -> None:
        """把「本次是自动续跑」与重放起点写进快照 ``metadata``，**先落盘再** ``resume()``。

        为什么落在盘上而不是 ``resume_runtime.build_resume_state`` 里：``build_resume_state``
        载入的是**磁盘**快照，其 ``context`` 会被原样当作 ``_ResumeState.run_context`` 交给
        ``init_or_resume`` / ``on_run_failed`` ⇒ metadata 随行即三处可见性自然成立，无须改
        ``resume_runtime``（其它 entry 的写集）。

        写失败由调用方归入 ``resume_failed``（占位保留、不重试，INV-7）；快照在判定后消失
        （并发 ``prune``）时静默跳过标记 —— ``resume()`` 自己会以 ``AgentResumeError`` 显性失败。
        """
        snapshot = await self._container.run_store.load(run_id)
        if snapshot is None:
            return
        snapshot.context.metadata[RESUMED_FROM_ITERATION_KEY] = verdict.resumed_from_iteration
        snapshot.context.metadata[AUTO_RESUME_METADATA_KEY] = True
        await self._container.run_store.save(snapshot)

    async def _record_failed_before_start(self, run_id: str) -> None:
        """``resume()`` 在**进入** ``run()`` 之前就失败时的善后：补 R6 的 error 前缀 + 摘标记。

        为什么需要这一支：``run_lifecycle.on_run_failed`` 只在已经进了 ``run()`` 之后才有机会加前缀；
        ``build_resume_state`` 抛 ``AgentResumeError``（快照被并发 prune / 不可解析）时根本没有 run 生命周期，
        而 ``_mark_auto_resume`` 已经把标记落盘 ⇒ 不补这一手，盘上会留「带自动标记但不带前缀」的形态，
        事后人工 ``resume()`` 同一 run 还会被误标成 ``trigger="auto"``（E80 三审镜头一 F1）。
        """
        try:
            snapshot = await self._container.run_store.load(run_id)
        except Exception as exc:  # 善后读盘失败只记一条，不掩盖原始失败
            logger.warning("run_auto_resume reason=cleanup_failed run_id=%s error=%s", run_id, _exc_brief(exc))
            return
        if snapshot is None or not is_auto_resume(snapshot.context):
            return
        snapshot.context.metadata.pop(AUTO_RESUME_METADATA_KEY, None)
        error = snapshot.error or ""
        if not error.startswith(AUTO_RESUME_ERROR_PREFIX):
            snapshot.error = f"{AUTO_RESUME_ERROR_PREFIX} {error}".strip()
        try:
            await self._container.run_store.save(snapshot)
        except Exception as exc:
            logger.warning("run_auto_resume reason=cleanup_failed run_id=%s error=%s", run_id, _exc_brief(exc))

    async def _record_resume_failure(self, report: AutoResumeReport, run_id: str, exc: BaseException) -> None:
        """``resume()`` / 标记落盘失败的回流：一条逐 run 失败日志 + R6 前缀善后 + 记 skip。

        抽出来的原因：``OSError`` 一族在**抢锁**与**执行**两处都会出现，而处置相反（前者
        ``cross_process_claimed`` 跳过、后者 ``resume_failed`` 善后）。调用方用「锁是否已拿到」
        分流后，两条路径共用这一处善后，免得同一段善后抄两遍、只改了其中一处。
        """
        logger.warning(
            "run_auto_resume reason=%s run_id=%s error=%s",
            REASON_RESUME_FAILED,
            run_id,
            _exc_brief(exc),
        )
        # 进 ``run()`` 就失败的形态（``build_resume_state`` 抛错）：``on_run_failed`` 没机会加前缀 ⇒
        # 这里补前缀 + 摘标记，R6 才在**两条**失败路径上都成立（E80 三审镜头一 F1）。
        await self._record_failed_before_start(run_id)
        report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_RESUME_FAILED))

    async def _clear_auto_resume_mark(self, run_id: str) -> bool:
        """摘掉 ``metadata["auto_resume"]``（取消路径专用：**不加** error 前缀、**不**改状态）。

        与 :meth:`_record_failed_before_start` 的差异只有两处，且两处都是刻意的：**取消不是失败**
        （快照终态仍是 sweep 写下的 FAILED，故不加 ``auto-resume attempted:`` 前缀），**不碰**
        ``resumed_from_iteration``（重放起点对事后人工 ``resume()`` 仍是有效线索）。

        调用方**必须**用 ``asyncio.shield`` 包住本协程：取消中的任务直接 ``await`` 会被立刻二次
        取消，清理跑不完 ⇒ 盘上留 ``auto_resume=True``，事后人工 ``resume()`` 同一 run 会被误标
        ``trigger="auto"`` 并吃 error 前缀（台账 A82①）。

        返回 ``True`` = 真摘了标记（恰好写盘一次）；``False`` = 快照已消失 / 本就没有标记 /
        摘标记失败。**``Exception`` 不外抛**：取消路径上的善后失败不该用第二类异常盖住原始
        ``CancelledError``（E81-S03 判据 4）——但 ``CancelledError`` 本身是 ``BaseException``，
        不在此列，仍按取消语义向上传播。
        """
        try:
            snapshot = await self._container.run_store.load(run_id)
            if snapshot is None or not is_auto_resume(snapshot.context):
                return False
            snapshot.context.metadata.pop(AUTO_RESUME_METADATA_KEY, None)
            await self._container.run_store.save(snapshot)
        except Exception as exc:  # 善后写盘失败只记一条，不掩盖原始取消
            logger.warning("run_auto_resume reason=cleanup_cancelled run_id=%s error=%s", run_id, _exc_brief(exc))
            return False
        return True

    async def _resume_all(self, candidate_ids: list[str]) -> AutoResumeReport:
        """后台 task 体：逐条 判定 → 占位 → 标记 → ``resume()``；单条失败只记条，不掉整批。

        收尾打**一条**汇总 WARNING（``mode=resume`` + ``candidates`` + ``executed=[<run_id>@<iter>]``
        + ``skipped=[<run_id>:<reason>]``）—— 这是 ``resume`` 档的**清单出口**，与 ``report`` 档
        ``scan_once`` 那条清单行同形（同一批字段口径，一条 ``grep`` 就能读两档）。为什么必须在
        收尾补：逐 run 三处日志只记「真进了续跑」的那条，被 ``in_flight_tool`` / ``cancelled`` /
        ``superseded_by`` / ``already_completed`` / ``already_attempted`` / ``max_per_process`` 挡下的
        候选此前一行都不留 ⇒ 事后无法回答「这次扫到 4 条、为什么只续了 1 条」（台账 A83①）。
        空候选不产日志（``submit`` 已在空清单返 ``None``，此处只作保底）。

        **取消分支**（E81-S03）另有一条同形汇总行带 ``cancelled=true``：``CancelledError`` 直穿
        会让收尾那条永不执行 ⇒ 取消时补发，并把当前那条以 ``cancelled_by_shutdown`` 记进
        ``skipped``（它既不在 ``executed``、也没有既有 skip 原因）。同时用 ``asyncio.shield``
        摘掉已落盘的 ``auto_resume`` 标记 —— 取消不是失败，故**不**走
        ``_record_failed_before_start``（不加 error 前缀、不改状态）。

        **workspace 闸门**（E81-S07 / A79 下半，形态 B）：临界区最外层先非阻塞抢
        ``workspace_lock_path()`` 那把**整批**锁，抢不到就整批落 ``workspace_busy`` 并返回
        （``_record_workspace_busy``）；拿得到才进 ``_resume_candidates`` 的按 run 循环。
        嵌套次序固定为 **workspace 锁在外 / 按 run 的 claim 锁在内** —— 反过来会让一条慢续跑
        把整批挡在闸门外，也让「前台 run 在跑」这一件事只能逐 run 重复发现。
        """
        report = AutoResumeReport(candidate_ids=list(candidate_ids))
        # workspace 闸门（形态 B，E81-S07）：**整批一把**、非阻塞、包在按 run 的 claim 锁**外面**。
        # 它只管一件事 —— 「同一 workspace 上有前台 run 正在跑吗」；前台侧
        # （``run_lifecycle._hold_workspace_lock``）同样非阻塞、拿不到就照常跑，故这里拿不到只说明
        # 有人正在同一 workspace 上干活，整批让行即可。刻意用 AsyncExitStack 而不是 ``async with``：
        # 只有**取锁**失败才落 ``workspace_busy``，临界区里万一逃出 OSError 属 per-run 失败面
        # （``_resume_candidates`` 已逐条兜住），不能被误记成「闸门忙」。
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
        # 与 ``scan_once`` 同序：先落 ``last_report`` 再记日志（判据读日志，不读内存；两处顺序一致
        # 才不会有「内存里已有报告、日志却还没打」的窗口）。
        self.last_report = report
        if report.candidate_ids:
            # ``resume`` 档的清单出口：与 ``scan_once`` 那条同形（``executed`` 替代 ``resumable``，
            # 因为该档的可续条目早已被逐条公告过，这里要报的是「最终到底续了哪几条」）。
            # ``self.mode`` 恒为 ``resume``：``submit()`` 是唯一入口（``mode != "resume"`` 早退）。
            logger.warning(
                "run_auto_resume mode=%s candidates=%d executed=[%s] skipped=[%s]",
                self.mode,
                len(report.candidate_ids),
                " ".join(_executed_entries(report)),
                " ".join(f"{c.run_id}:{c.reason}" for c in report.skipped),
            )
        return report

    def _record_workspace_busy(self, report: AutoResumeReport, exc: OSError) -> AutoResumeReport:
        """整批被 workspace 闸门挡下：逐条记 ``workspace_busy`` + **一条**与收尾同形的汇总行。

        为什么逐条记而不是只记一条：``report.skipped`` 是「这批候选最终归属」的唯一表
        （``AutoResumeReport`` 的结构如此），少记会让「扫到 N 条、只报了 1 条」在内存里对不上账；
        日志面则收敛成一条 —— 闸门忙是**整批**的同一个事实，按 run 逐行打只会把 ``logs/`` 淹掉。
        占位（``_ATTEMPTED_RUN_IDS``）与按 run 的 claim 锁**都没碰**：闸门在它们外面，被挡下的一批
        不烧本进程的续跑额度（``AUTO_RESUME_MAX_PROCESS``），也**不在 runs 快照与占位集合上留痕**
        （锁文件本身按 ``file_lock`` 的既有口径刻意保留，不算痕迹）。

        **回灌**（``requeue``）：闸门忙是**可重试**的（前台 run 一结束锁就释放），而形态 B 的挂起清单
        是纯内存的、本进程的 sweep 又有单闸 ⇒ 不回灌就等于「永远不续」。故这里把整批候选交回调灌进
        ``loop._pending_auto_resume``，由下一次 run 的终结侧再投一次；回调缺省（单测构造点）时只记 skip。
        """
        logger.debug("run_auto_resume workspace gate busy error=%s", _exc_brief(exc))
        for run_id in report.candidate_ids:
            report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_WORKSPACE_BUSY))
        self.last_report = report
        if report.candidate_ids:
            logger.warning(
                "run_auto_resume mode=%s candidates=%d executed=[] skipped=[%s]",
                self.mode,
                len(report.candidate_ids),
                " ".join(f"{c.run_id}:{c.reason}" for c in report.skipped),
            )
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
                # 跨进程占位（E81-S06 / A79 上半）：锁覆盖「二次判定 → 写标记 → ``resume()``」整段，
                # 被挡下的一方在 ``timeout`` 后落 ``cross_process_claimed`` 并跳过本 run。
                async with file_lock(_claim_lock_path(run_id), timeout=AUTO_RESUME_LOCK_TIMEOUT):
                    held = True
                    confirmed = await self._confirm_under_lock(run_id)
                    if confirmed is None or not confirmed.resumable:
                        # 锁内重读后不可续：最常见的是另一进程刚写完标记（``already_resumed``），
                        # 也可能是快照被 prune 掉、或已被对方续成 RUNNING（``not_closed``）。用**锁内**
                        # 的判定记 skip，不用锁外那份陈旧结论。
                        #
                        # 刻意**不**把锁外那一条从 ``resumable`` 摘掉：``resumable`` 记的是「锁外判定认为
                        # 可续」这一事实，与 ``skipped``（最终归属）不是同一栏语义 —— 既有的
                        # ``already_attempted`` / ``max_per_process`` 等被拒路径同样两栏并存
                        # （81.2 口径），只在这一条路径上摘会让两处口径分叉。
                        report.skipped.append(
                            ResumeCandidate(
                                run_id=run_id,
                                reason=confirmed.reason if confirmed is not None else REASON_SNAPSHOT_MISSING,
                            )
                        )
                        continue
                    await self._mark_auto_resume(run_id, confirmed)
                    # 可见性第三处（AD-80-7）：一条 WARNING 公告「这个 run 正在被自动续跑」，
                    # 含重放起点与生效档位 —— 事后从 logs/ 就能还原，不必翻快照。
                    logger.warning(
                        "run_auto_resume run_id=%s resumed_from_iteration=%d mode=%s",
                        run_id,
                        confirmed.resumed_from_iteration,
                        self.mode,
                    )
                    _RESUMED_RUN_IDS.add(run_id)  # 额度只记**真开跑**（被拒路径不烧，见 _claim）
                    await self._loop_factory().resume(run_id)
            except asyncio.CancelledError:
                if not held:
                    # 还没进临界区（连锁都没拿到）：盘上没有本进程写的标记，无善后可做 ——
                    # 直接放行取消，不记 ``cancelled_by_shutdown``（那条 reason 的语义是
                    # 「标记已落盘、续跑被打断」，套在这里会误导事后 triage）。
                    raise
                # 进程退出 / 容器关闭：占位保留（INV-7 不重试）、**不写额外终态**（在途 run 保持
                # sweep 写的 FAILED；``mark_terminal`` 不允许二次写）。
                #
                # 但**标记必须摘**：``_mark_auto_resume`` 在取消点之前已落盘，不摘就会让事后人工
                # ``resume()`` 同一 run 被误标 ``trigger="auto"`` 并吃 error 前缀（台账 A82①）。
                # 摘标记必须走 ``asyncio.shield`` —— 取消中的任务直接 await 会立刻被二次取消，
                # 清理跑不完；shield 只包 await 那一层，协程本体仍是本模块的唯一实现。
                report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_CANCELLED_BY_SHUTDOWN))
                # 取消批次补发汇总（epic Notes 的 Decision）：``CancelledError`` 直穿会让收尾那条
                # 汇总行永不执行 ⇒ 事后无法回答「这批扫到几条、取消时停在哪一条」。同步 logger
                # 不需要 shield（日志不 await），故放在 shield 之前，二次取消也至少留一行。
                # **覆盖面限定在「标记已落盘 → ``resume()`` 未返回」这一窗口**：取消落在更早的
                # ``_judge_into`` / ``_claim`` / 抢锁 上都走上面的早退（那类候选尚未落标记，事后按
                # 「没续过」处理即可）；要连那段也留痕得把汇总提到循环外层（形态变更，未做）。
                # 边界说明（E81 三审 F7）：``held`` 在 ``async with`` 进入时就置真，故取消落在
                # ``_confirm_under_lock`` 上也会记 ``cancelled_by_shutdown`` —— 那时标记尚未落盘，
                # 多记一次「被打断」+ 一次空摘标记；语义仍正确（这条 run 本进程不再尝试），只是
                # triage 时别把它读成「盘上已有半截续跑」。
                self.last_report = report
                logger.warning(
                    "run_auto_resume mode=%s candidates=%d executed=[%s] skipped=[%s] cancelled=true",
                    self.mode,
                    len(report.candidate_ids),
                    " ".join(_executed_entries(report)),
                    " ".join(f"{c.run_id}:{c.reason}" for c in report.skipped),
                )
                await asyncio.shield(self._clear_auto_resume_mark(run_id))
                raise
            except OSError as exc:
                if held:
                    # 锁已拿到 ⇒ 这个 OSError 来自标记写盘或 ``resume()`` 自身，走既有失败回落。
                    await self._record_resume_failure(report, run_id, exc)
                    continue
                # 抢锁超时（``file_lock`` 到点抛 ``OSError``）：另一进程正占着这条 run 的续跑。
                logger.warning(
                    "run_auto_resume reason=%s run_id=%s error=%s",
                    REASON_CROSS_PROCESS_CLAIMED,
                    run_id,
                    _exc_brief(exc),
                )
                report.skipped.append(ResumeCandidate(run_id=run_id, reason=REASON_CROSS_PROCESS_CLAIMED))
                continue
            except Exception as exc:
                await self._record_resume_failure(report, run_id, exc)
                continue
            report.executed.append(run_id)


def clone_loop_for_resume(loop: AgentLoop) -> AgentLoop:
    """为一次续跑装配一个**独立**的 ``AgentLoop``（复用 provider / 记忆；engine 走浅投影）。

    为什么必须新建：续跑要在一个**已被本次 sweep 触发**的进程里执行，而模板 loop 可能正跑着前台
    run —— 在同一个 loop 上再 ``resume()`` 会让 messages / active_tool / 暂停态互相踩。投递点
    本身在 run 终结侧（E81-S07 形态 B：``_deliver_pending_auto_resume``），所以「模板 loop 空闲」
    不是前提，独立实例仍必须。为什么延迟导入：
    ``loop.py`` 运行期导入 ``run_lifecycle``、后者运行期导入本模块，模块级反向导入即成环。

    上下文管理策略（``compressor`` / ``window_reset`` 二选一）随迁：续跑跑得比主 run 更久时
    同样需要压缩/清窗，丢了两者会让长 run 在续跑段爆上下文。

    **刻意不随迁**的三项，各有理由（对称破缺要说清，否则像漏搬）：``session`` 见下（整份覆写
    会写掉前台会话）、``engine.approval_handler`` 见下（不得抢终端 stdin）、
    ``steering_callback`` / ``follow_up_callback`` **不搬**是有意的——后台续跑取不到用户输入，
    搬过来只会让它去抢前台 run 的排队消息。
    """
    from heagent.agent.loop import AgentLoop as _AgentLoop  # 见 docstring：避免运行期成环

    # 审批面**不**随迁（E80 三审镜头三 #1.1）：``engine`` 是共享可变对象，CLI 装配期会往里塞
    # ``ConsoleApprovalHandler``；照搬会让后台续跑在用户正交互的终端上抢 stdin，而提示里没有
    # run 标识 ⇒ 用户可能替一条已崩溃的 run 授权高危工具。浅拷贝一份并把 handler 置 ``None``：
    # ``APPROVAL_REQUIRED`` 于是走 executor 既有的「未注入 handler = 等同阻断」路径（fail-closed，
    # 见 ``engine/approval.py`` 模块 docstring 的默认语义）；模板 loop 的 engine 逐字段不变。
    # ``copy.copy`` 不过 ``__post_init__``（不会重跑 runner 装配判定），且浅拷贝共享 ``_PruneGate``
    # 与 ``_runs_stale_closed`` 等进程内单闸 ⇒ 不会因多一份容器而二次清理/二次 sweep。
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
        # 会话**不**随迁（E80 三审镜头三 #1.2，E81-S08 复核后订正理由）：续跑**不拥有**会话文件——
        # 裁定落点是入口屏蔽（``run_lifecycle.mask_session_id_on_resume``：续跑 + ``session_id``
        # 并存时屏蔽后者），本克隆再不共享 ``session`` 是第二道（两层各自独立：入口屏蔽挡住
        # ``save(base=None)`` 整份覆盖，克隆不共享挡住「后台写掉前台正在进行的会话」）。
        # 续跑内容的落点 = run 快照（``/api/runs/<id>``）+ 事件流。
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
