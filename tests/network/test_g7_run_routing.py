"""E90-S02：同一客户端切换项目和断线后，按受理 ID 核对迟到事件。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from heagent.network.http_console_protocol import ProjectRegisterRequest
from heagent.network.http_protocol import RunEventPayload, RunStatus
from tests.network.test_multi_project_live import (
    _LiveStack,
    _PromptEchoProvider,
    _isolate,
    _project,
    _recv,
    _start,
)

if TYPE_CHECKING:
    from heagent.pub.types import Message, ProviderResponse

websockets = pytest.importorskip("websockets")


class _SlowA(_PromptEchoProvider):
    """沿用真实请求的回声和调用计数，只把 A 首轮拆成三段。"""

    def __init__(self) -> None:
        super().__init__()
        self.gate.set()
        self.advance = asyncio.Event()
        self.buffered = asyncio.Event()
        self.finish = asyncio.Event()
        self.history: dict[str, list[str]] = {}

    async def stream(
        self, messages: list[Message], *, tools: list[object] | None = None
    ) -> AsyncIterator[ProviderResponse]:
        prompt = self._last_user(messages)
        self.history[prompt] = [m.content for m in messages if m.role == "assistant"]
        response = await self.send(messages, tools=tools)
        if prompt == "task-A":
            yield response.model_copy(update={"content": "A-start|", "finish_reason": ""})
            await self.advance.wait()
            yield response.model_copy(update={"content": "A-middle|", "finish_reason": ""})
            self.buffered.set()
            await self.finish.wait()
        yield response


@pytest.fixture
async def live(tmp_path: Path) -> AsyncIterator[tuple[_LiveStack, _SlowA, str, str]]:
    provider = _SlowA()
    stack = await _start(_project(tmp_path / "launch"), provider)
    try:
        projects = []
        for name in ("A", "B"):
            root = _project(tmp_path / name)
            entry = await stack.console.register_project(ProjectRegisterRequest(path=str(root), name=name))
            projects.append(entry.id)
        yield stack, provider, projects[0], projects[1]
    finally:
        provider.gate.set()
        provider.advance.set()
        provider.finish.set()
        await stack.close()


async def _submit(client: Any, project_id: str, prompt: str) -> str:
    request = {"command": "run", "project_id": project_id, "prompt": prompt, "request_id": f"req-{prompt}"}
    await client.send(json.dumps(request))
    ack = await _recv(client)
    assert ack["type"] == "ack" and ack["command"] == "run"
    return ack["run_id"]


def _event(frame: dict[str, Any]) -> RunEventPayload:
    assert frame["type"] == "event"
    return RunEventPayload.model_validate(frame["event"])


async def _check_result(
    stack: _LiveStack, ws: Any, run_id: str, project_id: str, answer: str, *prefix: RunEventPayload
) -> str:
    # 读到服务端正常关流，连终态之后意外重复的帧也纳入比对。
    events = list(prefix)
    async with asyncio.timeout(10):
        async for raw in ws:
            events.append(_event(json.loads(raw)))
            assert len(events) <= 4
    record = stack.service.run(run_id)
    assert record is not None and record.status == RunStatus.COMPLETED
    assert record.project_id == project_id and record.session_id
    assert events == list(record.events)
    assert [event.seq for event in events] == list(range(1, len(events) + 1))
    assert all(event.kind == "text" for event in events[:-1])
    assert "".join(event.text for event in events[:-1]) == answer
    assert events[-1].kind == "done" and events[-1].text == answer
    return record.session_id


async def test_late_a_stays_in_its_session_after_b_finishes(live: tuple[_LiveStack, _SlowA, str, str]) -> None:
    stack, provider, a, b = live
    provider.advance.set()
    answer_a = "A-start|A-middle|answer:task-A"
    async with websockets.connect(stack.uri("/api/runs/ws")) as client:
        run_a = await _submit(client, a, "task-A")
        async with websockets.connect(stack.uri(f"/api/runs/{run_a}/ws")) as sub_a:
            first = _event(await _recv(sub_a))
            assert first.text == "A-start|"
            provider.gate.clear()
            run_b = await _submit(client, b, "task-B")
            assert run_b != run_a
            async with websockets.connect(stack.uri(f"/api/runs/{run_b}/ws")) as sub_b:
                assert stack.service.active_runs == 2
                provider.gate.set()
                session_b = await _check_result(stack, sub_b, run_b, b, "answer:task-B")
            record = stack.service.run(run_a)
            assert record is not None and record.status == RunStatus.RUNNING
            provider.finish.set()
            session_a = await _check_result(stack, sub_a, run_a, a, answer_a, first)
            assert session_a != session_b

        follow = await _submit(client, a, "follow-A")
        assert follow not in {run_a, run_b}
        async with websockets.connect(stack.uri(f"/api/runs/{follow}/ws")) as sub:
            assert await _check_result(stack, sub, follow, a, "answer:follow-A") == session_a
        assert provider.history["follow-A"] == [answer_a]

        follow_b = await _submit(client, b, "follow-B")
        assert follow_b not in {run_a, run_b, follow}
        async with websockets.connect(stack.uri(f"/api/runs/{follow_b}/ws")) as sub:
            assert await _check_result(stack, sub, follow_b, b, "answer:follow-B") == session_b
        assert provider.history["follow-B"] == ["answer:task-B"]


async def test_reconnect_replays_gap_then_follows_original_run(live: tuple[_LiveStack, _SlowA, str, str]) -> None:
    stack, provider, a, _ = live
    collection = stack.uri("/api/runs/ws")
    async with websockets.connect(collection) as client:
        run_id = await _submit(client, a, "task-A")
    uri = stack.uri(f"/api/runs/{run_id}/ws")
    async with websockets.connect(uri) as sub:
        first = _event(await _recv(sub))
        assert first.seq == 1 and first.text == "A-start|"

    provider.advance.set()
    await asyncio.wait_for(provider.buffered.wait(), timeout=10)
    assert stack.service.run_records == 1 and provider.prompts == ["task-A"]
    async with websockets.connect(collection) as client:
        await client.send('{"command":"runs"}')
        listed = await _recv(client)
        assert listed["type"] == "runs"
        assert listed["runs"] == [{"run_id": run_id, "status": "running"}]

    async with websockets.connect(f"{uri}?last_event_id={first.seq}") as resumed:
        middle = _event(await _recv(resumed))
        assert middle.seq == first.seq + 1 and middle.text == "A-middle|"
        provider.finish.set()
        await _check_result(stack, resumed, run_id, a, "A-start|A-middle|answer:task-A", first, middle)
    assert [entry.run_id for entry in stack.service.list_runs().runs] == [run_id]
    assert provider.prompts == ["task-A"]
