"""断线恢复的单 run 详情端点（``GET /api/runs/{run_id}``）与 id 空间统一。

三层一起钉住：

- **传输层**：进程内有记录 ⇒ 纯读投影（运行中 / 完成 / 取消三态，不建订阅、不占名额）；
  记录不在 ⇒ 交注入的盘上来源；两者都没有 ⇒ ``unknown_run``。
- **映射层**（``heagent.cli.run_history.load_run_detail``）：先读引擎快照、再退 rollout；
  run_id 拼路径前必须挡住越界；两处都读不出时**不猜**（回 ``None``，端点因此回 404）。
- **id 空间**：HTTP 记录的 run_id 与引擎 run_id **是同一个** —— ack 的 id 直接能查到盘上快照，
  这正是「服务端重启后仍能按手里的 id 拿回答案」的前提（此前是两个 id 空间，ack 的 id 查不到盘）。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("starlette")

import httpx

from heagent.cli.run_history import load_run_detail
from heagent.events.protocol import ASSISTANT_MESSAGE_KIND, RunEvent
from heagent.network.http_protocol import (
    HttpErrorCode,
    RunDetailResponse,
    RunOutcome,
    RunStatus,
)
from heagent.network.http_server import (
    HttpRunService,
    HttpServerConfig,
    _RunRecord,
    RunEventPublisher,
    build_http_app,
)

_VERSION = "9.9.9"


def _service(executor: Any) -> HttpRunService:
    return HttpRunService(HttpServerConfig(port=0), executor)


def _client(run_service: HttpRunService, detail: Any = None) -> httpx.AsyncClient:
    app = build_http_app(
        HttpServerConfig(port=0),
        version=_VERSION,
        run_service=run_service,
        detail=detail,
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8767")


async def _settle(run_service: HttpRunService, run_id: str) -> None:
    """等到该 run 进入终态（流水线里没有可 await 的任务句柄，按状态轮询最稳）。"""
    for _ in range(200):
        record = run_service.run(run_id)
        if record is not None and record.is_terminal:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("run did not reach a terminal status")


# ── 传输层：进程内记录 ──────────────────────────────────────────────


async def test_a_running_record_is_reported_without_an_answer() -> None:
    """运行中：状态如实是 ``running``、答案为空——不把「还没生成完」伪装成空结果。"""
    gate = asyncio.Event()

    async def executor(prompt: str, publisher: Any) -> RunOutcome:
        await gate.wait()
        return RunOutcome(answer="late answer")

    service = _service(executor)
    record = await service.start_run("hi")
    detail = service.run_detail(record.run_id)

    assert detail is not None
    assert detail.status is RunStatus.RUNNING
    assert detail.answer == ""
    assert detail.live is True

    gate.set()
    await _settle(service, record.run_id)


async def test_a_completed_record_carries_the_final_answer() -> None:
    """完成：答案与 ``done`` 事件同源（``RunOutcome.answer``）且是同一截断口径。"""

    async def executor(prompt: str, publisher: Any) -> RunOutcome:
        return RunOutcome(answer="the answer")

    service = _service(executor)
    record = await service.start_run("hi")
    await _settle(service, record.run_id)

    detail = service.run_detail(record.run_id)
    assert detail is not None
    assert detail.status is RunStatus.COMPLETED
    assert detail.answer == "the answer"
    assert detail.error == ""
    assert detail.live is True


async def test_a_cancelled_record_reports_the_terminal_reason() -> None:
    """取消：原因取自终态事件（``error_message`` 只有 failed 路径才写，取消靠事件文案）。"""
    gate = asyncio.Event()

    async def executor(prompt: str, publisher: Any) -> RunOutcome:
        await gate.wait()
        return RunOutcome(answer="never")

    service = _service(executor)
    record = await service.start_run("hi")
    await service.cancel_run(record.run_id)

    detail = service.run_detail(record.run_id)
    assert detail is not None
    assert detail.status is RunStatus.CANCELLED
    assert detail.answer == ""
    assert detail.error == "run cancelled"


async def test_an_unknown_run_is_a_404_without_a_disk_source() -> None:
    """没有记录也没有盘上来源 ⇒ ``unknown_run``（与 SSE 订阅同一码，客户端只需处理一套）。"""
    async with _client(_service(_never)) as client:
        response = await client.get("/api/runs/nope")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == HttpErrorCode.UNKNOWN_RUN


async def test_the_disk_source_fills_in_after_the_record_is_gone() -> None:
    """记录不在（重启 / 淘汰）⇒ 交注入的盘上来源，``live=False`` 标出来源。"""
    calls: list[str] = []

    def source(run_id: str) -> RunDetailResponse | None:
        calls.append(run_id)
        return RunDetailResponse(run_id=run_id, status=RunStatus.COMPLETED, answer="from disk", live=False)

    async with _client(_service(_never), detail=source) as client:
        response = await client.get("/api/runs/gone-1")

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "from disk"
    assert body["live"] is False
    assert calls == ["gone-1"]


async def test_the_disk_source_is_not_consulted_while_the_record_lives() -> None:
    """记录在 ⇒ 只读内存，**不**去读盘（少一次 I/O，也避免盘上旧快照盖掉实时状态）。"""
    calls: list[str] = []

    def source(run_id: str) -> RunDetailResponse | None:
        calls.append(run_id)
        return RunDetailResponse(run_id=run_id, status=RunStatus.FAILED, live=False)

    async def executor(prompt: str, publisher: Any) -> RunOutcome:
        return RunOutcome(answer="live answer")

    service = _service(executor)
    record = await service.start_run("hi")
    await _settle(service, record.run_id)

    async with _client(service, detail=source) as client:
        response = await client.get(f"/api/runs/{record.run_id}")

    assert response.status_code == 200
    assert response.json()["answer"] == "live answer"
    assert calls == []


async def test_run_detail_does_not_create_a_subscriber() -> None:
    """纯读：连续取详情不占 SSE 订阅名额（否则重连风暴会耗尽 16 个订阅槽）。"""
    gate = asyncio.Event()

    async def executor(prompt: str, publisher: Any) -> RunOutcome:
        await gate.wait()
        return RunOutcome(answer="x")

    service = _service(executor)
    record = await service.start_run("hi")
    for _ in range(20):
        service.run_detail(record.run_id)

    assert service.subscriber_count(record) == 0
    gate.set()
    await _settle(service, record.run_id)


async def _never(prompt: str, publisher: Any) -> RunOutcome:  # pragma: no cover - 详情路径不跑 run
    raise AssertionError("run detail must not start a run")


# ── 映射层：盘上快照 / rollout ─────────────────────────────────────


def _runs_root(root: Path) -> Path:
    """runs 的 canonical 落点（data_root/runs）：写读必须同源，别在测试里手拼旧路径。"""
    from heagent.pub.workspace import WorkspacePaths

    return WorkspacePaths.from_root(root).runs


def _write_snapshot(
    root: Path, run_id: str, *, status: str, answer: str | None = None, error: str | None = None
) -> Path:
    """按 ``RunStore`` 的落盘形态写一份快照（字段与 ``RunSnapshot`` 一致）。"""
    path = _runs_root(root) / f"{run_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "context": {"run_id": run_id, "status": status},
        "prompt": "hi",
        "final_answer": answer,
        "error": error,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_rollout(root: Path, run_id: str, events: list[RunEvent]) -> Path:
    path = _runs_root(root) / run_id / "rollout.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{event.to_jsonl()}\n" for event in events), encoding="utf-8")
    return path


def test_a_completed_snapshot_is_read_from_disk(tmp_path: Path) -> None:
    """快照优先：状态与终态答案都来自引擎落盘，``live=False``。"""
    _write_snapshot(tmp_path, "run-a", status="completed", answer="disk answer")

    detail = load_run_detail(tmp_path, "run-a")
    assert detail is not None
    assert detail.status is RunStatus.COMPLETED
    assert detail.answer == "disk answer"
    assert detail.live is False


def test_a_failed_snapshot_keeps_its_error_and_no_answer(tmp_path: Path) -> None:
    """失败：答案字段留空、原因照回——两种终态不混成一个字段。"""
    _write_snapshot(tmp_path, "run-b", status="failed", error="provider exploded")

    detail = load_run_detail(tmp_path, "run-b")
    assert detail is not None
    assert detail.status is RunStatus.FAILED
    assert detail.answer == ""
    assert detail.error == "provider exploded"


def test_a_disk_error_never_carries_a_host_path(tmp_path: Path) -> None:
    """盘上回填与内存径同一脱敏出口：快照里存的 ``str(exc)`` 原文带着宿主绝对路径，到不了客户端。"""
    _write_snapshot(tmp_path, "run-leak", status="failed", error=f"open failed: {tmp_path / 'secret' / 'key.txt'}")

    detail = load_run_detail(tmp_path, "run-leak")
    assert detail is not None
    assert detail.error == "open failed: <path>", detail.error
    assert str(tmp_path) not in detail.error


def test_the_rollout_error_fallback_is_sanitized_too(tmp_path: Path) -> None:
    """快照把 error 写空、原因取自 rollout 时同样过脱敏——回退路径不是绕过出口的后门。"""
    _write_snapshot(tmp_path, "run-leak-2", status="failed", error=None)
    _write_rollout(
        tmp_path,
        "run-leak-2",
        [RunEvent(kind="run_failed", run_id="run-leak-2", details={"error": f"EACCES reading {tmp_path / 'a.log'}"})],
    )

    detail = load_run_detail(tmp_path, "run-leak-2")
    assert detail is not None
    assert detail.error == "EACCES reading <path>", detail.error


def test_a_rollout_only_failure_does_not_leak_a_host_path(tmp_path: Path) -> None:
    """快照已被清掉、只剩 rollout 时，失败原因同样掩码绝对路径。"""
    _write_rollout(
        tmp_path,
        "run-leak-3",
        [RunEvent(kind="run_failed", run_id="run-leak-3", details={"error": f"boom at {tmp_path / 'x'}"})],
    )

    detail = load_run_detail(tmp_path, "run-leak-3")
    assert detail is not None
    assert detail.status is RunStatus.FAILED
    assert detail.error == "boom at <path>", detail.error


def test_a_running_snapshot_is_not_dressed_up_as_finished(tmp_path: Path) -> None:
    """盘上仍是 ``running``（进程崩溃留下的陈旧快照）⇒ 如实报 running，不猜终态。"""
    _write_snapshot(tmp_path, "run-c", status="running")

    detail = load_run_detail(tmp_path, "run-c")
    assert detail is not None
    assert detail.status is RunStatus.RUNNING
    assert detail.answer == ""


def test_the_rollout_is_the_fallback_when_the_snapshot_is_gone(tmp_path: Path) -> None:
    """快照被保留期清掉、rollout 还在 ⇒ 答案来自 ``assistant_message``。"""
    _write_rollout(
        tmp_path,
        "run-d",
        [
            RunEvent(kind=ASSISTANT_MESSAGE_KIND, run_id="run-d", details={"content": "rollout answer"}),
        ],
    )

    detail = load_run_detail(tmp_path, "run-d")
    assert detail is not None
    assert detail.status is RunStatus.COMPLETED
    assert detail.answer == "rollout answer"
    assert detail.live is False


def test_a_crashed_rollout_reports_cancelled_without_borrowing_the_replay_note(tmp_path: Path) -> None:
    """快照没了、rollout 没有终态（崩溃）⇒ ``cancelled``；合成行的回放说明不是 run 的失败原因，``error`` 留空。"""
    _write_rollout(
        tmp_path,
        "run-crashed",
        [RunEvent(kind="tool_call_started", run_id="run-crashed", tool="shell", target="x")],
    )

    detail = load_run_detail(tmp_path, "run-crashed")
    assert detail is not None
    assert detail.status is RunStatus.CANCELLED
    assert detail.error == ""


def test_an_unsafe_run_id_never_reaches_the_filesystem(tmp_path: Path) -> None:
    """run_id 会拼进路径：越界 / 非法字符一律 ``None``（不给「另一条读路径忘了校验」留口子）。"""
    for bad in ("../etc/passwd", "a/b", "", ".hidden"):
        assert load_run_detail(tmp_path, bad) is None


def test_neither_snapshot_nor_rollout_means_unknown(tmp_path: Path) -> None:
    """两处都没有 ⇒ ``None``（端点回 404）：不按 prompt / 时间戳猜「看起来像的那条」。"""
    assert load_run_detail(tmp_path, "never-existed") is None


def test_a_symlinked_snapshot_pointing_outside_is_refused(tmp_path: Path) -> None:
    """``is_relative_to`` 守卫的独立判据：``_RUN_ID_PATTERN`` 挡不住「runs/ 里放一条指向外部真文件的软链」。

    没有这一例时，删掉 ``is_relative_to`` 仍全绿（实测：注入删除后 18 passed）—— 因为非法 id 早在正则那步
    就被拒了，守卫本身没有牙。软链把「id 合法但解析后越界」这条路径造出来：真读到外部文件就会返回
    ``status=completed``，而不是 ``None``。
    """
    outside = tmp_path / "outside-runs" / "linked.json"
    outside.parent.mkdir(parents=True)
    outside.write_text(
        json.dumps(
            {
                "context": {"run_id": "linked", "status": "completed"},
                "prompt": "from outside",
                "final_answer": "leaked",
            }
        ),
        encoding="utf-8",
    )
    runs = _runs_root(tmp_path)
    runs.mkdir(parents=True)
    try:
        (runs / "linked.json").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation not permitted on this platform")

    assert load_run_detail(tmp_path, "linked") is None


# ── id 空间：HTTP 记录 id == 引擎 run id ───────────────────────────


async def test_the_engine_adopts_the_pinned_run_id(tmp_path: Path) -> None:
    """钉住 id 的引擎会按同一个 id 落快照 —— 这是「重启后按 ack 的 id 能查到盘」的前提。"""
    from heagent.agent.loop import AgentLoop
    from heagent.engine import EngineContainer
    from heagent.engine.store import RunStore
    from heagent.providers.base import ProviderMetadata
    from heagent.pub.types import ProviderResponse, TokenUsage

    class _OneShot:
        async def send(self, messages: Any, *, tools: Any = None) -> ProviderResponse:
            return ProviderResponse(
                content="done",
                usage=TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=1),
                model="stub",
                finish_reason="stop",
            )

        async def stream(self, messages: Any, *, tools: Any = None) -> Any:
            yield await self.send(messages)

        def get_metadata(self) -> ProviderMetadata:
            return ProviderMetadata(name="stub", model="stub")

    runs = tmp_path / "runs"
    engine = EngineContainer(run_store=RunStore(base_dir=str(runs)))
    context = engine.create_run_context(run_id="pinned-run-id")
    loop = AgentLoop(_OneShot(), max_iterations=2, engine=engine, run_context=context)

    await loop.run("hi")

    assert context.run_id == "pinned-run-id"
    assert (runs / "pinned-run-id.json").is_file()


def test_create_run_context_keeps_generating_ids_when_not_pinned() -> None:
    """不传 ``run_id`` ⇒ 行为逐字不变（引擎自己生成 uuid4 十六进制）。"""
    from heagent.engine import EngineContainer

    engine = EngineContainer()
    generated = engine.create_run_context().run_id
    assert len(generated) == 32
    assert engine.create_run_context().run_id != generated


def test_new_loop_hands_a_pinned_context_to_build_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """``new_loop(run_id)`` 用**本 handler 的 engine** 造上下文（沙箱授权 / 围栏根同源）再交给装配。"""
    from types import SimpleNamespace

    from heagent.cli.http_console import HttpAgentHandler
    from heagent.engine import EngineContainer

    captured: dict[str, Any] = {}

    def fake_build_loop(settings: Any, provider: Any, max_iterations: Any, soul_path: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)
        captured["settings"] = settings
        return object(), None

    monkeypatch.setattr("heagent.cli.composition._build_loop", fake_build_loop)
    handler = object.__new__(HttpAgentHandler)  # 不建真运行时：只验「把哪个上下文交下去」
    handler.settings = SimpleNamespace(max_iterations=3)  # type: ignore[attr-defined]
    handler.provider = None  # type: ignore[attr-defined]
    handler.max_iterations = None  # type: ignore[attr-defined]
    handler.session_store = None  # type: ignore[attr-defined]
    handler.engine = EngineContainer()  # type: ignore[attr-defined]
    handler.sandbox_backend = None  # type: ignore[attr-defined]
    handler.skills = None  # type: ignore[attr-defined]
    handler.facts = None  # type: ignore[attr-defined]
    handler.profile = None  # type: ignore[attr-defined]
    handler.soul = None  # type: ignore[attr-defined]

    handler.new_loop(run_id="pinned-1")

    context = captured["run_context"]
    assert context.run_id == "pinned-1"
    assert context.workspace_root  # 由 engine 签的围栏根，不是空值

    captured.clear()
    handler.new_loop()
    assert captured["run_context"] is None  # 不传 id ⇒ 不预置（CLI / GUI / 子 Agent 的既有语义）


def test_build_loop_hands_the_preset_context_to_the_main_loop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """装配层逐字转发：主 loop 拿到预置上下文（cron loop 不接），不自行另造一个。"""
    from heagent.cli.composition import _build_loop
    from heagent.engine import EngineContainer

    recorded: list[Any] = []

    class _Recorder:
        def __init__(self, provider: Any, **kwargs: Any) -> None:
            recorded.append(kwargs.get("run_context"))

    monkeypatch.setattr("heagent.cli.composition.AgentLoop", _Recorder)
    engine = EngineContainer(workspace_root=str(tmp_path))
    context = engine.create_run_context(run_id="forwarded-1")

    _build_loop(  # type: ignore[arg-type]
        _settings_stub(), None, 2, None, engine=engine, enable_cron=False, run_context=context
    )

    assert recorded == [context]


def _settings_stub() -> Any:
    """``_build_loop`` 在本用例只走到装配（AgentLoop 被替身接管），故只需最省的一层配置。"""
    from heagent.config import Settings

    return Settings(events_rollout_enabled=False)


async def test_the_http_handler_pins_the_loop_to_the_record_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """``HttpAgentHandler.__call__`` 把 publisher 的 id（= ack 的 ``run_id``）交给 ``new_loop``，
    并把 loop 的 ``mark_user_cancelled`` 交给 publisher。"""
    from heagent.cli.http_console import HttpAgentHandler
    from heagent.pub.types import StreamEvent

    seen: list[str | None] = []

    class _FakeLoop:
        last_model = "stub"
        last_usage = None
        provider = None

        def mark_user_cancelled(self) -> None: ...

        async def run_stream(self, prompt: str, *, system: Any = None, session_id: Any = None) -> Any:
            yield StreamEvent(type="done", final_answer="ok")

    loops: list[_FakeLoop] = []

    def fake_new_loop(self: Any, run_id: str | None = None) -> Any:
        loop = _FakeLoop()
        seen.append(run_id)
        loops.append(loop)
        return loop

    monkeypatch.setattr(HttpAgentHandler, "new_loop", fake_new_loop)
    handler = object.__new__(HttpAgentHandler)  # 不建真运行时：本用例只验「把哪个 id 交下去」
    handler.system = None  # type: ignore[attr-defined]
    handler._sink = None  # type: ignore[attr-defined]  # 补发在 rollout 关闭（无 sink）下必须零副作用
    handler.session_store = None  # type: ignore[attr-defined]  # A1 起缺省径必读它；store=None ⇒ 缺省径不解析
    record = _RunRecord("record-id-1", "hi", buffer_size=8)

    outcome = await handler("hi", RunEventPublisher(record))

    assert seen == ["record-id-1"]
    assert outcome.answer == "ok"
    # A81 接线：handler 起跑后把 loop 的取消入口交给 publisher，服务层在用户取消之前调用它。
    assert record.on_user_cancel == loops[0].mark_user_cancelled


async def test_run_detail_takes_no_inflight_slot_and_reports_running_over_http() -> None:
    """Done when 的两条合并判据：在途 run 仍在跑时详情端点照常 200（``running`` + ``live=true`` + 空答案），
    且这条 GET **不占名额** —— 名额用满之前仍能再提交一条。

    名额设 2：第一条在途占 1；若 GET 自己吃掉一枚，第二次提交就会撞 ``run_conflict``。此前该条款没有任何用例
    （``grep in_flight`` 在本文件零命中），把详情路径改成经 ``start_run`` 记账时全仓不会转红。
    """
    gate = asyncio.Event()

    async def executor(prompt: str, publisher: Any) -> RunOutcome:
        await gate.wait()
        return RunOutcome(answer="slow")

    service = HttpRunService(HttpServerConfig(port=0, max_inflight_runs=2), executor)
    first = await service.start_run("first")
    try:
        async with _client(service) as client:
            detail = await client.get(f"/api/runs/{first.run_id}")
            assert detail.status_code == 200
            body = detail.json()
            assert body["status"] == RunStatus.RUNNING.value
            assert body["live"] is True
            assert body["answer"] == ""

            second = await client.post("/api/runs", json={"prompt": "second"})
            assert second.status_code == 201, second.text  # 提交成功（若 GET 吃掉一枚名额这里会是 409）
    finally:
        gate.set()
        await _settle(service, first.run_id)


def test_a_symlinked_rollout_dir_pointing_outside_is_refused(tmp_path: Path) -> None:
    """第二级读侧（rollout）的 ``is_relative_to`` 也有自己的判据：``runs/<id>`` 是指向工作区外的软链时回 ``None``。

    与快照那条软链例同源：``_RUN_ID_PATTERN`` 挡住的是 id 本身，挡不住「目录/文件被换成软链」。
    """
    outside = tmp_path / "outside-rollout"
    outside.mkdir(parents=True)
    leak = RunEvent(kind=ASSISTANT_MESSAGE_KIND, run_id="linked-rollout", details={"content": "leaked"})
    (outside / "rollout.jsonl").write_text(f"{leak.to_jsonl()}\n", encoding="utf-8")

    runs = _runs_root(tmp_path)
    runs.mkdir(parents=True)
    try:
        (runs / "linked-rollout").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation not permitted on this platform")

    assert load_run_detail(tmp_path, "linked-rollout") is None


def test_a_long_completed_rollout_falls_back_without_a_snapshot(tmp_path: Path) -> None:
    """快照缺失且 rollout 超长：详情回退仍应拿到真实终态答案——不能因截断吃掉终态行就谎报 cancelled。"""
    events = [
        RunEvent(kind="tool_call_started", run_id="run-long", tool="shell", target=f"step-{i}") for i in range(1, 2001)
    ]
    events.append(RunEvent(kind=ASSISTANT_MESSAGE_KIND, run_id="run-long", details={"content": "tail-answer"}))
    _write_rollout(tmp_path, "run-long", events)

    detail = load_run_detail(tmp_path, "run-long")

    assert detail is not None
    assert detail.status is RunStatus.COMPLETED
    assert detail.answer == "tail-answer"
    assert detail.live is False


def test_a_failed_snapshot_with_no_error_falls_back_to_the_rollout(tmp_path: Path) -> None:
    """失败快照缺 ``error`` 字段：回退到 rollout 的终态事件补原因，而不是把空串当结果交出去。"""
    _write_snapshot(tmp_path, "run-e", status="failed", error=None)
    _write_rollout(tmp_path, "run-e", [RunEvent(kind="run_failed", run_id="run-e", details={"error": "gate refused"})])

    detail = load_run_detail(tmp_path, "run-e")

    assert detail is not None
    assert detail.status is RunStatus.FAILED
    assert "gate refused" in detail.error


def test_a_completed_snapshot_wins_over_a_present_rollout(tmp_path: Path) -> None:
    """行为钉（当前已绿）：快照与 rollout 并存 ⇒ 快照优先——completed 快照的答案不被 rollout 篡改。"""
    _write_snapshot(tmp_path, "run-f", status="completed", answer="snapshot answer")
    _write_rollout(tmp_path, "run-f", [RunEvent(kind="run_failed", run_id="run-f", details={"error": "later failure"})])

    detail = load_run_detail(tmp_path, "run-f")

    assert detail is not None
    assert detail.status is RunStatus.COMPLETED
    assert detail.answer == "snapshot answer"
    assert detail.error == ""


def test_a_failed_snapshot_without_error_or_rollout_leaves_error_empty(tmp_path: Path) -> None:
    """行为钉（当前已绿）：失败快照缺 ``error`` 且 rollout 也不在 ⇒ ``error`` 留空，不编造原因。"""
    _write_snapshot(tmp_path, "run-g", status="failed", error=None)

    detail = load_run_detail(tmp_path, "run-g")

    assert detail is not None
    assert detail.status is RunStatus.FAILED
    assert detail.error == ""


def test_run_detail_source_searches_extra_roots_after_the_main_root(tmp_path: Path) -> None:
    """多根详情源：主根未命中才依次试 ``extra_roots``（先命中先赢）；主根永远先赢；单根与空表行为保持。"""
    from heagent.cli.run_history import run_detail_source

    other = tmp_path / "other-workspace"
    other.mkdir()
    _write_snapshot(other, "only-other", status="completed", answer="other answer")
    _write_snapshot(tmp_path, "only-main", status="completed", answer="main answer")
    _write_snapshot(tmp_path, "both-roots", status="completed", answer="main wins")
    _write_snapshot(other, "both-roots", status="completed", answer="other loses")

    source = run_detail_source(tmp_path, extra_roots=lambda: [other])

    main_hit = source("only-main")
    assert main_hit is not None and main_hit.answer == "main answer"
    extra_hit = source("only-other")
    assert extra_hit is not None and extra_hit.answer == "other answer"
    both_hit = source("both-roots")
    assert both_hit is not None and both_hit.answer == "main wins"
    assert source("../escape") is None  # 不安全 id：extra roots 在场也回 None
    assert source("never-existed") is None

    plain = run_detail_source(tmp_path, extra_roots=None)
    plain_hit = plain("only-main")
    assert plain_hit is not None and plain_hit.answer == "main answer"
    assert plain("only-other") is None  # 无 extra roots ⇒ 跨根不可见（单根行为保持）

    empty = run_detail_source(tmp_path, extra_roots=list)
    assert empty("only-other") is None
