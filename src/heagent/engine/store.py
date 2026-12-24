"""单次 loop run 的持久化快照（store）。

本模块属于 ``engine/`` 运行时治理层。``RunStore`` 把一次 run
的完整可恢复状态写到 ``<root>/.heagent/runs/<run_id>.json``：context / prompt / system /
messages / results / final_answer / error，以及 run 事实三字段 commits / dirty_files / base_head
（E85 R1，全带默认值 ⇒ 旧快照缺键仍可读；采集逻辑不在此处，见 ``engine/vcs_state.py``）。AgentLoop 在 ``run()`` 中经 ``start()`` 起始、
迭代中经 ``checkpoint()`` 持续落盘，使崩溃 / resume 成为可能。

另提供 :class:`RunNode` + :meth:`RunStore.build_run_tree`，按 ``parent_run_id`` 把多次 run
（含子 Agent run）聚合成**树 / 森林**，供 task_status 等工具查询委派层级（P5-4；确定性输出：
按 sorted id 访问，子节点亦排序）。

另提供 :meth:`RunStore.prune`：按保留期清理过期快照，并**随记录一并回收配套 ``.lock``**
（``<run_id>.json.lock`` 是单次写的短临界区锁，``persist.py`` 不主动删它——本方法是 runs 侧
唯一的合法清理时机）以及该 run 的产物目录（``<run_id>/``，如 rollout）。清理由
``EngineContainer.prune_runs_once`` 在全新 run 启动时触发一次（与 ledger 同构）。

**执行权锁** ``<run_id>.run.lock``（:meth:`RunStore.execution_lock_path`，标记「谁正在执行这条
run」）同样随记录回收，但**必须持锁回收**：:func:`heagent.pub.persist.retire_lock` 先非阻塞拿锁，
拿到（= 此刻确实没有执行者）才允许 unlink 记录 / 产物目录 / 锁本体；拿不到就整条留下，等下一轮。
不持锁就 unlink 会让「持有者仍锁着旧 inode」与「下一个执行者 open 出同路径新文件」同时成立 ⇒ 互斥
失效，而失效恰好发生在「这条 run 还有人在跑」的时刻。记录已消失、只剩一把过期执行权锁（崩溃残留 /
:meth:`RunStore.delete` 之后的遗留）由 ``prune`` 的**无主执行权锁**那一遍按同一把锁回收。

另提供 :meth:`RunStore.heartbeat`：工具在途期间刷新 ``<run_id>.alive`` 心跳文件。快照的
``updated_at`` 只在轮边界 ``checkpoint()`` 刷新，一次工具 / provider 调用跑过
``RUN_STALE_IDLE_HOURS`` 时快照就是陈旧的——心跳是「该 run 所属进程还活着」的唯一磁盘信号，
:meth:`RunStore.close_stale_running` 据此不误收在跑的 run。

> 注意：与 ``context/session.py``（``<data_root>/sessions/``，跨轮**对话历史**）用途不同——
> RunStore 是**单次 run 的可恢复快照**（见 docs/architecture/context.md 4.5 / docs/architecture/engine.md 4.12）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from contextlib import AsyncExitStack
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

# noqa: TC001 — RunContext/Message/ToolResult 是 Pydantic 模型字段类型，
# 需运行期导入以构建 schema（ruff TC001 为误报）。
from heagent.engine.context import RUN_ID_PATTERN, RunContext, RunStatus  # noqa: TC001
from heagent.pub.persist import (
    DirEntry,
    atomic_write_text,
    delete_entries,
    file_lock,
    is_link_or_junction,
    load_json_model,
    prune_stamp_path,
    retire_lock,
    scan_dir,
    stamp_is_recent,
    touch_prune_stamp,
)
from heagent.pub.types import Message, ToolResult  # noqa: TC001
from heagent.pub.workspace import WorkspacePaths

logger = logging.getLogger(__name__)

# prune 进度日志间隔（每处理 N 个条目打一次 info，避免万级文件时静默过久）。
_PRUNE_PROGRESS_INTERVAL = 500
# 锁文件后缀（与 persist.py 的 ``path.name + ".lock"`` 约定一致）。
_LOCK_SUFFIX = ".lock"
# 心跳文件后缀：在途工具期间由 ``heartbeat()`` 刷新 mtime（见模块 docstring）。
_HEARTBEAT_SUFFIX = ".alive"
# 执行权锁后缀：谁在执行这条 run 谁持有它（见 ``execution_lock_path``）。刻意**不同于**
# ``_LOCK_SUFFIX``（``<run_id>.json.lock`` 是单次写入的短临界区），两者语义与持有期都不同。
_EXEC_LOCK_SUFFIX = ".run.lock"


def _always_retire() -> bool:
    """``persist.retire_lock`` 的判定回调：恒批准。

    调用前已把「该不该删」筛完（记录不存在 / 已过期），这里只需要 ``retire_lock`` 额外给的
    那一条证明——**此刻没有持有者**。判定与 unlink 因此落在同一临界区里。
    """
    return True


#: ``run_id`` 的合法形状（与 ``engine/context.py::RUN_ID_PATTERN`` 同源）：产物目录回收时用它挡住
#: 「将来往 ``runs/`` 放的非 run 子目录」——目录名不是 run_id 就不归本模块管。
_RUN_ID_RE = re.compile(RUN_ID_PATTERN)


def _remove_tree(path: Path) -> bool:
    """``persist.retire_lock`` 的判定回调：删掉一棵**无主**产物目录，返回「是否删干净」。

    ``False``（权限 / 共享冲突 / 半棵树被占）⇒ ``retire_lock`` 不退役这把锁，目录原样留着——
    下一轮 ``prune`` 按「记录已不在 + 目录自身过期」再次命中，这就是 L6a 要的第二条回收通道
    （记录驱动的第一条线在记录删掉之后就再也看不到它了）。
    """
    _, removed = delete_entries([], [path])
    return removed == 1


class RunSnapshot(BaseModel):
    """一次 run 的持久化快照（完整可恢复状态）。"""

    # 该 run 的上下文（含 run_id / parent_run_id / status / iteration / metadata）。
    context: RunContext
    # 用户原始提示词。
    prompt: str
    # 生效的系统提示词（拼接 skill / memory / role 等之后）。
    system: str | None = None
    # 对话消息历史（含 assistant / tool 消息）。
    messages: list[Message] = Field(default_factory=list)
    # 本 run 产出的工具结果。
    results: list[ToolResult] = Field(default_factory=list)
    # 最终答案（run 正常完成时）。
    final_answer: str | None = None
    # 错误信息（run 失败时）。
    error: str | None = None
    # run 事实（E85 R1）：本次 run 内新增提交的 ``"<sha>\t<subject>"`` 行（按时间序）。默认空列表 ⇒
    # 旧七字段快照缺该键时取默认，原样可读（向后兼容；采集逻辑在 engine/vcs_state.py，不在本模块）。
    commits: list[str] = Field(default_factory=list)
    # run 事实（E85 R1）：收尾时工作树未提交改动的文件数（``git status --porcelain`` 行数）；
    # ``None`` = 未采集（旧快照缺键 / 非 git / 采集失败），与「真的是 0 个改动文件」区分开。
    dirty_files: int | None = None
    # run 事实（E85 R1）：采集基线 = run 开始时的 HEAD（commit sha）；``None`` = 未采集。
    # 三字段都带默认值 ⇒ 旧七字段 JSON 缺键仍能 ``model_validate``。
    base_head: str | None = None
    # 输出契约（E86 R2）：``output_tag`` 非空时模型自报的结构（``{"tag": …, "payload": …}``）；
    # ``None`` = 未启用 / 校验耗尽。默认 ``None`` ⇒ 旧快照与关闭档都原样可读。
    structured_output: dict[str, Any] | None = None


class RunNode(BaseModel):
    """run 层级树中的一个节点，经 ``parent_run_id`` 链接。"""

    run_id: str
    # 父 run 的 run_id；顶层 run 为 None。
    parent_run_id: str | None = None
    # 该 run 的结束状态（从快照 context 读出）。
    status: RunStatus | None = None
    # 子 run 节点（按 sorted id 顺序填充，见 build_run_tree）。
    children: list[RunNode] = Field(default_factory=list)


# RunNode.children 自引用（list[RunNode]），需 rebuild 以正确构建 Pydantic schema。
RunNode.model_rebuild()


class RunStore:
    """JSON 文件后端的 run 快照存储。"""

    def __init__(self, base_dir: str | None = None) -> None:
        # 快照根目录；缺省 = 当前项目声明区下的 runs/（``WorkspacePaths.runs``），按需在 save() 时创建。
        self._base = Path(base_dir) if base_dir is not None else WorkspacePaths.from_root(Path.cwd()).runs
        # 跨进程文件锁开关（经 EngineContainer.enable_file_locks 注入）。
        self._enable_locks: bool = False

    async def start(self, context: RunContext, *, prompt: str, system: str | None = None) -> str:
        """创建或覆盖一个 run 的初始快照，返回写入路径。"""
        snapshot = RunSnapshot(context=context.model_copy(deep=True), prompt=prompt, system=system)
        return await self.save(snapshot)

    async def checkpoint(
        self,
        context: RunContext,
        *,
        prompt: str,
        system: str | None,
        messages: list[Message],
        results: list[ToolResult],
        final_answer: str | None = None,
        error: str | None = None,
    ) -> str:
        """持久化 run 的最新状态（A29① 写只读：直接落盘给定状态，不再 load-merge）。

        每轮工具往返若都做「读 + parse + 校验 + 深拷贝」的 load-merge，长历史下每 run 呈 O(N²)
        （2 MB 历史、30 轮 ≈ 60 MB 白读）——故本方法**写只读**：直接落盘给定状态，前提由调用方
        承担：生产包装
        （``run_persist.checkpoint``）恒传全量 messages/results/system；
        ``final_answer``/``error`` 仅终局 checkpoint（finish_run / on_run_failed）
        写入；resume 场景中途 checkpoint 会以给定 None 覆盖上次尝试的陈值
        （error 字段无生产读者，差异仅为数据卫生——判据见
        ``test_coverage_store.py::TestCheckpointWriteOnly``）。

        ``system`` / ``messages`` / ``results`` 必传：缺省即写 None/空，会静默
        清空盘上历史，故由签名 fail-loud 阻断。深拷贝入参，避免外部对象被
        后续修改污染快照。
        """
        snapshot = RunSnapshot(
            context=context.model_copy(deep=True),
            prompt=prompt,
            system=system,
            messages=[m.model_copy(deep=True) for m in messages],
            results=[r.model_copy(deep=True) for r in results],
            final_answer=final_answer,
            error=error,
        )
        path = await self.save(snapshot)
        if snapshot.context.status is not RunStatus.RUNNING:
            # 终态即收尾：心跳文件没有第二个读者，留着只会在 runs 目录里堆积。
            await self._remove_heartbeat(snapshot.context.run_id)
        return path

    async def save(self, snapshot: RunSnapshot) -> str:
        """把一份快照原子写到磁盘（按 run_id 命名），返回路径字符串。"""
        return await self._write_payload(snapshot.context.run_id, snapshot.model_dump(mode="json"))

    async def _write_payload(self, run_id: str, payload: dict[str, Any]) -> str:
        path = self._path(run_id)
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        try:
            await asyncio.to_thread(atomic_write_text, path, text, lock=self._enable_locks)
        except RuntimeError as exc:
            # 中断时事件循环可能已关闭，to_thread() 会抛 RuntimeError
            if "no running event loop" not in str(exc):
                raise
            # 快照未落盘但不阻断清理流程；必须留 WARNING 痕迹——静默丢存档无法追查。
            logger.warning(
                "Run snapshot for %s not saved (event loop shutting down): %s",
                run_id,
                exc,
            )
        return str(path)

    async def load(self, run_id: str) -> RunSnapshot | None:
        """按 run_id 加载一份快照；不存在或损坏则返回 None。"""
        return await asyncio.to_thread(load_json_model, self._path(run_id), RunSnapshot)

    async def list_runs(self) -> list[str]:
        """列出全部已持久化的 run_id（排序）。"""
        if not await asyncio.to_thread(self._base.exists):
            return []
        paths = await asyncio.to_thread(lambda: list(self._base.glob("*.json")))
        return sorted(path.stem for path in paths)

    async def build_run_tree(self, root_id: str | None = None) -> list[RunNode]:
        """按 ``parent_run_id`` 把全部 run 聚合成树 / 森林。

        不传 ``root_id``：返回所有「根 run」——即 ``parent_run_id`` 为 None、或指向**不在
        store 中**的 run（断链视为根）；每个根携带其完整子树。传 ``root_id``：返回以该 run
        为根的子树（单元素列表；未知 run 返回空列表）。输出确定：按 sorted id 访问，故同一
        父下的子节点亦按 id 排序。

        .. note::

           损坏或解析失败的 run 快照记录在跳过时记 ``logger.warning``（含 run_id），
           不阻塞其余正常 run 的树构造。这与 :meth:`load` 的单条容错策略一致。
        """
        # 第一趟：为每个 run 建节点（带 parent_run_id / status）。
        # 一次 to_thread 批量读完，且只校验 context（树只要它）——万级快照下逐个 load
        # 整份 RunSnapshot（含 messages）会让 GUI 运行树线性卡顿。
        nodes = await asyncio.to_thread(self._read_tree_nodes)

        # 第二趟：把每个节点挂到父节点的 children；父不在 store 则视为根。
        roots: list[RunNode] = []
        for node in nodes.values():
            parent = node.parent_run_id
            if parent is not None and parent in nodes:
                nodes[parent].children.append(node)
            else:
                roots.append(node)

        if root_id is not None:
            target = nodes.get(root_id)
            return [target] if target is not None else []
        return roots

    async def delete(self, run_id: str) -> bool:
        """删除一份 run 快照；返回「是否真的删掉了」。

        三种情况返回 ``False``，调用方都该按「没删」处理而不是「不存在」：记录不存在、名字是符号链接、
        或**这条 run 正被某个执行者持有**（持锁回收，见 :meth:`_retire_run`）。第三条是刻意的：
        删一条在跑的 run 会让持有者的 checkpoint 写回一份「已删除」的快照，比起一次失败的删除糟得多。

        ``run_id`` 本身先过 ``RUN_ID_PATTERN``：不合形状（``../x``、带分隔符、空串…）即 ``ValueError``，
        盘面不动。删除面一旦接到 HTTP / WS 上，这个参数就是外部输入（A88）。
        """
        return bool(await asyncio.to_thread(self._retire_run, run_id))

    def _retire_run(self, run_id: str, *, cutoff: float | None = None, orphan: bool = False) -> int:
        """持执行权锁回收一条 run 的全部盘上痕迹，返回删除项数（0 = 一件都没动）。

        两种形态，差别只在「拿什么当判据」：

        - 默认（``orphan=False``）：``run_id`` 对应记录还在。``cutoff=None`` 是 :meth:`delete` 的
          显式删除（不看过期时间）；给了 ``cutoff`` 是 ``prune`` 的过期回收 —— 记录在锁外可能刚被
          checkpoint 刷新，所以**在锁内重新 stat 一次**，仍然过期才动手。
        - ``orphan=True``：记录已不存在，只剩一把过期执行权锁（崩溃残留 / :meth:`delete` 后的遗留）。
          判据是「记录确实没了 + 锁自身过期」；锁被持有则什么都不做。

        整套动作在**一把**执行权锁内完成（:func:`heagent.pub.persist.retire_lock`）：
        「记录过期 / 记录已消失」这两个判据只有在「此刻没有执行者」成立时才有意义，所以判定与
        ``unlink`` 必须在同一临界区里，否则中间插进来一个执行者就正好踩在互斥的空档上。

        回滚/竞态一律按「不删」收口：``unlink`` 撞上 ``FileNotFoundError``、锁拿不到、名字是符号链接、
        记录在判定与删除之间被换掉——全部只记 debug 并返回已完成的计数。回收是后台清理，宁可少删一轮。

        ``run_id`` 先过 ``RUN_ID_PATTERN``（2026-12-08 审查 A88）：本方法是 :meth:`delete` 的实现，
        而删除面迟早会接到 HTTP / WS 上——那时 ``run_id`` 是外部输入，:meth:`_path` 的朴素拼接
        （``<base>/<run_id>.json``）会让 ``../x`` 这类值越过数据根去 ``unlink`` 别人的文件。
        名字不合形状一律 ``ValueError``（显式 API 误用要响亮），盘面一个字节都不动；
        后台清理侧的脏文件名由 :meth:`_prune_entries` 自己先筛，不会撞到这里。
        """
        if _RUN_ID_RE.fullmatch(run_id) is None:
            raise ValueError(f"run_id {run_id!r} does not match {RUN_ID_PATTERN}; refusing to touch the disk")
        record = self._path(run_id)
        lock = self.execution_lock_path(run_id)
        deleted = 0

        def remove_record() -> bool:
            """在持锁状态下做的真正判定 + 删除；返回「是否批准了这次回收」。"""
            nonlocal deleted
            if orphan:
                return not record.exists() and cutoff is not None and lock.stat().st_mtime < cutoff
            if cutoff is not None and record.stat().st_mtime >= cutoff:
                return False
            record.unlink()
            deleted = 1
            # 心跳与（prune 时的）配套短锁 + 产物目录：它们只在「记录已经确定要没了」之后才有意义。
            files = [self._heartbeat_path(run_id)]
            dirs = []
            if cutoff is not None:
                files.append(record.with_name(record.name + _LOCK_SUFFIX))
                directory = self._base / run_id
                # run_id 来自目录内文件名：这条断言挡住「名字里带路径分隔符 / 符号链接」导致的越界删除。
                if (
                    run_id not in {"", ".", ".."}
                    and directory.parent == self._base
                    and not is_link_or_junction(directory)
                    and directory.is_dir()
                ):
                    dirs.append(directory)
            file_count, dir_count = delete_entries(files, dirs)
            deleted += file_count + dir_count
            return True

        try:
            candidate = lock if orphan else record
            if is_link_or_junction(candidate) or is_link_or_junction(lock) or not candidate.is_file():
                return 0
            had_lock = lock.exists()
            if retire_lock(lock, remove_record) and had_lock:
                deleted += 1
        except OSError as exc:
            logger.debug("run store could not retire %s: %s", run_id, exc)
        return deleted

    async def close_stale_running(
        self,
        *,
        max_idle_hours: float = 6.0,
        now: datetime | None = None,
    ) -> list[str]:
        """把**陈旧** ``running`` 快照收尾为 ``FAILED``，返回被收尾的 run_id（升序）。

        判据：``context.status == RUNNING``、``context.updated_at`` 距 ``now`` 超过
        ``max_idle_hours``、:meth:`heartbeat` 写的心跳文件也不新鲜（缺文件 = 不新鲜），**且**此刻
        没有人持有它的执行权锁。活进程每轮迭代都经 ``RunContext.touch`` 刷新时钟，工具在途期间续租
        再刷新心跳，故「两条信号都过期」才判定进程已死（崩溃 / 被杀 / 容器回收 / 宿主重启）。

        五条不变量（缺一即污染统计、丢数据或误杀在跑的 run）：

        * **只能写 ``FAILED``**：``RunStatus`` 只有 running/completed/failed，写别值会让
          ``RunSnapshot`` 校验失败、该 run 在 ``runtime_stats`` 等读者眼里整条消失；
          failed 仍可 ``resume()``，语义与「被门控终止」一致。
        * **``updated_at`` 保持末次真实活动时刻**：``mark_terminal`` 会把时钟推到收尾时刻，
          而时长口径是 ``updated_at - started_at`` ⇒ 不回填会凭空放大数小时到数天
          （实测 4 个死 run 把某日的 run 累计时长从 4.2h 抬到 4.0d）。
        * **payload 原样保留**：整份快照 load→save，``messages``/``results``/
          ``final_answer`` 不动，收尾只改状态、时钟回填与 ``error``。
        * **心跳新鲜即不动**：单轮工具调用可以跑得比阈值久（快照的 ``updated_at`` 只在轮边界
          ``checkpoint`` 刷新），此时进程仍在干活，收尾会把它误标成 ``failed``。
        * **执行权锁被持有即不动**：判定与写盘全程持 ``execution_lock_path``（非阻塞）。锁是
          「有人正在这条 run 上干活」的**唯一**凭证，心跳与 ``updated_at`` 都只是时间信号
          （2026-12-08 审查 L4：不带锁的 load→FAILED→save 会覆写恢复中的 checkpoint）。

        ``now`` 为 naive 本地时间（与 ``iso_now`` 同口径），仅供测试注入。

        粗筛（mtime 先判，T-20261130-6 方案 A）：快照文件 mtime 早于 ``close_time -
        max_idle_hours`` 才值得 ``load``——写路径恒「``touch`` 后 ``save``」⇒ ``mtime >=
        updated_at``，mtime 还在空闲窗口内的文件不可能陈旧，免掉全量 Pydantic 反序列化（实测
        3649 份 / 166 MB ⇒ 24s）。前提「mtime ≈ updated_at」只在真实时钟下成立：``now`` 注入
        （测试时钟）与磁盘 mtime 不同基准 ⇒ 注入时禁用粗筛、退回全量 ``load``。
        """
        if max_idle_hours < 0:
            raise ValueError(f"max_idle_hours must be >= 0, got {max_idle_hours!r}")
        close_time = now or datetime.now()
        closed: list[str] = []
        # now 注入 = 测试时钟 ⇒ 粗筛禁用；生产（now=None）恒粗筛：一次 stat 扫描替代全量 load。
        mtime_cutoff = (close_time - timedelta(hours=max_idle_hours)).timestamp() if now is None else None
        candidates = (
            await asyncio.to_thread(self._stale_candidates_by_mtime, mtime_cutoff)
            if mtime_cutoff is not None
            else await self.list_runs()
        )
        for run_id in candidates:
            expired = await self._close_stale_locked(run_id, close_time=close_time, max_idle_hours=max_idle_hours)
            if expired is not None:
                closed.append(run_id)
                logger.warning("closed stale running run %s (idle %.1fh)", run_id, expired)
        return closed

    async def _close_stale_locked(self, run_id: str, *, close_time: datetime, max_idle_hours: float) -> float | None:
        """在**执行权锁内**判定并收尾一条陈旧快照；返回空闲小时数（没收尾 ⇒ ``None``）。

        ``load`` → 判定 → ``save`` 全程持 :meth:`execution_lock_path`（非阻塞、拿不到即跳过）：
        这是快照上最后一条不带锁的读改写（2026-12-08 审查 L4）。失效场景是「run 卡在一次超长
        provider 调用上」——心跳只在工具在途续租，快照的 ``updated_at`` 可能十几小时不动，于是
        自愈恢复（``resume``）与本方法的收尾交错：本方手里那份旧快照 ``save`` 回去，刚 checkpoint
        的进度被整份覆写，盘面短暂 ``FAILED`` + 陈旧 ``error``。锁被占**本身就证明**「另一个进程
        正在这条 run 上干活」——「陈旧 = 没人管」这个前提在那时不成立，跳过是唯一正确处置。

        成功路径顺带在锁内删心跳：心跳的存在意义是「别误杀活 run」，而收尾一旦把终态写上盘，
        这条信号就该随状态一起消失（先删心跳再落终态会让中途失败的收尾把活 run 暴露成陈旧）。

        锁文件不是本方法的东西时一个字都不动；**为本方法新建的那把**（``had_lock=False``）在判定
        结束后随锁退役——``runs/`` 不该因为一次体检就多出一个锁文件，也不该让下一次 ``prune`` 把
        它当成「记录回收时的配套锁」多记一项。
        """
        lock_path = self.execution_lock_path(run_id)
        had_lock = lock_path.exists()
        stack = AsyncExitStack()
        try:
            await stack.enter_async_context(file_lock(lock_path, timeout=0))
        except OSError:
            logger.debug("stale-run sweep skipped %s: execution lock is held by a live executor", run_id)
            return None
        try:
            return await self._close_stale_body(run_id, close_time=close_time, max_idle_hours=max_idle_hours)
        finally:
            try:
                await stack.aclose()
            except Exception:  # 释放失败不改变收尾结论（advisory 锁随进程退出释放）
                logger.debug("stale-run sweep: releasing execution lock of %s failed", run_id, exc_info=True)
            if not had_lock:
                # 拿到锁又被别人抢走（新执行者刚开跑）⇒ 抛 OSError，原样留下：那已经是它的锁了。
                try:
                    retire_lock(lock_path, _always_retire)
                except OSError:
                    logger.debug("stale-run sweep: could not retire the probe lock of %s", run_id)

    async def _close_stale_body(self, run_id: str, *, close_time: datetime, max_idle_hours: float) -> float | None:
        """持锁状态下真正做的判定 + 收尾（跳过条件见 :meth:`_close_stale_locked`）。"""
        snapshot = await self.load(run_id)
        if snapshot is None:
            return None
        ctx = snapshot.context
        if ctx.status != RunStatus.RUNNING:
            return None
        raw_updated = ctx.updated_at
        try:
            last = datetime.fromisoformat(raw_updated)
        except (TypeError, ValueError):
            # TypeError = aware/naive 混基准（存储时间戳来源不一，对照 ledger._parse_iso_to_naive）；
            # 单条异常快照只跳过不拖垮整轮收尾。
            logger.warning(
                "run %s has unparsable updated_at=%r; skipping stale-run sweep",
                run_id,
                raw_updated,
            )
            return None
        idle_hours = (close_time - last).total_seconds() / 3600.0
        if idle_hours <= max_idle_hours:
            return None
        # 陈旧快照也可能是「单轮跑得比阈值久」的活 run：工具在途期间续租顺带刷新心跳，
        # 心跳新鲜即证进程仍在干活，跳过收尾（否则会把在跑的 run 标成 failed）。
        if await asyncio.to_thread(self._heartbeat_is_fresh, run_id, now=close_time, max_idle_hours=max_idle_hours):
            return None
        ctx.mark_terminal(RunStatus.FAILED)
        ctx.metadata["stale_closed_run_id"] = run_id
        ctx.updated_at = raw_updated  # 回填：终态写入的 touch 不能当结束时刻
        snapshot.error = (
            f"interrupted: stale running snapshot (last update {raw_updated}, "
            f"idle {idle_hours:.1f}h > {max_idle_hours}h); "
            f"closed at {close_time.isoformat(timespec='seconds')} by RunStore.close_stale_running"
        )
        if "workspace_root" in ctx.model_fields_set:
            await self.save(snapshot)
        else:
            # 旧快照沿用文件所在项目，维护时不能把加载进程的默认 cwd 写成明确归属。
            payload = snapshot.model_dump(mode="json", exclude={"context": {"workspace_root"}})
            await self._write_payload(ctx.run_id, payload)
        await self._remove_heartbeat(run_id)
        return idle_hours

    def _stale_candidates_by_mtime(self, cutoff: float) -> list[str]:
        """mtime 粗筛的候选清单（同步盘扫，调用方放进线程跑）：mtime 早于 cutoff 的 run_id，升序。

        与 :meth:`list_runs` 同序（升序）⇒ 收尾清单的「发现序」口径不变；文件已消失（与
        prune 的竞态窗口）直接剔除，与「load 返回 None 跳过」同处置。
        """
        out: list[str] = []
        for path in sorted(self._base.glob("*.json")):
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime < cutoff:
                out.append(path.stem)
        return out

    async def prune(self, *, retention_days: int, min_interval_seconds: int = 0) -> int:
        """按保留期清理过期 run 快照，返回**删除项数**。``retention_days <= 0`` 时禁用（返回 0）。

        ``min_interval_seconds > 0`` 时再加一层**跨进程节流**：距上次清理不足该间隔就直接
        返回 0（不扫描）。生产由 ``PRUNE_MIN_INTERVAL_SECONDS`` 给定，避免每次 CLI 启动都
        重新扫一遍万级目录；短命进程（每次调用都是新进程）正是这层节流的主要受益者。

        删除范围（每项各计 1）：

        * 过期记录 ``<run_id>.json``（mtime 早于 cutoff）**及其配套 ``<run_id>.json.lock``**；
        * 过期记录的产物目录 ``<run_id>/``（如 rollout.jsonl）——避免留下无主产物；
        * **无主锁** ``<run_id>.json.lock``：记录已不存在（如被 :meth:`delete` 单独删除）且
          锁本身已过期。``persist.py`` 不主动删锁文件以规避 unlink 竞态，此处是 runs 侧
          唯一的合法回收时机（与 ``ledger.prune`` 同约定）；
        * **无主执行权锁** ``<run_id>.run.lock``：记录已不存在且锁自身过期（崩溃残留）；
        * **无主产物目录** ``<run_id>/``：记录已不存在且目录自身过期——``rmtree`` 中途失败的残余
          靠这条**目录自身驱动**的通道回收（记录驱动那条线在记录删掉之后就看不到它了）。

        前置闸门（决定「这条 run 一项都不删」而不是少删一项）：**执行权锁被持有 ⇒ 整条记录连同
        产物目录 / 心跳 / 配套锁全部保留**。判据是「有人正在跑它」，而 ``stat`` 出来的 mtime 在长跑
        run 上可以很久不动（短保留期 / 时钟跳变也会命中），所以过期判定不能替代锁探测——
        探测口径见 :meth:`_retire_run`。

        设计要点：

        * **轻量判定**：只看文件 ``mtime``，**不 load** 任何 Pydantic 模型（对齐 ``ledger.prune``
          的 P1-23 重写：万级文件下避免逐条 ``model_validate``）。
        * **不会误删在途 run**：在途 run 每次 ``checkpoint`` 都会刷新 mtime，而保留期以天计，
          远大于一次 run 的写入间隔。
        * **失败不中断**：单条 ``stat``/``unlink``/``rmtree`` 失败仅 ``debug`` 日志后继续；
          每 ``_PRUNE_PROGRESS_INTERVAL`` 条打一次进度 info（万级文件时不静默）。
        * **逐条持锁的代价（自觉权衡，别改回批量删）**：回收一条过期 run 要拿一次执行权锁
          （:func:`~heagent.pub.persist.retire_lock`），因此本路径从「扫一遍 + 一次批量删」变成
          「每条若干次系统调用」。万级 ``runs/`` 目录下比批量版慢，换来的是「不误删在跑 run」；
          想提速先看 ``tests/test_run_execution_lock.py::TestPruneOwnsTheExecutionLock`` 的判据为什么
          存在——无锁批量删会让「持锁回滚」这条不变量整体失效。
        """
        if retention_days <= 0:
            return 0
        stamp = prune_stamp_path(self._base)
        if await asyncio.to_thread(stamp_is_recent, stamp, min_interval_seconds):
            return 0
        if not await asyncio.to_thread(self._base.exists):
            return 0
        cutoff = time.time() - retention_days * 86_400
        entries = await asyncio.to_thread(scan_dir, self._base)
        records = [e for e in entries if not e.is_dir and e.path.name.endswith(".json")]
        locks = [e for e in entries if not e.is_dir and e.path.name.endswith(_LOCK_SUFFIX)]
        heartbeats = [e for e in entries if not e.is_dir and e.path.name.endswith(_HEARTBEAT_SUFFIX)]
        dirs = [e for e in entries if e.is_dir]
        deleted = await asyncio.to_thread(self._prune_entries, records, locks, heartbeats, dirs, cutoff)
        await asyncio.to_thread(touch_prune_stamp, stamp)

        total = len(records) + len(locks) + len(heartbeats)
        if total >= _PRUNE_PROGRESS_INTERVAL:
            logger.info("run store prune: done — deleted %d of %d entries", deleted, total)
        return deleted

    def _prune_entries(
        self,
        records: list[DirEntry],
        locks: list[DirEntry],
        heartbeats: list[DirEntry],
        dirs: list[DirEntry],
        cutoff: float,
    ) -> int:
        record_names = {entry.path.name for entry in records}
        deleted = 0
        for i, entry in enumerate(records):
            if i > 0 and i % _PRUNE_PROGRESS_INTERVAL == 0:
                logger.info("run store prune: scanned %d/%d records", i, len(records))
            if entry.mtime < cutoff:
                run_id = entry.path.stem
                # 盘上文件名未必长得像 run_id（手工 / 旧版工具放进 runs/ 的脏文件）：
                # ``_retire_run`` 对这类名字 fail-loud，后台清理这一侧按「跳过」处置——
                # 猜不出它属于哪条 run，也就不该替它拼路径去删东西（A88）。
                if _RUN_ID_RE.fullmatch(run_id) is None:
                    logger.debug("run store prune: skipping %s, not a legal run_id", entry.path.name)
                    continue
                deleted += self._retire_run(run_id, cutoff=cutoff)
        for entry in locks:
            if entry.path.name.endswith(_EXEC_LOCK_SUFFIX) and entry.mtime < cutoff:
                run_id = entry.path.name[: -len(_EXEC_LOCK_SUFFIX)]
                if f"{run_id}.json" not in record_names and _RUN_ID_RE.fullmatch(run_id) is not None:
                    deleted += self._retire_run(run_id, cutoff=cutoff, orphan=True)
        deleted += self._retire_orphan_locks(locks, record_names=record_names, cutoff=cutoff)
        deleted += self._retire_orphan_dirs(dirs, record_names=record_names, cutoff=cutoff)
        # 心跳不是锁（没有持有者概念）⇒ 不进持锁回收，仍走批量删。
        files = self._expired_heartbeats(heartbeats, record_names=record_names, cutoff=cutoff)
        files_deleted, _ = delete_entries(files, [])
        return deleted + files_deleted

    def _retire_orphan_dirs(self, dirs: list[DirEntry], *, record_names: set[str], cutoff: float) -> int:
        """回收**无主**的产物目录（``<run_id>/``，如 ``rollout.jsonl`` 的落点），返回回收数。

        存在的理由（2026-12-08 审查 L6a）：:meth:`_retire_run` 是「先 unlink 记录、后 ``rmtree``
        产物目录」，``rmtree`` 中途失败（权限 / 共享冲突 / 半个树被占）时记录**已经没了**，而下一轮
        ``prune`` 的候选只有「记录驱动」一条线 ⇒ 这个目录再也没有回收通道，永久泄漏一个目录。
        这里补的正是**目录自身驱动**的第二条通道：记录不存在 + 目录自身也过期，下次 prune 仍会命中。

        回收动作同样持执行权锁（:func:`~heagent.pub.persist.retire_lock`）：目录名与 ``run_id``
        同源，若有人正用这个 id 重建 run（记录刚被建、尚在首次写入窗口内），无证明的 ``rmtree``
        会把在途产物删掉。拿不到锁 ⇒ 保留到下一轮。

        筛选三道：记录名在 ``record_names`` 里的一律跳过（在途 / 新鲜 run 的目录绝不碰）、目录名
        必须长得像 ``run_id``（``RUN_ID_PATTERN``，挡住未来往 ``runs/`` 放别的子目录）、符号链接
        一律不动（与全库其余 GC 同一立场：不穿透别人的盘面）。
        """
        retired = 0
        for entry in dirs:
            name = entry.path.name
            if f"{name}.json" in record_names or entry.mtime >= cutoff:
                continue
            if is_link_or_junction(entry.path) or not _RUN_ID_RE.fullmatch(name):
                continue
            try:
                if retire_lock(self.execution_lock_path(name), partial(_remove_tree, entry.path)):
                    retired += 1
            except OSError:
                logger.debug("run store prune: artifact dir %s is in use; keeping it", entry.path)
        return retired

    def _retire_orphan_locks(self, locks: list[DirEntry], *, record_names: set[str], cutoff: float) -> int:
        """回收**无主**的配套短锁（``<run_id>.json.lock``），返回回收数。

        筛选条件与旧实现相同（记录已不存在 **且** 锁自身也过期），唯一区别是**回收动作持锁**：
        经 :func:`~heagent.pub.persist.retire_lock` 先非阻塞拿锁、拿到才 ``unlink``，拿不到即保留
        等下一轮。理由是同一模块的 :meth:`_retire_run` 已经这么做，两套口径没有语义依据——而
        「扫描出候选」到「执行删除」之间，若有人用同一 ``run_id`` 重建记录并开始写，无证明的
        ``unlink`` 会让「持有者仍锁着旧 inode」与「下一个写入者 open 出同路径新文件」同时成立，
        互斥就此失效（与 :func:`~heagent.pub.persist.reap_dangling_locks` 的口径也一致）。

        双门槛本身已让候选很少：记录名在 ``record_names`` 里的一律跳过（写方在「有锁无记录」的
        首次写入窗口里，锁 mtime 必然新鲜，也过不了年龄门槛）。持锁回收是为那一个剩余窗口兜底。
        """
        retired = 0
        for i, entry in enumerate(locks):
            if i > 0 and i % _PRUNE_PROGRESS_INTERVAL == 0:
                logger.info("run store prune: scanned %d/%d locks", i, len(locks))
            if entry.path.name.endswith(_EXEC_LOCK_SUFFIX):
                continue  # 执行权锁由 _retire_run 的 orphan 分支持锁回收（判定条件不同）
            record_name = entry.path.name[: -len(_LOCK_SUFFIX)]  # <run_id>.json.lock → <run_id>.json
            if record_name in record_names or entry.mtime >= cutoff:
                continue
            try:
                if retire_lock(entry.path, _always_retire):
                    retired += 1
            except OSError:
                # 被持有（或有主）⇒ 保留到下一轮：后台清理宁可少删一次。
                logger.debug("run store prune: orphan lock %s is held; keeping it", entry.path)
        return retired

    def _expired_heartbeats(self, heartbeats: list[DirEntry], *, record_names: set[str], cutoff: float) -> list[Path]:
        """挑出该删的心跳文件：记录已不存在（本轮被回收 / 被 ``delete``）且心跳自身也过期。

        记录还在的由 ``checkpoint`` / ``close_stale_running`` 自己收尾；心跳新鲜但记录已没了的情况
        只可能是「另一个进程刚删了记录」——留着下一轮再判，不抢删。
        """
        doomed: list[Path] = []
        for entry in heartbeats:
            record_name = entry.path.name[: -len(_HEARTBEAT_SUFFIX)] + ".json"
            if record_name not in record_names and entry.mtime < cutoff:
                doomed.append(entry.path)
        return doomed

    def _read_tree_nodes(self) -> dict[str, RunNode]:
        """同步批量读取全部快照的 context 并建节点（供 :meth:`build_run_tree` 线程卸载）。

        校验口径：``context`` 仍经 ``RunContext`` 完整校验；``messages`` / ``results`` 等
        payload 不解析——树只依赖 context，payload 损坏不影响层级查询（resume 走 :meth:`load`
        仍完整校验）。损坏 JSON / context 不合 schema → 记 warning 跳过（P1-2 口径不变）。
        """
        nodes: dict[str, RunNode] = {}
        if not self._base.exists():
            return nodes
        for path in sorted(self._base.glob("*.json")):
            run_id = path.stem
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                ctx = RunContext.model_validate(raw["context"])
            except (OSError, ValueError, KeyError, TypeError) as exc:
                # ValueError 覆盖 JSONDecodeError / UnicodeDecodeError / pydantic ValidationError
                logger.warning("Skipping corrupted or unreadable run snapshot: %s (%s)", run_id, type(exc).__name__)
                continue
            nodes[run_id] = RunNode(run_id=run_id, parent_run_id=ctx.parent_run_id, status=ctx.status)
        return nodes

    def _path(self, run_id: str) -> Path:
        """run_id → 快照文件路径（``<base>/<run_id>.json``）。"""
        return self._base / f"{run_id}.json"

    def _heartbeat_path(self, run_id: str) -> Path:
        """run_id → 心跳文件路径（``<base>/<run_id>.alive``）。"""
        return self._base / f"{run_id}{_HEARTBEAT_SUFFIX}"

    def execution_lock_path(self, run_id: str) -> Path:
        """run_id → **执行权锁**路径（``<base>/<run_id>.run.lock``）。

        语义：**谁在执行这条 run，谁就持有这把锁**，持有期 = 整次 ``run()`` / ``resume()``
        （不是单次写的短临界区，那是 :func:`heagent.pub.persist.file_lock` 在 ``<run_id>.json.lock``
        上做的事，两者不可混用同一文件）。它是「这条 run 有没有人在跑」的**唯一盘面信号**：
        ``updated_at`` 只在轮边界刷新、心跳只覆盖工具在途，二者都答不了「另一进程正在跑它吗」。

        落点选 runs 目录而不是工作区 ``.heagent/``：这条事实的共享范围恰好等于「共享同一份
        快照的进程们」，而快照就在 ``self._base``；cwd 锚定的锁根在「同项目不同 cwd」下会
        各锁各的。

        写入方是 agent 侧（``run_lifecycle.init_or_resume``），本类只提供落点与回收口径——
        ``engine/`` 不认识 resume，也不需要知道谁在持锁。文件名直接拼 ``run_id``：它已被
        ``RunContext.run_id`` 的 pattern 约束为单段安全字符。
        """
        return self._base / f"{run_id}{_EXEC_LOCK_SUFFIX}"

    def _heartbeat_is_fresh(self, run_id: str, *, now: datetime, max_idle_hours: float) -> bool:
        """心跳文件是否新鲜（与 ``close_stale_running`` 同阈值口径）。"""
        try:
            mtime = self._heartbeat_path(run_id).stat().st_mtime
        except OSError:
            return False
        return (now.timestamp() - mtime) <= max_idle_hours * 3600.0

    async def heartbeat(self, run_id: str) -> None:
        """刷新 run 的心跳文件（在途工具期间由 agent 层周期调用）。

        为什么需要它：快照的 ``updated_at`` 只在轮边界 ``checkpoint()`` 刷新，一次 ``shell`` /
        子 Agent / provider 调用跑过 ``RUN_STALE_IDLE_HOURS``（默认 6h）时快照就是陈旧的，
        别的进程启动时会把在跑的 run 误判成死 run。心跳把「还在干活」这条事实落到磁盘，
        :meth:`close_stale_running` 见到新鲜心跳即跳过收尾。

        刻意 best-effort（只记 debug）：写心跳失败最多让收尾退回旧口径（可能误判一次），
        但绝不该让工具执行因一条判活信号而改变结果。
        """

        def _touch() -> None:
            path = self._heartbeat_path(run_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

        try:
            await asyncio.to_thread(_touch)
        except OSError:
            logger.debug("Run heartbeat write failed for %s; stale-run sweep falls back to idle time", run_id)

    async def _remove_heartbeat(self, run_id: str) -> None:
        """删除心跳文件（best-effort：不存在即视为已清理）。"""
        try:
            await asyncio.to_thread(self._heartbeat_path(run_id).unlink)
        except OSError:
            logger.debug("Run heartbeat removal skipped for %s (missing or unlinkable)", run_id)
