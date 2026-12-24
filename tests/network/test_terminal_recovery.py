"""E94 — 项目运行淘汰、重建服务后的只读 HTTP 详情。"""

from __future__ import annotations

import asyncio
import json
import multiprocessing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from heagent.agent.loop import AgentLoop
from heagent.cli.http import _registered_project_roots
from heagent.cli.run_history import load_run_detail, load_run_history, record_run_timeout, run_detail_source
from heagent.engine.store import RunStore
from heagent.events.protocol import RunEvent
from heagent.network.http_server import HttpRunService, HttpServerConfig
from heagent.pub.persist import file_lock
from heagent.pub.types import ToolCall
from heagent.pub.workspace import WorkspacePaths
from tests.network.test_g7_run_routing import _SlowA, _submit, live  # noqa: F401
from tests.network.test_multi_project_live import _LiveStack, _isolate, _recv, _start, _wait_terminal  # noqa: F401
from tests.network.test_run_detail_endpoint import _client, _never, _service, _write_rollout, _write_snapshot

websockets = pytest.importorskip("websockets")


def _stall_tool(provider: _SlowA, monkeypatch: pytest.MonkeyPatch) -> None:
    async def stream(messages: Any, *, tools: Any = None) -> Any:
        response = await provider.send(messages, tools=tools)
        if provider.prompts[-1] != "task-A":
            yield response
            return
        yield response.model_copy(update={"content": "A-start|", "finish_reason": ""})
        call = ToolCall(id="held", name="shell", arguments={"command": "echo held"})
        yield response.model_copy(update={"content": "", "tool_calls": [call], "finish_reason": "tool_calls"})

    async def blocked(*args: Any, **kwargs: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(provider, "stream", stream)
    monkeypatch.setattr(AgentLoop, "_execute_tools", blocked)


def _files(root: Path) -> dict[Path, tuple[int, bytes]]:
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.glob("*/.heagent/runs/**/*") if p.is_file()}


@pytest.mark.parametrize(
    ("mode", "status", "message"),
    [
        ("cancel", "cancelled", "run cancelled"),
        ("request_timeout", "timed_out", "run exceeded the configured time limit (1s)"),
        ("idle_timeout", "timed_out", "run stalled: no activity for 1s"),
        ("tool_inflight_timeout", "timed_out", "run stalled: a tool has been in flight for over 1s"),
        ("shutdown", "running", ""),
    ],
)
async def test_project_recovery(
    live: tuple[_LiveStack, _SlowA, str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    status: str,
    message: str,
) -> None:
    stack, provider, a, b = live
    service = stack.service
    object.__setattr__(service.config, "run_history_size", 1)
    if mode.endswith("timeout"):
        object.__setattr__(service.config, mode, 1.0)
    if mode == "tool_inflight_timeout":
        _stall_tool(provider, monkeypatch)
    async with websockets.connect(stack.uri("/api/runs/ws")) as client:
        rid = await _submit(client, a, "task-A")
        async with websockets.connect(stack.uri(f"/api/runs/{rid}/ws")) as sub:
            assert (await _recv(sub))["event"]["text"] == "A-start|"
            if mode == "cancel":
                await service.cancel_run(rid)
            elif mode == "shutdown":
                await service.close()
                service.reopen()
            elif mode == "tool_inflight_timeout":
                assert (await _recv(sub))["event"]["kind"] == "tool_call"
            record = await _wait_terminal(service, rid)
            assert record.project_id == a and record.session_id
            if mode != "shutdown":
                detail = service.run_detail(rid)
                assert detail and (detail.status, detail.error) == (status, message)
        other = await _submit(client, b, "task-B")
        replacement = await _wait_terminal(service, other)
        assert replacement.project_id == b and replacement.status == "completed"
    assert service.run(rid) is None
    root = tmp_path / "A"
    snapshot = WorkspacePaths.from_root(root).runs / f"{rid}.json"
    context = json.loads(snapshot.read_bytes())["context"]
    assert context["workspace_root"] == str(root) and context["run_id"] == rid
    assert context["status"] == "running"
    assert (context["metadata"].get("cancelled") is True) == (mode == "cancel")
    assert load_run_detail(tmp_path / "B", rid) is None
    before = _files(tmp_path)
    assert snapshot in before
    calls = provider.prompts.copy()

    async def check(instance: _LiveStack) -> None:
        source = run_detail_source(tmp_path / "launch", _registered_project_roots(instance.console))
        runs = instance.service.list_runs()
        async with _client(instance.service, source) as http:
            for _ in range(2):
                response = await http.get(f"/api/runs/{rid}")
                assert response.status_code == 200
                body = response.json()
                assert body["run_id"] == rid and body["live"] is False
                assert (body["status"], body["error"], body["answer"]) == (status, message, "")
        assert instance.service.list_runs() == runs and instance.service.active_runs == 0
        assert provider.prompts == calls and _files(tmp_path) == before

    await check(stack)
    await stack.close()
    fresh = await _start(tmp_path / "launch", provider)
    try:
        assert fresh.service.run_records == 0
        await check(fresh)
    finally:
        await fresh.close()
    assert record.on_user_cancel is None


@pytest.mark.parametrize(
    ("state", "marker", "expected"),
    [
        ("running", True, "cancelled"),
        ("running", "true", "running"),
        ("running", 1, "running"),
        ("running", None, "running"),
        ("failed", True, "failed"),
        ("completed", True, "completed"),
    ],
)
def test_legacy(tmp_path: Path, state: str, marker: object, expected: str) -> None:
    path = _write_snapshot(tmp_path, "old", status=state, answer="ok", error="failed" if state == "failed" else None)
    data = json.loads(path.read_bytes())
    if marker is not None:
        data["context"]["metadata"] = {"cancelled": marker}
    path.write_text(json.dumps(data), encoding="utf-8")
    detail = load_run_detail(tmp_path, "old")
    assert detail and detail.status == expected and not detail.live
    assert detail.answer == ("ok" if expected == "completed" else "")
    assert detail.error == {"failed": "failed", "cancelled": "run cancelled"}.get(expected, "")


def test_http_source_does_not_treat_replay_end_as_user_cancel(tmp_path: Path) -> None:
    _write_rollout(tmp_path, "lost", [RunEvent(kind="tool_call_started", run_id="lost", tool="shell", target="x")])
    detail = run_detail_source(tmp_path)("lost")
    assert detail and detail.status == "running" and not detail.live and not detail.error


@pytest.mark.parametrize("state", ["completed", "failed"])
async def test_late_timeout_preserves_terminal_snapshot(tmp_path: Path, state: str) -> None:
    path = _write_snapshot(tmp_path, "settled", status=state, answer="answer", error="failure")
    before = path.read_bytes()
    await record_run_timeout(RunStore(str(path.parent)), tmp_path, "settled", "idle", 1.0)
    assert path.read_bytes() == before
    data = json.loads(before)
    data["context"]["metadata"] = {"http_timeout": {"run_id": "settled", "reason": "idle", "seconds": 1.0}}
    path.write_text(json.dumps(data), encoding="utf-8")
    detail = load_run_detail(tmp_path, "settled")
    assert detail and detail.status == state
    assert (detail.answer, detail.error) == (("answer", "") if state == "completed" else ("", "failure"))


@pytest.mark.parametrize(
    "field,value", [("run_id", "other"), ("reason", "unknown"), ("seconds", True), ("seconds", -1.0)]
)
def test_invalid_timeout_is_unconfirmed(tmp_path: Path, field: str, value: object) -> None:
    path = _write_snapshot(tmp_path, "test", status="running")
    data = json.loads(path.read_bytes())
    timeout = {"run_id": "test", "reason": "idle", "seconds": 1.0, field: value}
    data["context"]["metadata"] = {"http_timeout": timeout}
    path.write_text(json.dumps(data), encoding="utf-8")
    detail = load_run_detail(tmp_path, "test")
    assert detail and detail.status == "running" and not detail.error


@pytest.mark.parametrize("field", ["workspace_root", "run_id"])
async def test_foreign_snapshot_is_neither_returned_nor_updated(tmp_path: Path, field: str) -> None:
    path = _write_snapshot(tmp_path, "test", status="running")
    data = json.loads(path.read_bytes())
    data["context"][field] = "other"
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    await record_run_timeout(RunStore(str(path.parent)), tmp_path, "test", "hard", 1.0)
    assert not (path.parent / "other.json").exists()
    assert path.read_bytes() == before
    assert load_run_detail(tmp_path, "test") is None


async def test_timeout_persistence_failure_and_late_cancel() -> None:
    saving = asyncio.Event()
    release = asyncio.Event()
    publishers = []

    async def save(reason: str, seconds: float) -> None:
        saving.set()
        await release.wait()
        raise OSError("unavailable")

    async def executor(prompt: str, publisher: Any) -> Any:
        publishers.append(publisher)
        publisher.set_timeout_hook(save)
        await asyncio.Event().wait()

    service = HttpRunService(HttpServerConfig(port=0, request_timeout=0.05), executor)
    record = await service.start_run("test")
    await asyncio.wait_for(saving.wait(), 3)
    cancel = asyncio.create_task(service.cancel_run(record.run_id))
    await asyncio.sleep(0)
    release.set()
    await asyncio.wait_for(cancel, 3)
    assert record.status == "timed_out" and not record.user_cancel_requested
    assert [event.kind for event in record.events] == ["timed_out"]
    assert publishers[0]._on_timeout is None and service.active_runs == 0


def _check_after_maintenance(root: Path, expected: str, message: str) -> None:
    async def check() -> None:
        store = RunStore(str(WorkspacePaths.from_root(root).runs))
        assert await store.close_stale_running(now=datetime.now() + timedelta(hours=7)) == ["old"]
        source = run_detail_source(root)
        detail = source("old")
        assert detail and (detail.status, detail.error) == (expected, message)

    asyncio.run(check())


@pytest.mark.parametrize("reason", ["cancel", "hard", "idle", "tool"])
async def test_maintenance_preserves_terminal(tmp_path: Path, reason: str) -> None:
    path = _write_snapshot(tmp_path, "old", status="running")
    data = json.loads(path.read_bytes())
    data["context"]["workspace_root"] = str(tmp_path)
    data["context"]["metadata"] = {"cancelled": reason == "cancel"}
    path.write_text(json.dumps(data), encoding="utf-8")
    if reason != "cancel":
        await record_run_timeout(RunStore(str(path.parent)), tmp_path, "old", reason, 1.0)
    detail = load_run_detail(tmp_path, "old")
    assert detail and detail.status == ("cancelled" if reason == "cancel" else "timed_out")
    process = multiprocessing.get_context("spawn").Process(
        target=_check_after_maintenance, args=(tmp_path, detail.status, detail.error)
    )
    process.start()
    try:
        await asyncio.to_thread(process.join, 30)
        assert process.exitcode == 0
    finally:
        if process.is_alive():
            process.terminate()
            process.join()


@pytest.mark.parametrize("owner_field", [None, "workspace_root", "state_root"])
async def test_maintenance_preserves_legacy_cancel_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, owner_field: str | None
) -> None:
    launch, project, other = tmp_path / "launch", tmp_path / "A", tmp_path / "B"
    launch.mkdir()
    other.mkdir()
    monkeypatch.chdir(launch)
    path = _write_snapshot(project, "old", status="running")
    data = json.loads(path.read_bytes())
    data["context"]["metadata"] = {"cancelled": True}
    if owner_field:
        data["context"][owner_field] = str(other)
    path.write_text(json.dumps(data), encoding="utf-8")
    source = run_detail_source(launch, lambda: [project])
    assert (source("old") is None) == (owner_field is not None)

    store = RunStore(str(path.parent))
    assert await store.close_stale_running(now=datetime.now() + timedelta(hours=7)) == ["old"]
    before = _files(tmp_path)
    service = _service(_never)
    async with _client(service, source) as client:
        for _ in range(2):
            response = await client.get("/api/runs/old")
            if owner_field:
                assert response.status_code == 404
            else:
                assert response.status_code == 200
                body = response.json()
                assert (body["run_id"], body["status"], body["error"]) == ("old", "cancelled", "run cancelled")
                assert body["live"] is False
    assert service.run_records == 0 and _files(tmp_path) == before
    context = json.loads(path.read_bytes())["context"]
    if owner_field:
        assert context[owner_field] == str(other)
    if owner_field != "workspace_root":
        assert "workspace_root" not in context


async def test_regular_save_still_writes_default_workspace_root(tmp_path: Path) -> None:
    path = _write_snapshot(tmp_path, "old", status="running")
    store = RunStore(str(path.parent))
    snapshot = await store.load("old")
    assert snapshot is not None
    await store.save(snapshot)
    assert json.loads(path.read_bytes())["context"]["workspace_root"] == str(Path.cwd().resolve())


async def test_old_snapshot_round_trip_and_execution_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path.parent)
    path = _write_snapshot(tmp_path, "old", status="running")
    store = RunStore(str(path.parent))
    before = path.read_bytes()
    async with file_lock(store.execution_lock_path("old"), timeout=0):
        with pytest.raises(OSError):
            await record_run_timeout(store, tmp_path, "old", "hard", 1.0)
    assert path.read_bytes() == before
    await record_run_timeout(store, tmp_path, "old", "hard", 1.0)
    detail = run_detail_source(tmp_path)("old")
    assert detail and detail.status == "timed_out"


async def test_inherited_timeout_and_invalid_write(tmp_path: Path) -> None:
    path = _write_snapshot(tmp_path, "test", status="running")
    store = RunStore(str(path.parent))
    before = path.read_bytes()
    await record_run_timeout(store, tmp_path, "test", "hard", True)
    assert path.read_bytes() == before
    data = json.loads(before)
    data["context"]["metadata"] = {"http_timeout": {"run_id": "parent", "reason": "idle", "seconds": 2.0}}
    path.write_text(json.dumps(data), encoding="utf-8")
    await record_run_timeout(store, tmp_path, "test", "hard", 1.0)
    await record_run_timeout(store, tmp_path, "test", "tool", 3.0)
    detail = load_run_detail(tmp_path, "test")
    assert detail and detail.status == "timed_out" and "time limit (1s)" in detail.error


def test_foreign_rollout_is_ignored(tmp_path: Path) -> None:
    _write_rollout(tmp_path, "old", [RunEvent(kind="run_failed", run_id="other", details={"error": "foreign"})])
    assert run_detail_source(tmp_path)("old") is None
    assert load_run_history(tmp_path, "old") is None


async def test_stuck_timeout_save_releases_capacity() -> None:
    saving = asyncio.Event()

    async def save(reason: str, seconds: float) -> None:
        saving.set()
        await asyncio.Event().wait()

    async def executor(prompt: str, publisher: Any) -> Any:
        publisher.set_timeout_hook(save)
        await asyncio.Event().wait()

    config = HttpServerConfig(port=0, request_timeout=0.05, shutdown_timeout=0.3)
    service = HttpRunService(config, executor)
    record = await service.start_run("test")
    await asyncio.wait_for(saving.wait(), 3)
    await service.close()
    assert record.status == "timed_out" and service.active_runs == 0
    assert [event.kind for event in record.events] == ["timed_out"]
