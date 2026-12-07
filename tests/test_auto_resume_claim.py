"""跨进程续跑唯一执行者（E81-S06 / R1，台账 A79 上半）。

三条判据对应票面 verify：

1. **跨进程被挡**：另一持有者占着同一 run 的锁 ⇒ 本进程落 ``cross_process_claimed``、不执行续跑；
2. **锁内二次确认**：另一进程在本进程「判定之后、抢锁之前」写下标记 ⇒ 本进程在锁内重读到
   ``already_resumed`` 并跳过（没有这一层就是 A79 的原始症状：两条进程各跑一遍）；
3. **两进程真并发**：两个 ``subprocess`` 同时抢同一 run，恰好一次 ``resume()`` 被执行。

锁**按 run** 一文件（``<数据根>/auto_resume-<run_id>.lock``）：判据 4 把这条粒度钉住，免得后人
改成「整批一把锁」—— 那会让「A 进程正在续 run-1」把 B 进程所有 run 的续跑一起挡掉。

为什么两进程用例要自己造闸门：``resume()`` 若立即返回，后来者拿到锁时标记已在盘上，落
``already_resumed``（也是正确行为，但不是 ``cross_process_claimed`` 那条路径）。要让「抢锁超时」
这条路径**必然**被走到，胜者必须持锁超过败者的超时 ⇒ 假 ``resume()`` 卡在释放文件上，败者的
``AUTO_RESUME_LOCK_TIMEOUT`` 设成 1.0s、胜者持锁约 2s。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess  # noqa: S404 - 本用例的被测对象就是「两个真进程」
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from heagent.agent import auto_resume as ar
from heagent.engine import EngineContainer
from heagent.engine.context import RunContext
from heagent.engine.store import RunStore
from heagent.pub.persist import file_lock as real_file_lock
from heagent.pub.types import Message, Role
from heagent.pub.workspace import WorkspacePaths

if TYPE_CHECKING:
    import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _config(*, mode: str = "resume") -> SimpleNamespace:
    return SimpleNamespace(run_auto_resume_enabled=True, run_auto_resume_mode=mode)


def _stale_ctx(*, iteration: int = 2, idle_hours: float = 48.0) -> RunContext:
    ctx = RunContext(iteration=iteration)
    ctx.updated_at = (datetime.now() - timedelta(hours=idle_hours)).isoformat(timespec="seconds")
    return ctx


async def _seed_and_sweep(tmp_path: Any) -> tuple[EngineContainer, str]:
    """种一条陈旧 running 并用**真** sweep 收尾，返回 ``(container, run_id)``。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    ctx = _stale_ctx()
    await store.start(ctx, prompt="p", system="s")
    messages = [Message(role=Role.USER, content="hi")]
    await store.checkpoint(ctx, prompt="p", system="s", messages=messages, results=[])
    # sweep 的 mtime 粗筛（方案 A）以「mtime ≈ updated_at」为前提：回拨 updated_at 时同步老化 mtime。
    age = (datetime.now() - datetime.fromisoformat(ctx.updated_at)).total_seconds()
    stamp = time.time() - age
    os.utime(store._path(ctx.run_id), (stamp, stamp))
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    closed = await engine.close_stale_runs_once()
    assert len(closed) == 1
    return engine, closed[0]


class _StubLoop:
    """``resume()`` 替身：只记账（真执行由判据 3 的两进程用例覆盖）。"""

    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    async def resume(self, run_id: str) -> str:
        self.calls.append(run_id)
        return "ok"


# ── 判据 1：另一进程占着锁 ⇒ 本进程落 cross_process_claimed ──


async def test_a_held_lock_makes_the_second_process_skip(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """另一个持有者占着同一 run 的锁 ⇒ ``cross_process_claimed``、零执行、汇总行留痕。"""
    engine, run_id = await _seed_and_sweep(tmp_path)
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_TIMEOUT", 0.2)

    calls: list[str] = []
    scanner = ar.AutoResumeScanner(_config(), engine, lambda: _StubLoop(calls))

    # 「另一个进程」= 同一进程里另开一个 fd 持锁：flock/msvcrt 的锁属于打开文件描述，
    # 同进程另开一次同样会撞（这也是 file_lock 在 goal 域跨 CLI×GUI 互斥能生效的前提）。
    holder_entered = asyncio.Event()
    release = asyncio.Event()

    async def _hold() -> None:
        async with real_file_lock(ar._claim_lock_path(run_id), timeout=5.0):
            holder_entered.set()
            await release.wait()

    holder = asyncio.create_task(_hold())
    try:
        await holder_entered.wait()
        report = await scanner._resume_all([run_id])
    finally:
        release.set()
        await holder
        # 断言前把持锁方放掉：若实现里没有锁，这段会白等 —— 故先记结果再等（见上）。

    assert report.executed == []
    assert [(c.run_id, c.reason) for c in report.skipped] == [(run_id, ar.REASON_CROSS_PROCESS_CLAIMED)]
    assert calls == []  # 一次 resume 都没进
    lines = [r.getMessage() for r in caplog.records if "run_auto_resume mode=resume" in r.getMessage()]
    assert len(lines) == 1
    assert f"{run_id}:{ar.REASON_CROSS_PROCESS_CLAIMED}" in lines[0]


# ── 判据 2：锁内二次确认（另一进程在窗口里写下标记） ──


async def test_the_marker_written_by_another_process_wins_the_race(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """判定通过后被别人抢写标记 ⇒ 锁内重读落 ``already_resumed``，不重复执行。"""
    engine, run_id = await _seed_and_sweep(tmp_path)

    calls: list[str] = []
    scanner = ar.AutoResumeScanner(_config(), engine, lambda: _StubLoop(calls))

    @contextlib.asynccontextmanager
    async def _lose_the_race(path: Path, *, timeout: float = 5.0) -> Any:
        """在抢**这条 run 的**锁之前替「另一个进程」写下标记（真实的窗口：判定已完成、临界区未进入）。

        必须按路径分流：workspace 闸门用的是同一个 ``ar.file_lock``，而它跑在逐 run 判定**之前**
        —— 不分流就会在判定前就写标记，把本用例变成「锁外判据已看见痕迹」（那属另一条判据）。
        """
        if path.name.startswith("auto_resume-"):
            snapshot = await engine.run_store.load(run_id)
            assert snapshot is not None
            snapshot.context.metadata[ar.AUTO_RESUME_METADATA_KEY] = True
            await engine.run_store.save(snapshot)
        async with real_file_lock(path, timeout=timeout):
            yield

    monkeypatch.setattr(ar, "file_lock", _lose_the_race)

    report = await scanner._resume_all([run_id])

    assert report.executed == []
    assert [(c.run_id, c.reason) for c in report.skipped] == [(run_id, ar.REASON_ALREADY_RESUMED)]
    # ``resumable`` 仍留锁外那条（「判定可续」与「最终归属」是两栏不同语义，与 81.2 的
    # ``already_attempted`` 路径同口径）。
    assert [c.run_id for c in report.resumable] == [run_id]
    assert calls == []


# ── 判据 5：被挡下的候选不烧本进程额度（三审 F1） ──


async def _seed_two_and_sweep(tmp_path: Any) -> tuple[EngineContainer, list[str]]:
    """种两条陈旧 running 再一次性收尾（``close_stale_running`` 按 run_id 升序返回）。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    for iteration in (2, 3):
        ctx = _stale_ctx(iteration=iteration)
        await store.start(ctx, prompt="p", system="s")
        await store.checkpoint(
            ctx, prompt="p", system="s", messages=[Message(role=Role.USER, content="hi")], results=[]
        )
        # sweep 的 mtime 粗筛（方案 A）以「mtime ≈ updated_at」为前提：回拨 updated_at 时同步老化 mtime。
        age = (datetime.now() - datetime.fromisoformat(ctx.updated_at)).total_seconds()
        stamp = time.time() - age
        os.utime(store._path(ctx.run_id), (stamp, stamp))
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    closed = await engine.close_stale_runs_once()
    assert len(closed) == 2
    return engine, closed


async def test_a_claimed_run_does_not_burn_the_process_budget(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """第一条被另一进程占住 ⇒ 只落 ``cross_process_claimed``，额度留给第二条真续跑。

    额度若按「占位」计数（旧形态），这条用例会看到 ``[cross_process_claimed, max_per_process]``：
    一条被别进程占住的 run 把本进程唯一的续跑额度白烧掉，且被挡下的候选不回灌 ⇒ 永久丢失
    （E81 三审 F1，epic R1 主场景的确定后果）。
    """
    engine, closed = await _seed_two_and_sweep(tmp_path)
    monkeypatch.setattr(ar, "AUTO_RESUME_LOCK_TIMEOUT", 0.2)
    first, second = closed

    calls: list[str] = []
    scanner = ar.AutoResumeScanner(_config(), engine, lambda: _StubLoop(calls))
    holder_entered = asyncio.Event()
    release = asyncio.Event()

    async def _hold() -> None:
        async with real_file_lock(ar._claim_lock_path(first), timeout=5.0):
            holder_entered.set()
            await release.wait()

    holder = asyncio.create_task(_hold())
    try:
        await holder_entered.wait()
        report = await scanner._resume_all(closed)
    finally:
        release.set()
        await holder

    assert report.executed == [second]
    assert [(c.run_id, c.reason) for c in report.skipped] == [(first, ar.REASON_CROSS_PROCESS_CLAIMED)]
    assert calls == [second]
    assert ar.resumed_run_ids() == frozenset({second})


async def test_a_failing_resume_is_not_reported_as_a_lock_conflict(tmp_path: Any) -> None:
    """``resume()`` 自己抛 ``OSError`` ⇒ ``resume_failed`` + 摘标记 + 加前缀，不记成 ``cross_process_claimed``。

    ``OSError`` 在「抢锁」与「执行」两处都会出现、处置相反，分流靠「锁是否已拿到」。没有本用例时
    把分流写死成 ``cross_process_claimed`` 全仓仍绿（所有失败面替身抛的都是 ``RuntimeError``），
    于是盘上留带标记的坏档、事后人工 ``resume()`` 被误标 ``trigger="auto"``（E81 三审 A-2）。
    """
    engine, run_id = await _seed_and_sweep(tmp_path)

    class _DiskFullLoop:
        async def resume(self, rid: str) -> str:
            raise OSError("disk full (injected)")

    scanner = ar.AutoResumeScanner(_config(), engine, _DiskFullLoop)

    report = await scanner._resume_all([run_id])

    assert report.executed == []
    assert [(c.run_id, c.reason) for c in report.skipped] == [(run_id, ar.REASON_RESUME_FAILED)]
    snapshot = await engine.run_store.load(run_id)
    assert snapshot is not None
    assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata, "失败善后必须摘标记"
    assert (snapshot.error or "").startswith(ar.AUTO_RESUME_ERROR_PREFIX)
    # 真开跑过的失败仍计额度（INV-7 不重试）：与「被拒路径不烧额度」是两件事。
    assert ar.resumed_run_ids() == frozenset({run_id})


# ── 判据 4：锁**按 run** 一文件（粒度决定的机器判据）、落在工作区的数据根 ──


def test_the_claim_lock_is_scoped_per_run(tmp_path: Path) -> None:
    """不同 run 落到不同锁文件：一条慢续跑不该把别的 run 一起挡掉。"""
    first, second = ar._claim_lock_path("run-a"), ar._claim_lock_path("run-b")

    assert first != second
    assert first.parent == second.parent == WorkspacePaths.from_root(Path.cwd()).data_root
    assert "run-a" in first.name


def test_lock_files_follow_the_workspace_data_root_whatever_the_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """锁文件是工作区根的纯函数：落在该工作区的运行态数据根，项目树里一个都不留。

    反证方向：落点若按进程 cwd 算，显式传根的入口与从工作区根启动的入口会算出两个文件
    （键相同、闸门对不上）⇒ 第一条断言转红；落点若还在 ``<root>/.heagent`` ⇒ 第二条转红。
    """
    root = tmp_path / "proj"
    (root / "sub").mkdir(parents=True)
    data_root = WorkspacePaths.from_root(root).data_root

    monkeypatch.chdir(root / "sub")  # 故意不从工作区根启动
    from_subdir = ar.workspace_lock_path(str(root)).resolve()
    # 占位锁（按 run 一文件）同样必须按**工作区根**推导：cwd ≠ 根时若退回 cwd，落点会跑到
    # 另一个数据根（`-proj-sub`），按 run 的跨进程互斥对从子目录启动的进程就失效了。
    claim_from_subdir = ar._claim_lock_path("run-x", str(root)).resolve()
    monkeypatch.chdir(root)

    assert from_subdir == ar.workspace_lock_path(str(root)).resolve(), "同一个工作区根算出了两把闸门锁"
    assert from_subdir.parent == data_root
    assert claim_from_subdir.parent == data_root, "占位锁没跟着工作区根走（cwd 一变就换了一处数据根）"
    assert ar._claim_lock_path("run-x").parent == data_root  # 缺省 = cwd（此处 cwd 就是根）
    assert not (root / ".heagent").exists()


# ── 判据 3：两进程真并发 ⇒ 恰好一次执行 ──

_DRIVER = '''\
"""两进程并发续跑的驱动脚本（由测试写到 tmp 目录后以子进程启动）。"""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import heagent.agent.auto_resume as ar
from heagent.engine.container import EngineContainer
from heagent.engine.store import RunStore

runs_dir, run_id, exec_log, gate, release, out, claim_root, gate_lock = sys.argv[1:9]

# 子进程里才有意义的一项：超时压到 1s（败者快速失败）。
ar.AUTO_RESUME_LOCK_TIMEOUT = 1.0
# 本用例只验**按 run** 的 claim 锁：workspace 闸门给每个进程各自的文件把它隔离掉
# （闸门自身由 test_auto_resume_workspace.py 覆盖）。claim 锁则按**共享**的 claim_root 推导
# ⇒ 两进程算到同一把锁——这正是被测的那把。


def _own_gate_lock(root=None):
    """闸门锁指到本进程自己的文件：闸门由 test_auto_resume_workspace.py 覆盖。"""
    del root  # 忽略参数：不同进程算到不同锁（本用例不测它）
    return Path(gate_lock)


ar.workspace_lock_path = _own_gate_lock


class _GatedLoop:
    """假 ``resume()``：先原子追加执行记录，再卡到 ``release`` 出现（模拟一次真续跑）。"""

    async def resume(self, rid: str) -> str:
        with open(exec_log, "a", encoding="utf-8") as handle:
            handle.write(rid + chr(10))
            handle.flush()
        while not Path(release).exists():
            await asyncio.sleep(0.05)
        return "ok"


async def main() -> None:
    store = RunStore(base_dir=runs_dir)
    engine = EngineContainer(run_store=store, run_stale_idle_hours=6.0)
    config = SimpleNamespace(run_auto_resume_enabled=True, run_auto_resume_mode="resume")
    # claim 锁按 workspace_root 推导 ⇒ 传**共享**的 claim_root，两进程才落到同一把锁上。
    scanner = ar.AutoResumeScanner(config, engine, _GatedLoop, workspace_root=claim_root)

    Path(gate + ".ready").write_text("ready", encoding="utf-8")
    while not Path(gate).exists():
        await asyncio.sleep(0.02)

    task = scanner.submit([run_id])
    report = await task
    Path(out).write_text(
        json.dumps(
            {
                "executed": report.executed,
                "skipped": [[c.run_id, c.reason] for c in report.skipped],
            }
        ),
        encoding="utf-8",
    )


asyncio.run(main())
'''


async def test_two_processes_resume_the_run_exactly_once(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """两个真进程同时抢同一 run：恰好一次 ``resume()``，另一方 ``cross_process_claimed``。"""
    _engine, run_id = await _seed_and_sweep(tmp_path)
    shared_cwd = tmp_path / "ws"
    shared_cwd.mkdir()
    claim_root = tmp_path / "proj-root"  # 两进程共享：claim 锁的推导锚
    driver = tmp_path / "driver.py"
    driver.write_text(_DRIVER, encoding="utf-8")

    exec_log = tmp_path / "executions.log"
    gate = tmp_path / "gate"
    release = tmp_path / "release"
    outs = [tmp_path / "out-1.json", tmp_path / "out-2.json"]
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}

    procs = [
        subprocess.Popen(  # noqa: S603 - 参数固定，无 shell
            [
                sys.executable,
                str(driver),
                str(tmp_path / "runs"),
                run_id,
                str(exec_log),
                str(gate),
                str(release),
                str(out),
                str(claim_root),  # claim 锁的锚：两进程**共享**（被测的就是它）
                str(tmp_path / f"gate-{out.stem}.lock"),  # 闸门锁：每个进程各自一个 ⇒ 不参与
            ],
            cwd=str(shared_cwd),  # 同一 cwd + 同一数据家根（按地址的库与配置同源）
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for out in outs
    ]
    try:
        # 两个子进程都装配完毕再一起放行（否则「同时抢」会退化成串行）。
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if all((gate.parent / f"{gate.name}.ready").exists() for _ in procs):
                break
            await asyncio.sleep(0.02)
        else:  # pragma: no cover - 装配失败时给出可读原因
            raise AssertionError("子进程未在 30s 内就绪")
        (gate.parent / f"{gate.name}.ready").unlink()
        gate.write_text("go", encoding="utf-8")

        # 胜者持锁卡在 release 上；败者 1s 超时。负载下败者可能赶在抢锁前看到赢家已写完
        # resume 标记 ⇒ 原因落 already_resumed——两种都是合法输家终态，不钉死具体原因。
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not exec_log.exists():
            await asyncio.sleep(0.02)
        await asyncio.sleep(1.5)
        release.write_text("done", encoding="utf-8")

        for proc in procs:
            code = await asyncio.to_thread(proc.wait, 30)
            assert code == 0, proc.stderr.read().decode("utf-8", "replace")  # type: ignore[union-attr]

        results = [json.loads(out.read_text(encoding="utf-8")) for out in outs]
        executed = [run_id for result in results for _ in result["executed"]]
        skipped = [tuple(item) for result in results for item in result["skipped"]]

        assert executed == [run_id]  # 恰好一次
        assert [line for line in exec_log.read_text(encoding="utf-8").splitlines() if line] == [run_id]
        assert [rid for rid, _ in skipped] == [run_id]  # 败者恰一条、只针对这条 run
        assert skipped[0][1] in {ar.REASON_CROSS_PROCESS_CLAIMED, ar.REASON_ALREADY_RESUMED}
    finally:
        for proc in procs:
            if proc.poll() is None:  # pragma: no cover - 失败路径兜底，避免留孤儿进程
                proc.kill()
