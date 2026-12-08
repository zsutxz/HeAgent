"""用户取消 ⇒ 快照落 ``metadata["cancelled"]``（A81 的 `cancelled` 半边，2026-12-08 用户裁定）。

背景（这条判据防的是什么）：取消路径**不进** ``on_run_failed``（``CancelledError`` 是
``BaseException``），``finally`` 的 ``persist_and_cache`` 只存会话、不存 run 快照 ⇒ 用户取消后
快照停在 ``RUNNING`` 且没有任何取消痕迹；``close_stale_running`` 6 小时后把它收尾成 ``FAILED``，
自动续跑据此判它可续 —— **用户明确取消过的 run 会被续起来**。

本文件六组判据：

1. 流式与非流式两条入口：用户取消（运行中 ``mark_user_cancelled()`` + ``task.cancel()``）⇒ 快照
   ``metadata["cancelled"]`` 为真，且 ``judge_closed_auto_resume`` 给 ``cancelled``（不是可续）。
2. 对照：**不置意图**的取消（服务关停 / drain / 看门狗超时的形状）⇒ 不写标记，收尾后仍可续。
3. 单元：``record_user_cancel`` 在未置位时一个字都不写。
4. 接线（AST）：GUI ``AgentBridge.cancel``、CLI ``_run_prompt`` 与 ``await_in_foreground`` 的每一处
   取消都在 ``cancel()`` **之前**打了意图；``_run_single`` 经 ``await_in_foreground`` 调用 ``loop.run``。
5. 初始化段：取消 / ``KeyboardInterrupt`` 落在主循环 ``try`` 之前（快照已写出后的 await 或续跑 init）
   仍落标记；无意图不落、快照未写出时不造空快照。
6. 单次入口 ``heagent run``：外层任务被取消（``asyncio.Runner`` 首次 Ctrl+C 的形态）⇒ 经
   ``await_in_foreground`` 先置意图再转交取消、原样上抛并落标记；子任务自行取消不误写。
"""

from __future__ import annotations

import ast
import asyncio
import threading
from pathlib import Path
from typing import Any

import pytest

from heagent.agent.auto_resume import REASON_CANCELLED, judge_closed_auto_resume
from heagent.agent.cancel_runtime import await_in_foreground, record_user_cancel
from heagent.agent.loop import AgentLoop
from heagent.agent.run_lifecycle import AgentState
from heagent.engine import EngineContainer, RunContext, RunStatus
from heagent.engine.hooks import SESSION_START, HookManager
from heagent.engine.store import RunStore
from heagent.providers.base import ProviderMetadata
from heagent.pub.types import ProviderResponse, TokenUsage

pytestmark = pytest.mark.usefixtures("clean_settings")

ROOT = Path(__file__).resolve().parents[1]


# ── 替身 ──


class _GatedProvider:
    """每次调用都挂住直到被取消的 provider：让取消点确定性地落在 provider 调用中。"""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.gate = asyncio.Event()  # 永不放开：本文件里这些 run 只等被取消

    def _response(self) -> ProviderResponse:
        return ProviderResponse(
            content="unreachable",
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="stop",
        )

    async def send(self, messages: Any, *, tools: Any = None) -> ProviderResponse:
        self.entered.set()
        await self.gate.wait()
        return self._response()

    async def stream(self, messages: Any, *, tools: Any = None) -> Any:
        self.entered.set()
        await self.gate.wait()
        yield self._response()

    def get_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(name="stub", model="stub")


def _loop(tmp_path: Path, provider: _GatedProvider) -> AgentLoop:
    """真 ``AgentLoop`` + 指向 tmp 的 ``RunStore``（不碰仓库 ``.heagent/runs``）。"""
    engine = EngineContainer(run_store=RunStore(base_dir=str(tmp_path / "runs")))
    return AgentLoop(provider, max_iterations=3, engine=engine)


def _start(loop: AgentLoop, flow: str) -> asyncio.Task[Any]:
    """起一条立刻会挂住的 run；等到哪个点再动手由调用方决定。"""
    if flow == "stream":

        async def _consume() -> None:
            async for _event in loop.run_stream("hi"):
                pass

        return asyncio.create_task(_consume())
    return asyncio.create_task(loop.run("hi"))


async def _cancel_a_running_run(loop: AgentLoop, provider: _GatedProvider, *, flow: str, mark: bool) -> str:
    """起跑 → 等 provider 被调到 →（按 ``mark`` 打用户意图）→ 取消；返回被取消的 run_id。"""
    task = _start(loop, flow)
    await asyncio.wait_for(provider.entered.wait(), timeout=5)
    # 意图必须在 run 已开跑之后置位：``run()`` / ``run_stream()`` 入口会复位它。
    if mark:
        loop.mark_user_cancelled()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    runs = await loop.engine.run_store.list_runs()
    assert len(runs) == 1, f"expected exactly one run snapshot, got {runs}"
    return runs[0]


async def _mark_failed(store: RunStore, run_id: str) -> Any:
    """模拟 sweep 收尾：把这条快照改判 FAILED（自动续跑只对已收尾快照做判断）。"""
    snapshot = await store.load(run_id)
    assert snapshot is not None
    snapshot.context.mark_terminal(RunStatus.FAILED)
    await store.save(snapshot)
    reloaded = await store.load(run_id)
    assert reloaded is not None
    return reloaded


# ── 1. 两条入口：用户取消落标记 ──


@pytest.mark.parametrize("flow", ["stream", "run"])
async def test_a_user_cancel_lands_in_the_snapshot(tmp_path: Path, flow: str) -> None:
    provider = _GatedProvider()
    loop = _loop(tmp_path, provider)

    run_id = await _cancel_a_running_run(loop, provider, flow=flow, mark=True)

    snapshot = await loop.engine.run_store.load(run_id)
    assert snapshot is not None
    assert snapshot.context.metadata.get("cancelled") is True
    assert snapshot.context.status is RunStatus.RUNNING, "取消路径不写终态（既有口径），只落标记"

    closed = await _mark_failed(loop.engine.run_store, run_id)
    verdict = judge_closed_auto_resume(closed, closed.messages)
    assert verdict.resumable is False
    assert verdict.reason == REASON_CANCELLED


# ── 2. 对照：没有用户意图的取消不写标记 ──


@pytest.mark.parametrize("flow", ["stream", "run"])
async def test_a_shutdown_style_cancel_leaves_no_marker(tmp_path: Path, flow: str) -> None:
    """关停 / drain / 看门狗超时都不置意图 ⇒ 不写标记，收尾后仍按既有口径可续。"""
    provider = _GatedProvider()
    loop = _loop(tmp_path, provider)

    run_id = await _cancel_a_running_run(loop, provider, flow=flow, mark=False)

    snapshot = await loop.engine.run_store.load(run_id)
    assert snapshot is not None
    assert "cancelled" not in (snapshot.context.metadata or {})

    closed = await _mark_failed(loop.engine.run_store, run_id)
    verdict = judge_closed_auto_resume(closed, closed.messages)
    assert verdict.resumable is True, "非用户取消不得被永久排除在自动续跑之外"


# ── 3. 单元：无意图时一个字都不写 ──


async def test_record_user_cancel_is_a_no_op_without_the_intent(tmp_path: Path) -> None:
    loop = _loop(tmp_path, _GatedProvider())
    ctx = RunContext()
    state = AgentState()

    wrote = await record_user_cancel(loop, ctx, prompt="p", system=None, state=state)

    assert wrote is False
    assert (ctx.metadata or {}) == {}
    assert not list((tmp_path / "runs").glob("*.json"))


# ── 4. 接线：每处 cancel() 之前都要有自己的意图置位 ──


def _receiver_name(call: ast.Call) -> str | None:
    """``x.cancel()`` / ``self._task.cancel()`` 的接收者末端名（用于只挑运行任务的取消）。"""
    value = call.func.value  # type: ignore[attr-defined]
    if isinstance(value, ast.Name):
        return value.id
    if isinstance(value, ast.Attribute):
        return value.attr
    return None


def _call_lines(source: str, *, func: str, cancel_receivers: set[str]) -> tuple[list[int], list[int]]:
    """返回 ``(mark_user_cancelled 调用行号, 目标 cancel 调用行号)``。"""
    tree = ast.parse(source)
    node = next(
        child
        for child in ast.walk(tree)
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == func
    )
    marks: list[int] = []
    cancels: list[int] = []
    for child in ast.walk(node):
        if not isinstance(child, ast.Call) or not isinstance(child.func, ast.Attribute):
            continue
        if child.func.attr == "mark_user_cancelled":
            marks.append(child.lineno)
        elif child.func.attr == "cancel" and _receiver_name(child) in cancel_receivers:
            cancels.append(child.lineno)
    return marks, cancels


def _every_cancel_has_its_own_preceding_mark(marks: list[int], cancels: list[int], *, where: str) -> None:
    """每个 cancel 之前都要有一个**尚未被占用**的 mark（一个 mark 不能顶两处取消）。"""
    assert cancels, f"{where}: 没找到目标 cancel 调用，判据失焦"
    pending = sorted(marks)
    for line in sorted(cancels):
        earlier = [mark for mark in pending if mark < line]
        assert earlier, f"{where}: cancel at line {line} 之前没有 mark_user_cancelled()"
        pending.remove(max(earlier))


def test_gui_bridge_marks_the_intent_before_cancelling() -> None:
    source = (ROOT / "src/heagent/gui/bridge.py").read_text(encoding="utf-8")
    marks, cancels = _call_lines(source, func="cancel", cancel_receivers={"_current_task"})
    _every_cancel_has_its_own_preceding_mark(marks, cancels, where="gui/bridge.py::AgentBridge.cancel")


def test_cli_interrupt_and_ctrlc_both_mark_the_intent() -> None:
    """CLI 的两处取消（双 Esc 分支 + finally 里对 Ctrl+C 的补取消）都要先打意图。"""
    source = (ROOT / "src/heagent/cli/interactive.py").read_text(encoding="utf-8")
    marks, cancels = _call_lines(source, func="_run_prompt", cancel_receivers={"run_task"})
    assert len(cancels) == 2, f"CLI 的 run_task 取消点应为 2 处，实际 {cancels}"
    _every_cancel_has_its_own_preceding_mark(marks, cancels, where="cli/interactive.py::_run_prompt")


def test_await_in_foreground_marks_before_cancelling() -> None:
    """前台单次等待辅助 ``await_in_foreground`` 在取消子任务前必须先置取消意图。"""
    source = (ROOT / "src/heagent/agent/cancel_runtime.py").read_text(encoding="utf-8")
    marks, cancels = _call_lines(source, func="await_in_foreground", cancel_receivers={"run_task"})
    _every_cancel_has_its_own_preceding_mark(marks, cancels, where="agent/cancel_runtime.py::await_in_foreground")


def test_single_entry_routes_loop_run_through_foreground_await() -> None:
    """单次入口 ``_run_single`` 必须经 ``await_in_foreground`` 调 ``loop.run``，不得裸 await。"""
    tree = ast.parse((ROOT / "src/heagent/cli/interactive.py").read_text(encoding="utf-8"))
    func = next(
        node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef) and node.name == "_run_single"
    )
    wrapped = [
        call
        for call in ast.walk(func)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "await_in_foreground"
        and any(
            isinstance(arg, ast.Call)
            and isinstance(arg.func, ast.Attribute)
            and arg.func.attr == "run"
            and _receiver_name(arg) == "loop"
            for arg in call.args
        )
    ]
    all_loop_runs = [
        call
        for call in ast.walk(func)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "run"
        and _receiver_name(call) == "loop"
    ]
    assert len(all_loop_runs) == 1 and len(wrapped) == 1, (
        f"_run_single 的 loop.run 应唯一且经 await_in_foreground 包裹: "
        f"total={len(all_loop_runs)}, wrapped={len(wrapped)}"
    )


@pytest.mark.parametrize(
    "relative",
    ["src/heagent/agent/run_lifecycle.py", "src/heagent/agent/stream_runtime.py"],
)
def test_both_cancellation_flavours_record_the_marker(relative: str) -> None:
    """两条运行时（非流式 / 流式）都要在两种取消形态里落标记。

    ``asyncio.CancelledError`` = 协作取消（双 Esc / DELETE / GUI 停止 / 单次入口首次 Ctrl+C /
    drain）；``KeyboardInterrupt`` = 同步直冒的中断（如二次 Ctrl+C 或非 ``asyncio.Runner``
    环境直抛）。漏掉后者就留下「零痕迹的 RUNNING 快照」，6 小时后被 sweep 收尾、随后被自动续跑。
    """
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
    covered: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        for handler in node.handlers:
            name = ast.unparse(handler.type) if handler.type is not None else "<bare>"
            calls = {ast.unparse(call.func) for call in ast.walk(handler) if isinstance(call, ast.Call)}
            for flavour in ("CancelledError", "KeyboardInterrupt"):
                if flavour in name and "record_user_cancel" in calls:
                    covered.add(flavour)
    assert covered == {"CancelledError", "KeyboardInterrupt"}, (
        f"{relative}: 取消分支缺 {sorted({'CancelledError', 'KeyboardInterrupt'} - covered)} 的 record_user_cancel"
    )


# ── 5. 取消落在初始化段（主循环的 try 之前）──


class _BlockingSessionStart(HookManager):
    """``SessionStart`` 挂住，直到被取消或被放行后抛 KI：取消点因此确定落在初始化段。"""

    def __init__(self) -> None:
        super().__init__([])
        self.entered = asyncio.Event()
        self.raise_interrupt = asyncio.Event()

    async def run_session(self, event: str, run_context: RunContext | None = None) -> None:
        if event != SESSION_START:
            return
        self.entered.set()
        await self.raise_interrupt.wait()
        raise KeyboardInterrupt


@pytest.mark.parametrize("flow", ["stream", "run"])
@pytest.mark.parametrize("interrupt", ["cancel", "keyboard"])
async def test_a_user_interrupt_during_init_still_lands_the_marker(tmp_path: Path, flow: str, interrupt: str) -> None:
    """全新运行的 RUNNING 快照在初始化段就已写出（``start_run_record`` 早于 ``SessionStart`` hook），
    用户取消若落在其后的 await 上，走的是 init 自己的 ``except BaseException`` —— 主循环的取消分支
    够不着。不补落标记就留下一份无主、无锁、零痕迹的 RUNNING 快照：下次启动的崩溃恢复扫描会把它续起来。

    证伪方向：init 段不调 ``record_init_cancel`` ⇒ 两种打断形态下标记都缺失（断言转红）。
    """
    provider = _GatedProvider()
    loop = _loop(tmp_path, provider)
    hooks = _BlockingSessionStart()
    loop.engine.hooks = hooks

    if interrupt == "keyboard":
        # KI 若在子任务里抛出，asyncio 会把它重新抛进事件循环（冲垮测试进程）⇒ 在用例自己的协程里直接 await。

        async def _raise_once_entered() -> None:
            await hooks.entered.wait()
            hooks.raise_interrupt.set()

        trigger = asyncio.create_task(_raise_once_entered())
        with pytest.raises(KeyboardInterrupt):
            if flow == "stream":
                async for _event in loop.run_stream("hi"):
                    pass
            else:
                await loop.run("hi")
        await trigger
    else:
        task = _start(loop, flow)
        await asyncio.wait_for(hooks.entered.wait(), timeout=5)
        loop.mark_user_cancelled()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    runs = await loop.engine.run_store.list_runs()
    assert len(runs) == 1, f"前提：初始化段里快照已经写出，实际盘上 {runs}"
    snapshot = await loop.engine.run_store.load(runs[0])
    assert snapshot is not None
    assert snapshot.context.metadata.get("cancelled") is True


@pytest.mark.parametrize("flow", ["stream", "run"])
async def test_a_shutdown_style_cancel_during_init_leaves_no_marker(tmp_path: Path, flow: str) -> None:
    """对照：初始化段的取消若没有用户意图（关停 / drain 的形状）⇒ 不写标记，与主循环分支同口径。"""
    provider = _GatedProvider()
    loop = _loop(tmp_path, provider)
    hooks = _BlockingSessionStart()
    loop.engine.hooks = hooks

    task = _start(loop, flow)
    await asyncio.wait_for(hooks.entered.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    snapshot = await loop.engine.run_store.load((await loop.engine.run_store.list_runs())[0])
    assert snapshot is not None
    assert "cancelled" not in (snapshot.context.metadata or {})


async def test_a_cancel_before_the_snapshot_is_written_creates_no_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """边界：取消早于 ``start_run_record``（系统提示词还在装配）⇒ 盘上本来就没有这条 run 的快照，
    补落标记时不得凭空造一份。"""
    entered, release = threading.Event(), threading.Event()

    def _slow_build(*args: Any, **kwargs: Any) -> str:
        entered.set()
        release.wait(timeout=10)
        return "sys"

    loop = _loop(tmp_path, _GatedProvider())
    monkeypatch.setattr(loop, "_build_system", _slow_build)

    async def _wait_thread_flag() -> None:
        while not entered.is_set():
            await asyncio.sleep(0.01)

    task = asyncio.create_task(loop.run("hi"))
    try:
        await asyncio.wait_for(_wait_thread_flag(), timeout=5)
        loop.mark_user_cancelled()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        release.set()

    assert await loop.engine.run_store.list_runs() == []


async def test_a_user_cancel_during_resume_init_still_lands_the_marker(tmp_path: Path) -> None:
    """续跑的初始化段（取锁 → run_started → SessionStart hook → 首个检查点）同理：用户在 hook 挂起期间
    取消这次续跑，盘上的旧快照必须带上标记，否则它在自动续跑眼里仍是可续候选。"""
    provider = _GatedProvider()
    loop = _loop(tmp_path, provider)
    run_id = await _cancel_a_running_run(loop, provider, flow="run", mark=False)  # 留下一份可续的 RUNNING 快照
    hooks = _BlockingSessionStart()
    loop.engine.hooks = hooks

    task = asyncio.create_task(loop.resume(run_id))
    await asyncio.wait_for(hooks.entered.wait(), timeout=5)
    loop.mark_user_cancelled()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    snapshot = await loop.engine.run_store.load(run_id)
    assert snapshot is not None
    assert snapshot.context.metadata.get("cancelled") is True


# ── 6. 单次入口 heagent run 的 Ctrl+C（外层任务被 asyncio.Runner 取消）──


async def test_single_entry_ctrlc_lands_the_marker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``heagent run`` 在 ``asyncio.Runner`` 下收到首次 Ctrl+C 时，外层主任务直接被取消
    （并不走 ``KeyboardInterrupt``，也无人提前调 ``mark_user_cancelled``）。

    若 ``_run_single`` 直接 ``await loop.run(...)``，asyncio 会把取消直传给运行栈，运行栈的
    ``except CancelledError`` 先于外层任何处理跑完 ⇒ 读不到意图 ⇒ 快照不落标记。
    """
    from heagent.cli import interactive  # noqa: PLC0415

    provider = _GatedProvider()
    loop = _loop(tmp_path, provider)
    monkeypatch.setattr(interactive, "_prepare_engine", lambda **_kw: (loop.engine, None))
    monkeypatch.setattr(interactive, "_build_event_sink", lambda *_a, **_kw: None)
    monkeypatch.setattr(interactive, "_build_loop", lambda *_a, **_kw: (loop, None))
    monkeypatch.setattr(interactive, "show_tool_activity", lambda _loop: None)
    monkeypatch.setattr(interactive, "_print_usage", lambda *_a, **_kw: None)

    task = asyncio.create_task(
        interactive._run_single("hi", provider, None, 3, no_http=True, no_ws=True)  # type: ignore[arg-type]
    )
    await asyncio.wait_for(provider.entered.wait(), timeout=5)
    # 模拟 asyncio.Runner 的 SIGINT 处理器：直接取消主任务，不手动置意图。
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    runs = await loop.engine.run_store.list_runs()
    assert len(runs) == 1, f"expected one run snapshot, got {runs}"
    snapshot = await loop.engine.run_store.load(runs[0])
    assert snapshot is not None
    assert snapshot.context.metadata.get("cancelled") is True

    closed = await _mark_failed(loop.engine.run_store, runs[0])
    verdict = judge_closed_auto_resume(closed, closed.messages)
    assert verdict.resumable is False
    assert verdict.reason == REASON_CANCELLED


async def test_single_entry_ctrlc_during_init_also_lands_the_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """组合验证（缺口 B + C）：单次入口的 Ctrl+C 若落在初始化段（``SessionStart`` hook 挂起中），
    ``await_in_foreground`` 与 ``record_init_cancel`` 联手把标记落进盘上快照。"""
    from heagent.cli import interactive  # noqa: PLC0415

    provider = _GatedProvider()
    loop = _loop(tmp_path, provider)
    hooks = _BlockingSessionStart()
    loop.engine.hooks = hooks
    monkeypatch.setattr(interactive, "_prepare_engine", lambda **_kw: (loop.engine, None))
    monkeypatch.setattr(interactive, "_build_event_sink", lambda *_a, **_kw: None)
    monkeypatch.setattr(interactive, "_build_loop", lambda *_a, **_kw: (loop, None))
    monkeypatch.setattr(interactive, "show_tool_activity", lambda _loop: None)
    monkeypatch.setattr(interactive, "_print_usage", lambda *_a, **_kw: None)

    task = asyncio.create_task(
        interactive._run_single("hi", provider, None, 3, no_http=True, no_ws=True)  # type: ignore[arg-type]
    )
    await asyncio.wait_for(hooks.entered.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    runs = await loop.engine.run_store.list_runs()
    assert len(runs) == 1
    snapshot = await loop.engine.run_store.load(runs[0])
    assert snapshot is not None
    assert snapshot.context.metadata.get("cancelled") is True


async def test_await_in_foreground_preserves_normal_return_and_does_not_mark_inner_cancel(tmp_path: Path) -> None:
    """``await_in_foreground`` 的两面对照：正常完成原样返回值且不置意图；内层子任务自行取消
    （外层未取消）也不误打用户取消意图。"""
    loop = _loop(tmp_path, _GatedProvider())

    async def _quick() -> str:
        return "ok"

    assert await await_in_foreground(loop, _quick()) == "ok"
    assert loop.user_cancel_requested is False

    provider = _GatedProvider()
    inner_loop = _loop(tmp_path, provider)
    inner = asyncio.create_task(inner_loop.run("hi"))
    outer = asyncio.create_task(await_in_foreground(inner_loop, inner))
    await asyncio.wait_for(provider.entered.wait(), timeout=5)
    inner.cancel()
    with pytest.raises(asyncio.CancelledError):
        await outer

    assert inner_loop.user_cancel_requested is False
    runs = await inner_loop.engine.run_store.list_runs()
    assert len(runs) == 1
    snapshot = await inner_loop.engine.run_store.load(runs[0])
    assert snapshot is not None
    assert "cancelled" not in (snapshot.context.metadata or {})
