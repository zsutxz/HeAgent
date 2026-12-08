"""用户取消 ⇒ 快照落 ``metadata["cancelled"]``（A81 的 `cancelled` 半边，2026-12-08 用户裁定）。

背景（这条判据防的是什么）：取消路径**不进** ``on_run_failed``（``CancelledError`` 是
``BaseException``），``finally`` 的 ``persist_and_cache`` 只存会话、不存 run 快照 ⇒ 用户取消后
快照停在 ``RUNNING`` 且没有任何取消痕迹；``close_stale_running`` 6 小时后把它收尾成 ``FAILED``，
自动续跑据此判它可续 —— **用户明确取消过的 run 会被续起来**。

本文件四组判据：

1. 流式与非流式两条入口：用户取消（运行中 ``mark_user_cancelled()`` + ``task.cancel()``）⇒ 快照
   ``metadata["cancelled"]`` 为真，且 ``judge_closed_auto_resume`` 给 ``cancelled``（不是可续）。
2. 对照：**不置意图**的取消（服务关停 / drain / 看门狗超时的形状）⇒ 不写标记，收尾后仍可续。
3. 单元：``record_user_cancel`` 在未置位时一个字都不写。
4. 接线（AST）：GUI ``AgentBridge.cancel`` 与 CLI ``_run_prompt`` 的每一处 ``run_task.cancel()``
   都在取消**之前**打了意图——漏一处就等于那类取消永远写不进标记。
"""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from typing import Any

import pytest

from heagent.agent.auto_resume import REASON_CANCELLED, judge_closed_auto_resume
from heagent.agent.cancel_runtime import record_user_cancel
from heagent.agent.loop import AgentLoop
from heagent.agent.run_lifecycle import AgentState
from heagent.engine import EngineContainer, RunContext, RunStatus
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


async def _cancel_a_running_run(loop: AgentLoop, provider: _GatedProvider, *, flow: str, mark: bool) -> str:
    """起跑 → 等 provider 被调到 →（按 ``mark`` 打用户意图）→ 取消；返回被取消的 run_id。"""
    if flow == "stream":

        async def _consume() -> None:
            async for _event in loop.run_stream("hi"):
                pass

        task = asyncio.create_task(_consume())
    else:
        task = asyncio.create_task(loop.run("hi"))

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


@pytest.mark.parametrize(
    "relative",
    ["src/heagent/agent/run_lifecycle.py", "src/heagent/agent/stream_runtime.py"],
)
def test_both_cancellation_flavours_record_the_marker(relative: str) -> None:
    """两条运行时（非流式 / 流式）都要在两种取消形态里落标记。

    ``asyncio.CancelledError`` = 协作取消（双 Esc / DELETE / GUI 停止 / drain）；``KeyboardInterrupt``
    = ``Ctrl+C`` 直接冒到 await 点（单次入口 ``heagent run`` 最常见）。漏掉后者就留下「零痕迹的
    RUNNING 快照」，6 小时后被 sweep 收尾、随后被自动续跑。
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
