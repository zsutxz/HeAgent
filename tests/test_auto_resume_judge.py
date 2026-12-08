"""``judge_auto_resume``：可续判定器（纯函数）的组合表与在途证据门。

判据来源：``docs/Goal-5/tickets/epic-80-crash-auto-resume``（R2 / R6 / AD-80-1 / AD-80-4）。

三条口径刻意如此：

- **不判 RUNNING / 闲置 / 心跳**：sweep 收尾当场已写 FAILED 并删心跳（AD-80-1），事后重判必假
  ⇒ 判定器只吃「已收尾快照 + 消息 + 取代者」。
- **在途工具证据默认拒**（AD-80-4）：assistant 带 ``tool_calls`` 且其后缺对应 ``role=tool``
  结果 ⇒ 拒续跑，``reason`` 里带上那个 ``call.id``。
- **取消态判据在本模块只读**（Decision 2026-11-29；写入侧 2026-12-08 补，A81）：
  ``metadata["cancelled"]`` 真值即拒，缺失/假值 = 无取消标记 ⇒ 放行；怪值落「判到取消」侧
  （fail-closed，永不误放）。写入侧住运行栈
  （``agent/cancel_runtime.py::record_user_cancel``，只在**用户**取消时落盘），本模块不做任何写。
"""

from __future__ import annotations

import inspect

import pytest

from heagent.agent.auto_resume import _in_flight_tool_id, judge_auto_resume
from heagent.engine.context import RunContext, RunStatus
from heagent.engine.store import RunSnapshot
from heagent.pub.types import Message, Role, ToolCall


def _snapshot(
    *,
    iteration: int = 3,
    status: RunStatus = RunStatus.FAILED,
    metadata: dict[str, object] | None = None,
    messages: list[Message] | None = None,
) -> RunSnapshot:
    """构造一份「已收尾」快照（默认 FAILED，与 sweep 收尾后的真实形态一致）。"""
    ctx = RunContext(iteration=iteration, metadata=dict(metadata or {}))
    if status is not RunStatus.RUNNING:
        ctx.mark_terminal(status)
        ctx.iteration = iteration  # mark_terminal 传的 iteration=None，这里还原成本例要的轮次
    return RunSnapshot(context=ctx, prompt="p", system="s", messages=list(messages or []))


def _assistant_with_call(call_id: str) -> Message:
    return Message(role=Role.ASSISTANT, content="", tool_calls=[ToolCall(id=call_id, name="file_write", arguments={})])


def _tool_result(call_id: str) -> Message:
    return Message(role=Role.TOOL, content="ok", tool_call_id=call_id)


# ── 三信号组合表 ──


def test_resumable_when_no_in_flight_and_no_veto() -> None:
    """① 可续：无在途证据、无取消标记、无取代 ⇒ 放行且重放起点 = 快照 iteration。"""
    snapshot = _snapshot(iteration=3, messages=[Message(role=Role.USER, content="hi")])

    verdict = judge_auto_resume(snapshot, snapshot.messages, superseded_by=None)

    assert verdict.resumable is True
    assert verdict.in_flight_tool is False
    assert verdict.reason == "ok"
    assert verdict.resumed_from_iteration == snapshot.context.iteration == 3


def test_cancelled_marker_blocks_and_names_itself() -> None:
    """② ``metadata["cancelled"]`` 为真 ⇒ 不可续，且 ``reason`` 点名取消态。"""
    snapshot = _snapshot(metadata={"cancelled": True})

    verdict = judge_auto_resume(snapshot, snapshot.messages, superseded_by=None)

    assert verdict.resumable is False
    assert "cancelled" in verdict.reason


@pytest.mark.parametrize("metadata", [{}, {"cancelled": False}, {"cancelled": 0}, {"cancelled": None}])
def test_missing_or_falsy_cancel_marker_means_no_marker(metadata: dict[str, object]) -> None:
    """③ 缺失/假值 = 无取消标记 ⇒ 放行（写入侧本 goal 不实现，标记天然常缺）。

    「判不到就按不可续」只适用于**有真值但解释不了**的怪值（见下例），不适用于键缺失：
    否则本功能恒不触发，R2 直接死掉。
    """
    verdict = judge_auto_resume(_snapshot(metadata=metadata), [], superseded_by=None)

    assert verdict.resumable is True


@pytest.mark.parametrize("weird", ["false", "no", 1, ["x"]])
def test_unexplainable_truthy_cancel_value_fails_closed(weird: object) -> None:
    """怪值的 fail-closed 侧：解析不了的取消态一律当「判到取消」，宁可漏报。"""
    verdict = judge_auto_resume(_snapshot(metadata={"cancelled": weird}), [], superseded_by=None)

    assert verdict.resumable is False
    assert verdict.reason == "cancelled"


def test_superseded_blocks_and_names_the_successor() -> None:
    """④ ``superseded_by`` 非空 ⇒ 不可续，``reason`` 含取代者 run_id。"""
    verdict = judge_auto_resume(_snapshot(), [], superseded_by="run-newer")

    assert verdict.resumable is False
    assert "superseded_by" in verdict.reason
    assert "run-newer" in verdict.reason


def test_completed_snapshot_stays_not_resumable() -> None:
    """唯一读取的状态是 COMPLETED：续跑只会拿到缓存答案 ⇒ 重判必须仍然拒（幂等另一半）。"""
    verdict = judge_auto_resume(_snapshot(status=RunStatus.COMPLETED), [], superseded_by=None)

    assert verdict.resumable is False
    assert verdict.reason == "already_completed"


def test_running_status_is_not_rejudged() -> None:
    """AD-80-1 反证：快照仍是 RUNNING 也不由判定器否决（三信号判定权归 engine）。"""
    verdict = judge_auto_resume(_snapshot(status=RunStatus.RUNNING), [], superseded_by=None)

    assert verdict.resumable is True


def test_pure_function_is_deterministic_and_clock_free() -> None:
    """⑤ 纯函数性：同一输入两次结果相同；签名无 ``now``、实现不读时钟。"""
    snapshot = _snapshot(messages=[Message(role=Role.USER, content="hi")])

    first = judge_auto_resume(snapshot, snapshot.messages, superseded_by=None)
    second = judge_auto_resume(snapshot, snapshot.messages, superseded_by=None)

    assert first == second
    assert set(inspect.signature(judge_auto_resume).parameters) == {"snapshot", "messages", "superseded_by"}
    source = inspect.getsource(judge_auto_resume) + inspect.getsource(_in_flight_tool_id)
    for clock in ("datetime", "time.", "now("):
        assert clock not in source


# ── 在途证据两例（AD-80-4） ──


def test_in_flight_tool_blocks_and_names_the_call() -> None:
    """assistant 带 tool_calls 且无对应 role=tool 结果 ⇒ 拒续跑 + ``in_flight_tool`` 标记。"""
    messages = [Message(role=Role.USER, content="do it"), _assistant_with_call("call-1")]
    snapshot = _snapshot(messages=messages)

    verdict = judge_auto_resume(snapshot, messages, superseded_by=None)

    assert verdict.resumable is False
    assert verdict.in_flight_tool is True
    assert verdict.reason.startswith("in_flight_tool")
    assert "call-1" in verdict.reason


def test_in_flight_tool_allows_when_result_present() -> None:
    """有对应 role=tool 结果 ⇒ 放行（``in_flight_tool`` 为假）。"""
    messages = [
        Message(role=Role.USER, content="do it"),
        _assistant_with_call("call-1"),
        _tool_result("call-1"),
    ]
    snapshot = _snapshot(messages=messages)

    verdict = judge_auto_resume(snapshot, messages, superseded_by=None)

    assert verdict.resumable is True
    assert verdict.in_flight_tool is False


def test_result_that_precedes_the_call_does_not_pair() -> None:
    """只认「其后」的结果：先到结果、后发调用 ⇒ 仍算在途（顺序敏感）。"""
    messages = [_tool_result("call-1"), _assistant_with_call("call-1")]

    assert _in_flight_tool_id(messages) == "call-1"


def test_in_flight_tool_wins_over_other_vetoes() -> None:
    """多信号同时命中时按风险排序：在途证据排最前（它会真重放不可逆副作用）。"""
    messages = [_assistant_with_call("call-9")]
    snapshot = _snapshot(metadata={"cancelled": True}, messages=messages)

    verdict = judge_auto_resume(snapshot, messages, superseded_by="run-newer")

    assert verdict.reason.startswith("in_flight_tool")
    assert verdict.in_flight_tool is True


def test_partially_paired_multi_call_is_in_flight() -> None:
    """同一 assistant 的多个 call 只有部分配对 ⇒ 未配对的仍在途（拒续跑并点名它）。

    按「assistant 粒度看有没有任一结果」当全配对的实现会在此静默存活：它会放过
    「c-2 已发出、结果从未落盘」的崩溃形状，续跑时重放那个 call。
    """
    messages = [
        Message(
            role=Role.ASSISTANT,
            content="",
            tool_calls=[
                ToolCall(id="c-1", name="file_write", arguments={}),
                ToolCall(id="c-2", name="shell", arguments={}),
            ],
        ),
        _tool_result("c-1"),
    ]

    assert _in_flight_tool_id(messages) == "c-2"
    verdict = judge_auto_resume(_snapshot(messages=messages), messages, superseded_by=None)
    assert verdict.resumable is False
    assert verdict.in_flight_tool is True
    assert "c-2" in verdict.reason
