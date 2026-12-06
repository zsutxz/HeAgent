"""自动续跑端到端承兑（E81-S10 / R1 · R2）。

原票面是「真机双进程承兑」（`hitl`：宿主置 `.env`、重启 daemon、人工制造并发窗口）。重切后由三条
机器可判的判据承载同一个承兑目标 —— 「同一 run 最多被续一次」：

- **A 单进程真链路**：真配置（`RUN_AUTO_RESUME_ENABLED` / `MODE=resume`）→ 真 ``AgentLoop.run()``
  → ``init_new_run`` 的 sweep → 形态 B 挂起 → ``execute_run`` 的 ``finally`` 投递 → claim 锁 →
  ``resume()``；断言**逐 run 公告恰一条**、汇总行 `executed=` 对得上、种子快照终态 ``completed``、
  ``resumed_from_iteration`` 保留、``auto_resume`` 标记已摘（80.4 不变量）、runs 目录不多出 run。
- **B 跨两个真进程**：共享 runs 目录 + 共享 cwd 锁根（`AUTO_RESUME_LOCK_DIR` 是 cwd 锚定的相对路径）
  + 同一 workspace；后起的那条进程再扫一遍 ⇒ 全局仍**恰一条**公告、种子不被二次续跑。这条覆盖的
  正是 A79 的原始症状（两个进程各跑一遍）。
- **C/D 两档零执行**：`report` 在真链路上只出一条清单行、种子仍 `failed`；`off` 一条 `run_auto_resume`
  都不产生、不挂起。

**刻意不在这里覆盖的东西**：争用 reason（`cross_process_claimed` / `workspace_busy`）要有确定性
判据只能靠「持有锁 / 持有 workspace 锁」，那两条住 `tests/test_auto_resume_claim.py` 与
`tests/test_auto_resume_workspace.py`；「两个进程都读到 RUNNING 再抢同一把锁」在真进程里只能靠时序撞
出来，属真机承兑面（见 `docs/Goal-5/brief.md` 的「延期项」）。

为什么判据里还要读**日志文件**：生产上的承兑动作就是 ``grep logs/*.log``；``caplog`` 只证明 logger
收到过一行，不证明落盘格式可 grep。B 的跨进程聚合也只能落在文件上。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import subprocess  # noqa: S404 - 判据 B 的被测对象就是「两个真进程」
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from heagent.agent import auto_resume as ar
from heagent.agent import run_lifecycle
from heagent.agent.loop import AgentLoop
from heagent.config import reset_settings
from heagent.engine import EngineContainer, RunStatus
from heagent.engine.context import RunContext
from heagent.engine.store import RunStore
from heagent.pub.persist import file_lock
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage

if TYPE_CHECKING:
    from heagent.providers.base import ProviderMetadata

pytestmark = pytest.mark.usefixtures("clean_settings")

REPO_ROOT = Path(__file__).resolve().parents[1]
RESUME_NOTICE = "resumed_from_iteration="


class _PlainProvider:
    """一次回答即终局（``finish_reason=stop``、无 tool_calls）—— 续跑与前台 run 共用。"""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def send(self, messages: Any, *, tools: Any = None) -> Any:
        self.prompts.append(getattr(messages[-1], "content", ""))
        return ProviderResponse(
            content="ok",
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="stop",
        )

    async def stream(self, messages: Any, *, tools: Any = None) -> Any:
        yield await self.send(messages, tools=tools)

    def get_metadata(self) -> ProviderMetadata:
        from heagent.providers.base import ProviderMetadata

        return ProviderMetadata(name="stub", model="stub")


class _GatedProvider(_PlainProvider):
    """``send`` 卡在 ``release`` 上：用来制造「前台 run 仍在跑」的确定窗口。"""

    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, messages: Any, *, tools: Any = None) -> Any:
        self.started.set()
        await self.release.wait()
        return await super().send(messages, tools=tools)


def _stale_ctx(*, iteration: int = 2, idle_hours: float = 48.0) -> RunContext:
    """「最后活动于 48 小时前」的运行上下文（真时钟，不依赖夹具时点）。"""
    ctx = RunContext(iteration=iteration, metadata={})
    ctx.updated_at = (datetime.now() - timedelta(hours=idle_hours)).isoformat(timespec="seconds")
    return ctx


async def _seed_stale(store: RunStore) -> str:
    """写一条「陈旧的 running」快照，返回 run_id（真 sweep 会把它收尾成 FAILED）。"""
    ctx = _stale_ctx()
    await store.start(ctx, prompt="p", system="s")
    await store.checkpoint(ctx, prompt="p", system="s", messages=[Message(role=Role.USER, content="hi")], results=[])
    # sweep 的 mtime 粗筛（T-20261205-1 方案 A）以「mtime ≈ updated_at」为前提：回拨 updated_at
    # 的同时老化文件 mtime，否则粗筛把种子当新鲜文件跳过、sweep 永远空手。
    age = (datetime.now() - datetime.fromisoformat(ctx.updated_at)).total_seconds()
    stamp = time.time() - age
    os.utime(store._path(ctx.run_id), (stamp, stamp))
    return ctx.run_id


def _lines(caplog: Any, needle: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if needle in r.getMessage()]


async def _drain_tasks() -> None:
    """清场：把本用例派生出的后台续跑任务收干净（集合是容器级共享态）。"""
    for task in list(run_lifecycle._AUTO_RESUME_TASKS):
        run_lifecycle._AUTO_RESUME_TASKS.discard(task)
        if not task.done():
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


async def _wait_for(predicate: Any, *, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"等待超时（{timeout}s）")


def _use_mode(monkeypatch: pytest.MonkeyPatch, mode: str, lock_root: Path) -> None:
    """把锁根钉到 tmp（默认是仓库根的 ``.heagent/``）并按档位置环境。"""
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_DIR", lock_root)
    monkeypatch.setenv("RUN_AUTO_RESUME_ENABLED", "true" if mode != "off" else "false")
    monkeypatch.setenv("RUN_AUTO_RESUME_MODE", mode)
    reset_settings()


# ── A 单进程真链路 ──


@pytest.mark.asyncio
async def test_the_whole_chain_resumes_the_stale_run_once(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """真配置 → 真 run → 真 sweep → 形态 B 挂起 → 投递 → claim → resume：全程只续一次。"""
    _use_mode(monkeypatch, "resume", tmp_path / "locks")
    store = RunStore(base_dir=str(tmp_path / "runs"))
    run_id = await _seed_stale(store)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    provider = _GatedProvider()
    loop = AgentLoop(provider, engine=engine, context_dir=str(tmp_path), max_iterations=3)

    try:
        with caplog.at_level(logging.WARNING):
            task = asyncio.create_task(loop.run("hi"))
            await asyncio.wait_for(provider.started.wait(), timeout=20)
            await asyncio.sleep(0.05)  # 给「万一有人当场投递」留出窗口

            # 形态 B 的时序前提：触发 run 还在跑 ⇒ 清单只挂起、零公告（这条同时是「投递挪回
            # init_new_run」注入的判据 —— 挪回去的实现在此窗口里会撞上自己人持有的 workspace 锁）
            assert loop._pending_auto_resume == [run_id]
            assert _lines(caplog, RESUME_NOTICE) == [], "触发 run 还没结束，续跑就已投递"

            provider.release.set()
            assert await asyncio.wait_for(task, timeout=20) == "ok"
            # 公告在 ``resume()`` **之前**打、汇总行在批次**收尾**才打 ⇒ 两者要分别等；
            # 「等公告后立刻断言汇总行与终态」在慢盘上是假红源（判据不能假设 20ms 跑完一轮）。
            await _wait_for(lambda: bool(_lines(caplog, "candidates=")))

        # ① 逐 run 公告恰一条，且带重放起点（第 2 轮的快照 ⇒ 从 2 续）
        notices = _lines(caplog, RESUME_NOTICE)
        assert len(notices) == 1, notices
        assert f"run_id={run_id}" in notices[0]
        assert "resumed_from_iteration=2" in notices[0]

        # ② 汇总行与执行清单对账（81.2 那一行是「谁真的跑了」的唯一台账）
        summary = _lines(caplog, "candidates=")
        assert len(summary) == 1, summary
        assert f"executed=[{run_id}@2]" in summary[0]

        # ③ 种子快照真的跑到终态，且 80.4 的两条不变量都成立
        snapshot = await store.load(run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.COMPLETED
        # 该键在 ``resume()`` **之前**就写盘（``_mark_auto_resume``）⇒ 单独看它可空过；
        # 真正的牙是下一行「标记已摘」：只有跑到终态才会摘。
        assert snapshot.context.metadata.get("resumed_from_iteration") == 2
        assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata

        # ④ 续跑是**同一条 run 接着跑**，不为它另开一条（runs 目录只多出触发 run 那份）
        assert len(list((tmp_path / "runs").glob("*.json"))) == 2
    finally:
        await _drain_tasks()


# ── B 跨两个真进程 ──

_DRIVER = '''\
"""端到端承兑驱动（由测试写到 tmp 目录后以子进程启动）：真 ``AgentLoop.run()`` + 真自动续跑链路。"""

import asyncio
import json
import logging
import sys
from pathlib import Path

from heagent.agent import run_lifecycle
from heagent.agent.loop import AgentLoop
from heagent.config import reset_settings
from heagent.engine.container import EngineContainer
from heagent.engine.store import RunStore
from heagent.providers.base import ProviderMetadata
from heagent.pub.types import ProviderResponse, TokenUsage

runs_dir, workspace, log_path, out_path, ready_path, release_path = sys.argv[1:7]

logging.basicConfig(
    filename=log_path, level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
)
reset_settings()


class _Stub:
    """首发回答前报到（sweep 已后台化到维护任务里，此刻通常仍在后台跑），可选卡在 ``release`` 上。"""

    def __init__(self, ready: str, release: str | None) -> None:
        self._ready = ready
        self._release = release
        self._first = True

    async def send(self, messages, *, tools=None):
        if self._first:
            self._first = False
            Path(self._ready).write_text("swept", encoding="utf-8")
            if self._release is not None:
                while not Path(self._release).exists():
                    await asyncio.sleep(0.02)
        return ProviderResponse(
            content="ok",
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="stop",
        )

    async def stream(self, messages, *, tools=None):
        yield await self.send(messages, tools=tools)

    def get_metadata(self):
        return ProviderMetadata(name="stub", model="stub")


async def main() -> None:
    store = RunStore(base_dir=runs_dir)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    loop = AgentLoop(
        _Stub(ready_path, None if release_path == "-" else release_path),
        engine=engine,
        context_dir=workspace,
        max_iterations=3,
    )
    answer = await loop.run("hi")
    # 投递发生在 run 终结侧（形态 B）：必须等后台批次**跑完**再退出，否则子进程收尾会取消它。
    # 注意不能用 drain_auto_resume_tasks —— 那是关停用的「取消并等待」，会把刚投递的批次杀掉。
    for _ in range(1500):
        tasks = list(run_lifecycle._AUTO_RESUME_TASKS)
        if not tasks or all(task.done() for task in tasks):
            break
        await asyncio.sleep(0.02)
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    Path(out_path).write_text(json.dumps({"answer": answer}), encoding="utf-8")


asyncio.run(main())
'''


@pytest.mark.asyncio
async def test_a_second_real_process_does_not_resume_the_run_again(tmp_path: Path) -> None:
    """两个真进程共享 runs 目录与锁根：先起的那条续一次，后起的那条零续跑。"""
    lock_root = tmp_path / "cwd"
    lock_root.mkdir()
    runs_dir = tmp_path / "runs"
    workspace = tmp_path / "ws"
    workspace.mkdir()
    store = RunStore(base_dir=str(runs_dir))
    run_id = await _seed_stale(store)

    driver = tmp_path / "driver.py"
    driver.write_text(_DRIVER, encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": str(REPO_ROOT / "src"),
        "RUN_AUTO_RESUME_ENABLED": "true",
        "RUN_AUTO_RESUME_MODE": "resume",
    }

    def _spawn(tag: str, release: str) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603 - 参数固定，无 shell
            [
                sys.executable,
                str(driver),
                str(runs_dir),
                str(workspace),
                str(tmp_path / f"{tag}.log"),
                str(tmp_path / f"{tag}.json"),
                str(tmp_path / f"{tag}.ready"),
                release,
            ],
            cwd=str(lock_root),  # 锁根 = cwd（两进程共享 ⇒ 看得见同一把锁）
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    holder = _spawn("holder", str(tmp_path / "release"))
    second: subprocess.Popen[bytes] | None = None
    try:
        await _wait_for(lambda: (tmp_path / "holder.ready").exists(), timeout=60)

        # 第二个进程在「第一条已在跑、种子已被收尾」的窗口里起来：它的 sweep 看不到候选。
        second = _spawn("second", "-")
        _, second_err = await asyncio.to_thread(second.communicate)
        assert second.returncode == 0, second_err.decode("utf-8", "replace")

        (tmp_path / "release").write_text("go", encoding="utf-8")
        _, holder_err = await asyncio.to_thread(holder.communicate)
        assert holder.returncode == 0, holder_err.decode("utf-8", "replace")

        holder_log = (tmp_path / "holder.log").read_text(encoding="utf-8", errors="replace")
        second_log = (tmp_path / "second.log").read_text(encoding="utf-8", errors="replace")

        # ① 跨两个进程合计恰一条公告，且在先起的那条里
        assert holder_log.count(RESUME_NOTICE) == 1, holder_log
        assert f"run_id={run_id}" in holder_log
        assert second_log.count(RESUME_NOTICE) == 0, second_log

        # ② 后起的那条既没执行、也没落争用 reason。**注意这条断言证明什么**：后起进程的 sweep
        #    为空（种子已被收尾）⇒ 它证明「空 sweep 不复生已收口的 run」，**不**证明「claim 锁挡住了谁」；
        #    争用面（`cross_process_claimed` / `workspace_busy`）的确定性判据住
        #    `test_auto_resume_claim.py` / `test_auto_resume_workspace.py`，本断言只对其反脆弱。
        assert "cross_process_claimed" not in second_log, second_log
        assert "workspace_busy" not in second_log, second_log

        # ③ 种子只被续一次：终态 completed、重放起点保留、标记已摘
        snapshot = await store.load(run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.COMPLETED
        assert snapshot.context.metadata.get("resumed_from_iteration") == 2
        assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata
    finally:
        for proc in (holder, second):
            if proc is not None and proc.poll() is None:  # pragma: no cover - 失败路径兜底
                proc.kill()


# ── C / D 两档端到端零执行 ──


@pytest.mark.asyncio
async def test_report_mode_lists_the_candidate_and_leaves_it_alone(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``report`` 档在真链路里只出一条清单行、零执行：种子仍是 ``failed``、无标记。"""
    _use_mode(monkeypatch, "report", tmp_path / "locks")
    store = RunStore(base_dir=str(tmp_path / "runs"))
    run_id = await _seed_stale(store)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    loop = AgentLoop(_PlainProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=3)

    try:
        with caplog.at_level(logging.WARNING):
            assert await loop.run("hi") == "ok"
            await _wait_for(lambda: bool(_lines(caplog, "mode=report")))

        summary = _lines(caplog, "mode=report")
        assert len(summary) == 1, summary
        assert "candidates=1" in summary[0]
        assert f"resumable=[{run_id}@2]" in summary[0]
        assert _lines(caplog, RESUME_NOTICE) == []

        snapshot = await store.load(run_id)
        assert snapshot is not None
        assert snapshot.context.status is RunStatus.FAILED
        # 冗余（report 档不走 ``_mark_auto_resume``；真走了会先被上面的「零公告」抓到），留着防退化。
        assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata
    finally:
        await _drain_tasks()


@pytest.mark.asyncio
async def test_off_mode_produces_no_auto_resume_output(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``off`` 档在真链路里一条 ``run_auto_resume`` 都没有，也不往挂起清单里放东西。"""
    _use_mode(monkeypatch, "off", tmp_path / "locks")
    store = RunStore(base_dir=str(tmp_path / "runs"))
    run_id = await _seed_stale(store)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    provider = _GatedProvider()
    loop = AgentLoop(provider, engine=engine, context_dir=str(tmp_path), max_iterations=3)

    with caplog.at_level(logging.WARNING):
        task = asyncio.create_task(loop.run("hi"))
        await asyncio.wait_for(provider.started.wait(), timeout=20)
        await asyncio.sleep(0.05)
        # ``off`` 档的核心不变量（INV-1）：sweep 照常收尾，但**不挂起**、不构造扫描器。
        # 断言必须落在 run 中途 —— run 终结侧的投递会把清单取空，事后看永远是 ``[]``。
        assert loop._pending_auto_resume == []

        provider.release.set()
        assert await asyncio.wait_for(task, timeout=20) == "ok"
        # sweep 已后台化（方案 A）：「照常收尾」发生在后台任务里，等它跑完再验终态。
        await run_lifecycle.drain_startup_maintenance()

    assert _lines(caplog, "run_auto_resume") == []
    snapshot = await store.load(run_id)
    assert snapshot is not None
    assert snapshot.context.status is RunStatus.FAILED  # sweep 照常收尾，只是不续


# ── E 闸门忙 ⇒ 生产 requeue 闭包回灌 ⇒ 下一次投递真续 ──


@pytest.mark.asyncio
async def test_workspace_busy_requeues_and_the_next_delivery_resumes(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """workspace 闸门被占 ⇒ 整批 `workspace_busy`、候选经**生产** `requeue` 闭包灌回挂起清单 ⇒ 下一次投递真续一次。

    这条盯的是 ``run_lifecycle._build_scanner`` 里那个闭包（``loop._pending_auto_resume.extend``）：
    既有 workspace 用例自带 ``requeue`` 回调，**不经过**生产装配 ⇒ 把闭包改成空操作时全仓仍绿，
    后果是「闸门忙一次，本进程再也不续」（扫描器 docstring 自己写着「不回灌 = 永远不续」）。
    """
    _use_mode(monkeypatch, "resume", tmp_path / "locks")
    store = RunStore(base_dir=str(tmp_path / "runs"))
    run_id = await _seed_stale(store)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    loop = AgentLoop(_PlainProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=3)
    workspace_lock = ar.workspace_lock_path(str(tmp_path))
    workspace_lock.parent.mkdir(parents=True, exist_ok=True)

    try:
        with caplog.at_level(logging.WARNING):
            # Plan A backgrounding: pending is populated by the background maintenance task; make the
            # test premise deterministic by holding the provider until pending is populated.
            # 只门第一次调用：续跑段（克隆共享同一 provider 实例）发生在投递清空 pending 之后，
            # 逐次等待会在那里空转到超时。
            _real_send = loop.provider.send
            _pending_seen = False

            async def _send_after_pending(messages: Any, *, tools: Any = None) -> Any:
                nonlocal _pending_seen
                if not _pending_seen:
                    deadline = time.monotonic() + 10
                    while not loop._pending_auto_resume:
                        if time.monotonic() > deadline:
                            raise AssertionError("pending not populated within 10s")
                        await asyncio.sleep(0.01)
                    _pending_seen = True
                return await _real_send(messages, tools=tools)

            monkeypatch.setattr(loop.provider, "send", _send_after_pending)

            # 「外部占着 workspace」：另一入口正在跑前台 run 的等价形态
            async with file_lock(workspace_lock, timeout=0):
                assert await loop.run("hi") == "ok"
                await _wait_for(lambda: any("workspace_busy" in line for line in _lines(caplog, "candidates=")))

            assert loop._pending_auto_resume == [run_id]  # 回灌成立（否则候选永久丢失）
            assert _lines(caplog, RESUME_NOTICE) == []  # 闸门忙时零执行

            # 锁放掉后的下一次投递（同一个 run 的终结侧）把它真续一次
            assert await loop.run("again") == "ok"
            await _wait_for(lambda: bool(_lines(caplog, RESUME_NOTICE)))

        assert len(_lines(caplog, RESUME_NOTICE)) == 1, _lines(caplog, RESUME_NOTICE)
        # 恢复在后台异步收尾：「恢复通知已发 ≠ 终态已落盘」。负载下不能赌时序，轮询等 COMPLETED。
        snapshot = None
        deadline = time.monotonic() + 10
        while snapshot is None or snapshot.context.status is not RunStatus.COMPLETED:
            snapshot = await store.load(run_id)
            if time.monotonic() > deadline:
                raise AssertionError(f"恢复的 run 未在 10s 内落终态：{snapshot!r}")
            await asyncio.sleep(0.05)
    finally:
        await _drain_tasks()


# ── F 前台 run 失败仍要投递（挂起清单不能滞留） ──


class _FailingProvider(_PlainProvider):
    """前台 run 的 provider 直接抛错：验「失败路径的 finally 也投递」。"""

    async def send(self, messages: Any, *, tools: Any = None) -> Any:
        raise RuntimeError("boom")


@pytest.mark.asyncio
async def test_a_failed_trigger_run_still_delivers_the_pending_batch(
    tmp_path: Path, caplog: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """前台 run 抛错时 `finally` 仍投递：种子已 FAILED，下一进程 sweep 只认 RUNNING ⇒ 不投递就是永久滞留。"""
    _use_mode(monkeypatch, "resume", tmp_path / "locks")
    store = RunStore(base_dir=str(tmp_path / "runs"))
    run_id = await _seed_stale(store)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    loop = AgentLoop(_FailingProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=3)

    # Plan A backgrounding: pending is populated by the background maintenance task; make the
    # test premise deterministic by holding the provider until pending is populated.
    # 只门第一次调用：续跑段（克隆共享同一 provider 实例）发生在投递清空 pending 之后，
    # 逐次等待会在那里空转到超时；等待后照旧 raise RuntimeError("boom")，语义与原 provider 一致。
    _pending_seen = False

    async def _send_after_pending(messages: Any, *, tools: Any = None) -> Any:
        nonlocal _pending_seen
        if not _pending_seen:
            deadline = time.monotonic() + 10
            while not loop._pending_auto_resume:
                if time.monotonic() > deadline:
                    raise AssertionError("pending not populated within 10s")
                await asyncio.sleep(0.01)
            _pending_seen = True
        raise RuntimeError("boom")

    monkeypatch.setattr(loop.provider, "send", _send_after_pending)

    try:
        with caplog.at_level(logging.WARNING):
            with pytest.raises(RuntimeError):
                await loop.run("hi")
            # 续跑用的是同一个（会抛错的）provider ⇒ 这里只验「投递发生了」：公告在 ``resume()`` 之前打
            await _wait_for(lambda: bool(_lines(caplog, RESUME_NOTICE)))

        notices = _lines(caplog, RESUME_NOTICE)
        assert len(notices) == 1, notices
        assert f"run_id={run_id}" in notices[0]
    finally:
        await _drain_tasks()
