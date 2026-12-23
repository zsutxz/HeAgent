"""HTTP 运行 API 与 SSE 的传输层测试（Epic 49 Story 49-3）。

用**假 executor**（network 层不认识 ``AgentLoop``，只认可调用对象）驱动运行服务，覆盖：
运行创建与单运行约束、SSE 事件顺序/序号、失败脱敏、会话投影规则、请求体边界、无 service 形态。

真实 AgentLoop + StubProvider 的端到端在 ``tests/test_http_agent_api.py``。
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest

pytest.importorskip("starlette")

import httpx
from starlette import responses
from starlette.requests import Request

from heagent.network.http_protocol import (
    MAX_EVENT_TEXT_CHARS,
    MAX_PROMPT_CHARS,
    HttpErrorCode,
    HttpUsage,
    RunEventKind,
    RunOutcome,
    RunStatus,
)
from heagent.network.ws_protocol import WsFrameType
from heagent.pub.exceptions import ProviderError
from heagent.network.http_server import (
    HttpRunConflictError,
    HttpRunService,
    HttpServerConfig,
    _parse_last_event_id,
    _RunRecord,
    build_http_app,
)
from heagent.network.http_server.endpoints_run import _build_run_endpoints

_VERSION = "9.9.9"


def _config(**overrides: Any) -> HttpServerConfig:
    return HttpServerConfig(**{"port": 0, **overrides})


def _executor(
    *,
    answer: str = "final answer",
    with_tool: bool = False,
    long_text: int = 0,
    error: BaseException | None = None,
):
    """按脚本推事件的假 executor。"""

    async def run(prompt: str, publisher: Any) -> RunOutcome:
        if error is not None:
            raise error
        if with_tool:
            publisher.tool_call("shell", "pytest -q")
            publisher.tool_result("shell", "1 passed", is_error=False)
        if long_text:
            publisher.text("x" * long_text)
        publisher.text(answer)
        return RunOutcome(
            answer=answer,
            model="stub",
            usage=HttpUsage(prompt_tokens=3, completion_tokens=4, total_tokens=7),
        )

    return run


def _blocking_executor(gate: asyncio.Event):
    """阻塞在 ``gate`` 上的 executor（测试用它模拟「跑到一半的运行」）。"""

    async def run(prompt: str, publisher: Any) -> RunOutcome:
        await gate.wait()
        return RunOutcome(answer="late")

    return run


def _stubborn_executor(delay: float):
    """吞掉一次取消的假 executor：模拟忽略取消的长工具 / 子代理（asyncio 无法强杀）。"""

    async def run(prompt: str, publisher: Any) -> RunOutcome:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            await asyncio.sleep(delay)
        return RunOutcome(answer="finished anyway")

    return run


def _ticking_executor(*, interval: float, total: float, in_call: float = 0.0):
    """按固定间隔持续推事件的假 executor：模拟「跑得久但在持续进展」的运行。

    ``in_call > 0`` 时先发一条 ``tool_call``、静默 ``in_call`` 秒再发 ``tool_result``——
    模拟一次长时间没有事件、但在途工具仍活着的 shell / 子代理调用。
    """

    async def run(prompt: str, publisher: Any) -> RunOutcome:
        if in_call > 0:
            publisher.tool_call("shell", "pytest -q")
            await asyncio.sleep(in_call)
            publisher.tool_result("shell", "1 passed", is_error=False)
            return RunOutcome(answer="tool done")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + total
        while loop.time() < deadline:
            publisher.text("tick")
            await asyncio.sleep(interval)
        return RunOutcome(answer="ticked")

    return run


async def _drain(service: HttpRunService, *, budget: float = 5.0) -> None:
    """等残留任务自己结束（避免测试结束时留悬挂任务 / 未归还名额）。"""
    deadline = asyncio.get_running_loop().time() + budget
    while service.active_runs and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.02)


def _client(service: HttpRunService | None, *, config: HttpServerConfig | None = None) -> httpx.AsyncClient:
    resolved = config or _config()
    app = build_http_app(resolved, version=_VERSION, run_service=service)
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8766")


def _parse_sse(body: str) -> list[tuple[int, str, dict[str, Any]]]:
    """把 SSE 响应体解析成 ``(id, event, data)`` 列表。"""
    frames: list[tuple[int, str, dict[str, Any]]] = []
    for block in body.split("\n\n"):
        if not block.strip():
            continue
        fields = {}
        for line in block.splitlines():
            if ": " in line:
                key, value = line.split(": ", 1)
                fields[key] = value
        frames.append((int(fields["id"]), fields["event"], json.loads(fields["data"])))
    return frames


class TestRunCreation:
    async def test_create_run_returns_id_and_running_status(self) -> None:
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            response = await client.post("/api/runs", json={"prompt": "hello"})

        assert response.status_code == 201
        payload = response.json()
        assert set(payload) == {"run_id", "status"}
        assert payload["status"] == RunStatus.RUNNING
        assert payload["run_id"]

    async def test_second_run_while_inflight_is_rejected_with_conflict(self) -> None:
        """单运行约束：**不排队、不覆盖**，直接 409（AD-3）。"""
        gate = asyncio.Event()
        service = HttpRunService(_config(), _blocking_executor(gate))
        try:
            async with _client(service) as client:
                first = await client.post("/api/runs", json={"prompt": "first"})
                second = await client.post("/api/runs", json={"prompt": "second"})
            assert first.status_code == 201
            assert second.status_code == 409
            assert second.json()["error"]["code"] == HttpErrorCode.RUN_CONFLICT
        finally:
            gate.set()
            await service.close()

    async def test_run_api_is_absent_without_a_service(self) -> None:
        """没有注入运行服务时（Story 49-1 形态）这些路径不注册：稳定 404，不是 500。"""
        async with _client(None) as client:
            create = await client.post("/api/runs", json={"prompt": "hi"})
            session = await client.get("/api/session")

        assert create.status_code == 404
        assert create.json()["error"]["code"] == HttpErrorCode.NOT_FOUND
        assert session.status_code == 404


class TestRequestBounds:
    async def test_extra_fields_are_forbidden(self) -> None:
        """请求体不能携带 provider/model/system 等：那是安全边界的一部分（AD-7）。"""
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            response = await client.post("/api/runs", json={"prompt": "hi", "model": "gpt-evil"})

        assert response.status_code == 400
        assert response.json()["error"]["code"] == HttpErrorCode.INVALID_REQUEST

    async def test_blank_prompt_is_rejected_as_empty_prompt(self) -> None:
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            response = await client.post("/api/runs", json={"prompt": "   "})

        assert response.status_code == 400
        assert response.json()["error"]["code"] == HttpErrorCode.EMPTY_PROMPT

    async def test_invalid_json_is_rejected(self) -> None:
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            response = await client.post(
                "/api/runs",
                content=b"{not json",
                headers={"content-type": "application/json"},
            )

        assert response.status_code == 400
        assert response.json()["error"]["code"] == HttpErrorCode.INVALID_REQUEST

    async def test_oversized_body_is_rejected(self) -> None:
        config = _config(max_request_bytes=128)
        service = HttpRunService(config, _executor())
        async with _client(service, config=config) as client:
            response = await client.post("/api/runs", json={"prompt": "x" * 500})

        assert response.status_code == 413
        assert response.json()["error"]["code"] == HttpErrorCode.REQUEST_TOO_LARGE

    async def test_maximal_cjk_prompt_is_deliverable(self) -> None:
        """协议允许的最大提示词必须真的发得进来：中文（3 字节/字）曾先撞传输层 413。

        这是「字符上限 vs 字节上限」口径矛盾的行为级判据：旧默认 65 536 字节时，32768 个
        中文字（98 304 字节）会被传输层拒——用户看到的上限写着 32 768 字，实际约 2.18 万字
        就到顶。修法见 ``http_protocol.MAX_REQUEST_BYTES_FOR_MAX_PROMPT``。
        """
        prompt = "中" * MAX_PROMPT_CHARS
        assert len(prompt.encode()) > 65_536, "回归判据：该 prompt 必须大于旧默认上限"

        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            response = await client.post("/api/runs", json={"prompt": prompt})

        assert response.status_code == 201

    async def test_event_text_is_bounded(self) -> None:
        """事件文本有界：超长工具输出/增量在写入缓冲前就被截断并显式标记。"""
        service = HttpRunService(_config(), _executor(long_text=MAX_EVENT_TEXT_CHARS * 2))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            body = (await client.get(f"/api/runs/{created.json()['run_id']}/events")).text

        text_frames = [data for _id, event, data in _parse_sse(body) if event == "text"]
        assert text_frames
        for data in text_frames:
            assert len(data["text"]) <= MAX_EVENT_TEXT_CHARS + len("…[truncated]")
        assert any(data["text"].endswith("…[truncated]") for data in text_frames)


class TestSseStream:
    async def test_streams_text_tool_and_done_in_order(self) -> None:
        service = HttpRunService(_config(), _executor(answer="done!", with_tool=True))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            body = (await client.get(f"/api/runs/{created.json()['run_id']}/events")).text

        frames = _parse_sse(body)
        kinds = [event for _id, event, _data in frames]
        assert kinds == ["tool_call", "tool_result", "text", "done"]

        tool_call = frames[0][2]
        assert tool_call["tool_name"] == "shell"
        assert tool_call["tool_target"] == "pytest -q"
        done = frames[-1][2]
        assert done["text"] == "done!"
        assert done["model"] == "stub"
        assert done["usage"] == {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}

    async def test_event_ids_are_monotonic_from_one(self) -> None:
        service = HttpRunService(_config(), _executor(with_tool=True))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            body = (await client.get(f"/api/runs/{created.json()['run_id']}/events")).text

        ids = [frame_id for frame_id, _event, _data in _parse_sse(body)]
        assert ids == list(range(1, len(ids) + 1))

    async def test_unknown_run_is_a_stable_404(self) -> None:
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            response = await client.get("/api/runs/nope/events")

        assert response.status_code == 404
        assert response.json()["error"]["code"] == HttpErrorCode.UNKNOWN_RUN

    async def test_stream_header_and_framing(self) -> None:
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            response = await client.get(f"/api/runs/{created.json()['run_id']}/events")

        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-store"
        assert response.text.endswith("\n\n")

    async def test_stream_ends_after_terminal_event(self) -> None:
        """终态事件之后流必须结束（不悬挂）：整段响应能读完本身就是断言。"""
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            body = (await client.get(f"/api/runs/{created.json()['run_id']}/events")).text

        assert _parse_sse(body)[-1][1] == "done"


class TestRunFailures:
    async def test_failure_emits_sanitized_error_event(self) -> None:
        """失败事件只带脱敏文案：无 traceback、无异常类名、**无宿主绝对路径**。"""

        class _Boom(Exception):
            def __init__(self) -> None:
                super().__init__("boom")
                self.message = "provider exploded at C:\\secret\\key.txt"

        service = HttpRunService(_config(), _executor(error=_Boom()))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            body = (await client.get(f"/api/runs/{created.json()['run_id']}/events")).text

        frames = _parse_sse(body)
        assert frames[-1][1] == "error"
        # 宿主路径被掩码（architecture/network.md 4.16 的承诺：客户端文案不含绝对路径）。
        assert frames[-1][2]["message"] == "provider exploded at <path>"
        assert "secret" not in body and "key.txt" not in body
        assert "_Boom" not in body
        assert "Traceback" not in body

    async def test_unknown_exception_uses_generic_message(self) -> None:
        service = HttpRunService(_config(), _executor(error=RuntimeError("secret internals")))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            body = (await client.get(f"/api/runs/{created.json()['run_id']}/events")).text

        message = _parse_sse(body)[-1][2]["message"]
        assert message == "request failed"
        assert "secret internals" not in body

    async def test_server_accepts_the_next_run_after_a_failure(self) -> None:
        """失败不粘住名额：下一次运行照样能创建（否则网页会永久卡死）。"""
        service = HttpRunService(_config(), _executor(error=RuntimeError("x")))
        async with _client(service) as client:
            first = await client.post("/api/runs", json={"prompt": "hi"})
            await client.get(f"/api/runs/{first.json()['run_id']}/events")
            second = await client.post("/api/runs", json={"prompt": "again"})

        assert second.status_code == 201
        assert service.active_runs == 1  # 第二次仍在途

    async def test_failed_run_is_not_projected_into_session(self) -> None:
        service = HttpRunService(_config(), _executor(error=RuntimeError("x")))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            await client.get(f"/api/runs/{created.json()['run_id']}/events")
            snapshot = (await client.get("/api/session")).json()

        assert snapshot["status"] == RunStatus.FAILED
        assert snapshot["messages"] == []


class TestSessionSnapshot:
    async def test_completed_run_projects_prompt_and_answer(self) -> None:
        service = HttpRunService(_config(), _executor(answer="42"))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "answer?"})
            await client.get(f"/api/runs/{created.json()['run_id']}/events")
            snapshot = (await client.get("/api/session")).json()

        assert set(snapshot) == {"session_id", "run_id", "status", "messages"}
        assert snapshot["status"] == RunStatus.COMPLETED
        assert snapshot["run_id"] == created.json()["run_id"]
        assert snapshot["messages"] == [
            {"role": "user", "text": "answer?"},
            {"role": "assistant", "text": "42"},
        ]

    async def test_session_history_is_bounded(self) -> None:
        service = HttpRunService(_config(run_history_size=2), _executor())
        async with _client(service) as client:
            for index in range(3):
                created = await client.post("/api/runs", json={"prompt": f"p{index}"})
                await client.get(f"/api/runs/{created.json()['run_id']}/events")
            snapshot = (await client.get("/api/session")).json()

        # 上限 = 2 × run_history_size 条消息（每条运行贡献 user + assistant）。
        assert len(snapshot["messages"]) == 4
        assert snapshot["messages"][0]["text"] == "p1"

    async def test_evicted_run_is_unknown(self) -> None:
        """超出保留条数的运行记录被淘汰 ⇒ 按其 id 订阅得 unknown_run（不伪造历史）。"""
        service = HttpRunService(_config(run_history_size=1), _executor())
        async with _client(service) as client:
            first = await client.post("/api/runs", json={"prompt": "p1"})
            await client.get(f"/api/runs/{first.json()['run_id']}/events")
            second = await client.post("/api/runs", json={"prompt": "p2"})
            await client.get(f"/api/runs/{second.json()['run_id']}/events")
            evicted = await client.get(f"/api/runs/{first.json()['run_id']}/events")

        assert evicted.status_code == 404
        assert evicted.json()["error"]["code"] == HttpErrorCode.UNKNOWN_RUN


class TestRunServiceShutdown:
    async def test_close_cancels_inflight_run_and_marks_it_cancelled(self) -> None:
        """关停赢得的运行记 ``cancelled`` 并发出终态事件（AD-10）。"""
        gate = asyncio.Event()
        service = HttpRunService(_config(), _blocking_executor(gate))
        record = await service.start_run("hi")
        runner = asyncio.create_task(service.close())

        await asyncio.wait_for(runner, timeout=5)

        assert record.status == RunStatus.CANCELLED
        assert [event.kind.value for event in record.events][-1] == "cancelled"
        assert service.active_runs == 0
        # 关闭后不再接受新运行。
        with pytest.raises(HttpRunConflictError):
            await service.start_run("again")


class TestCancellation:
    """``DELETE /api/runs/{id}``：只取消指定运行，且释放名额。"""

    async def test_delete_cancels_the_inflight_run(self) -> None:
        gate = asyncio.Event()
        service = HttpRunService(_config(), _blocking_executor(gate))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "slow"})
            run_id = created.json()["run_id"]
            cancelled = await client.delete(f"/api/runs/{run_id}")
            body = (await client.get(f"/api/runs/{run_id}/events")).text

        assert cancelled.status_code == 200
        assert cancelled.json() == {"run_id": run_id, "status": RunStatus.CANCELLED}
        assert [event for _id, event, _data in _parse_sse(body)][-1] == "cancelled"
        assert service.active_runs == 0

    async def test_deleted_run_frees_the_slot_for_the_next_run(self) -> None:
        gate = asyncio.Event()
        service = HttpRunService(_config(), _blocking_executor(gate))
        async with _client(service) as client:
            first = await client.post("/api/runs", json={"prompt": "slow"})
            await client.delete(f"/api/runs/{first.json()['run_id']}")
            # 放行「门」：证明取消确实归还了唯一名额（否则第二次提交会收 409）。
            gate.set()
            second = await client.post("/api/runs", json={"prompt": "fast"})
            await client.get(f"/api/runs/{second.json()['run_id']}/events")

        assert second.status_code == 201
        assert service.active_runs == 0

    async def test_delete_unknown_run_is_a_stable_404(self) -> None:
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            response = await client.delete("/api/runs/nope")

        assert response.status_code == 404
        assert response.json()["error"]["code"] == HttpErrorCode.UNKNOWN_RUN

    async def test_delete_after_completion_is_idempotent(self) -> None:
        """已完成（或已取消）的运行再被 DELETE：返回其真实终态，不报错、不改成 cancelled。"""
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            run_id = created.json()["run_id"]
            await client.get(f"/api/runs/{run_id}/events")
            response = await client.delete(f"/api/runs/{run_id}")

        assert response.status_code == 200
        assert response.json()["status"] == RunStatus.COMPLETED

    async def test_cancelled_run_is_not_projected_into_session(self) -> None:
        gate = asyncio.Event()
        service = HttpRunService(_config(), _blocking_executor(gate))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "slow"})
            await client.delete(f"/api/runs/{created.json()['run_id']}")
            snapshot = (await client.get("/api/session")).json()

        assert snapshot["status"] == RunStatus.CANCELLED
        assert snapshot["messages"] == []


class TestReconnect:
    """``Last-Event-ID`` 续读与窗口外重同步（AD-4）。"""

    async def test_last_event_id_replays_only_newer_events(self) -> None:
        service = HttpRunService(_config(), _executor(with_tool=True))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            run_id = created.json()["run_id"]
            full = _parse_sse((await client.get(f"/api/runs/{run_id}/events")).text)
            resumed = _parse_sse((await client.get(f"/api/runs/{run_id}/events", headers={"last-event-id": "2"})).text)

        assert [frame_id for frame_id, _event, _data in full] == [1, 2, 3, 4]
        # 严格大于：2 之后的事件全部、且只有它们（不重复、顺序稳定）。
        assert [frame_id for frame_id, _event, _data in resumed] == [3, 4]

    async def test_stale_cursor_requires_resync(self) -> None:
        """游标早于缓冲窗口 ⇒ 409 ``resync_required``（不发一条看似连续的流）。"""
        service = HttpRunService(_config(event_buffer_size=2), _executor(with_tool=True))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            run_id = created.json()["run_id"]
            await client.get(f"/api/runs/{run_id}/events")  # 等运行结束（缓冲只剩最后 2 条）
            stale = await client.get(f"/api/runs/{run_id}/events", headers={"last-event-id": "1"})
            boundary = await client.get(f"/api/runs/{run_id}/events", headers={"last-event-id": "2"})

        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == HttpErrorCode.RESYNC_REQUIRED
        # 边界值（下一条正好还在缓冲里）允许续读。
        assert boundary.status_code == 200
        assert [frame_id for frame_id, _event, _data in _parse_sse(boundary.text)] == [3, 4]

    async def test_evicted_cursor_overrun_requires_resync(self) -> None:
        """完全不带到 ``Last-Event-ID`` 的订阅在窗口已淘汰开头时同样要求重新同步。"""
        service = HttpRunService(_config(event_buffer_size=1), _executor(with_tool=True))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            run_id = created.json()["run_id"]
            await client.get(f"/api/runs/{run_id}/events")
            response = await client.get(f"/api/runs/{run_id}/events")

        assert response.status_code == 409
        assert response.json()["error"]["code"] == HttpErrorCode.RESYNC_REQUIRED

    @pytest.mark.parametrize("header", ["abc", "", "-3", "1.5"])
    async def test_invalid_last_event_id_is_treated_as_no_cursor(self, header: str) -> None:
        """畸形游标不变成 400：按「从头读」处理（否则一个坏游标会让客户端再也订阅不上）。"""
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "hi"})
            run_id = created.json()["run_id"]
            await client.get(f"/api/runs/{run_id}/events")
            response = await client.get(f"/api/runs/{run_id}/events", headers={"last-event-id": header})

        assert response.status_code == 200
        assert [event for _id, event, _data in _parse_sse(response.text)][-1] == "done"

    async def test_heartbeat_is_emitted_while_idle(self) -> None:
        """空闲期的保活帧：``yield None``（不占事件 ID、不推进游标）。"""
        gate = asyncio.Event()
        service = HttpRunService(_config(), _blocking_executor(gate))
        record = await service.start_run("hi")
        queue = asyncio.Queue(maxsize=record.subscriber_queue_size)
        assert record.try_add_subscriber(queue, 8)
        stream = service.stream_events(record, queue=queue, heartbeat_seconds=0.05)
        try:
            assert await asyncio.wait_for(stream.__anext__(), timeout=2) is None
        finally:
            await stream.aclose()
            gate.set()
            await service.close()

    async def test_subscription_limit_is_enforced(self) -> None:
        """订阅上限取自**订阅面自己的旋钮**（`max_subscribers`，2026-09-28 从连接额度拆出）。"""
        config = _config(max_subscribers=1)
        service = HttpRunService(config, _executor())
        record = await service.start_run("hi")
        # 手动占住唯一名额（等价于一个已建立的 SSE 流）。
        record.subscribers.add(asyncio.Queue())
        async with _client(service, config=config) as client:
            response = await client.get(f"/api/runs/{record.run_id}/events")

        assert response.status_code == 429
        assert response.json()["error"]["code"] == HttpErrorCode.RATE_LIMITED

    async def test_subscription_limit_is_independent_of_the_connection_budget(self) -> None:
        """**拆键判据**：连接额度收紧（1）不得连带压低订阅额度（2）。

        修复前两者是同一个 `max_connections`：只为把连接面收紧设成 1，会顺带把每 run 的 SSE 订阅也压到 1，
        而超额订阅只能由 Uvicorn 在**进 ASGI 之前**拒绝 ⇒ 客户端拿裸 `text/plain` 503，本入口的
        429 `rate_limited` 分支实际不可达（Epic 49 收尾残留 ①）。
        """
        config = _config(max_connections=1, max_subscribers=2)
        service = HttpRunService(config, _executor())
        record = await service.start_run("hi")
        record.subscribers.add(asyncio.Queue())  # 模拟一条已建立的 SSE 流 ⇒ 本次请求占用第 2 个名额
        async with _client(service, config=config) as client:
            response = await client.get(f"/api/runs/{record.run_id}/events")

        assert response.status_code == 200, "订阅额度（2）被连接额度（1）压低了"
        assert response.headers["content-type"].startswith("text/event-stream")

    @pytest.mark.parametrize("cancel", [False, True], ids=["send_failure", "cancel"])
    async def test_disconnect_before_first_sse_event_releases_subscription(self, cancel: bool) -> None:
        config = _config(max_subscribers=1)
        gate = asyncio.Event()
        service = HttpRunService(config, _blocking_executor(gate))
        record = await service.start_run("hi")
        record.append(RunEventKind.TEXT, text="before")
        _, run_events, *_ = _build_run_endpoints(responses, config, service)
        scope = {
            "type": "http",
            "asgi": {"spec_version": "2.4"},
            "headers": [],
            "path_params": {"run_id": record.run_id},
        }
        request = Request(scope)
        pending = record._pending_replays  # noqa: SLF001 - 持有队列强引用，排除弱键回收

        async def fail_start(message: dict[str, Any]) -> None:
            assert message["type"] == "http.response.start"
            assert message["status"] == 200
            if cancel:
                task = asyncio.current_task()
                assert task is not None
                task.cancel()
                await asyncio.sleep(0)
            raise RuntimeError("response start failed")

        try:
            response = await run_events(request)
            (queue,) = record.subscribers
            assert pending[queue][0] == tuple(record.events)
            with pytest.raises(asyncio.CancelledError if cancel else RuntimeError):
                await asyncio.create_task(response(scope, request.receive, fail_start))
            assert not record.subscribers
            assert queue not in pending
            assert not pending
            assert record.status is RunStatus.RUNNING

            retry = await run_events(request)
            (replacement,) = record.subscribers
            record.remove_sse_subscriber(queue)
            assert record.subscribers == {replacement}
            assert replacement in pending
            messages = []

            async def collect(message: dict[str, Any]) -> None:
                messages.append(message)

            gate.set()
            await asyncio.wait_for(retry(scope, request.receive, collect), timeout=2)
            assert messages[0]["status"] == 200
            body = b"".join(message["body"] for message in messages[1:])
            assert [event for _, event, _ in _parse_sse(body.decode())] == ["text", "done"]
            assert record.status is RunStatus.COMPLETED
            assert not record.subscribers
            assert not pending
        finally:
            gate.set()
            await service.close()

    async def test_disconnect_releases_the_subscription(self) -> None:
        """客户端断线（生成器被关闭）必须释放订阅者，否则名额会被死连接吃光。"""
        gate = asyncio.Event()
        service = HttpRunService(_config(), _blocking_executor(gate))
        record = await service.start_run("hi")
        queue = asyncio.Queue(maxsize=record.subscriber_queue_size)
        assert record.try_add_subscriber(queue, 8)
        stream = service.stream_events(record, queue=queue, heartbeat_seconds=0.05)
        try:
            await stream.__anext__()  # 启动生成器（订阅已在登记步完成）⇒ 计数为 1
            assert service.subscriber_count(record) == 1
        finally:
            await stream.aclose()
        assert service.subscriber_count(record) == 0
        gate.set()
        await service.close()


class TestRunTimeout:
    """时限语义（2026-09-24 修复：**墙钟 → 静默 + 可选总时长上限**）。

    旧实现把 ``request_timeout``（默认 300s）当**墙钟**上限，于是长任务（多轮工具 / 子代理 /
    goal 工作流）会被误杀成 ``timed_out``；现在默认**不设**总时长上限，卡死由 ``idle_timeout``
    判定（默认 300s：既没有新事件、也没有在途工具才算静默）。
    """

    async def test_run_timeout_marks_timed_out_and_emits_the_event(self) -> None:
        gate = asyncio.Event()
        service = HttpRunService(_config(request_timeout=0.05), _blocking_executor(gate))
        record = await service.start_run("hi")
        async with _client(service) as client:
            body = (await client.get(f"/api/runs/{record.run_id}/events")).text

        assert record.status == RunStatus.TIMED_OUT
        assert [event for _id, event, _data in _parse_sse(body)][-1] == "timed_out"
        assert service.active_runs == 0
        gate.set()

    async def test_timeout_then_shutdown_is_a_noop(self) -> None:
        """超时已写下终态：随后的关停不得改写它、也不得再发一条终态事件（AD-10）。"""
        gate = asyncio.Event()
        service = HttpRunService(_config(request_timeout=0.05), _blocking_executor(gate))
        record = await service.start_run("hi")
        for _ in range(100):
            if record.is_terminal:
                break
            await asyncio.sleep(0.02)
        await service.close()

        assert record.status == RunStatus.TIMED_OUT
        terminal = [
            event.kind.value
            for event in record.events
            if event.kind.value in {"done", "error", "cancelled", "timed_out"}
        ]
        assert terminal == ["timed_out"]
        gate.set()

    async def test_timed_out_run_is_not_projected_into_session(self) -> None:
        gate = asyncio.Event()
        service = HttpRunService(_config(request_timeout=0.05), _blocking_executor(gate))
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "slow"})
            await client.get(f"/api/runs/{created.json()['run_id']}/events")
            snapshot = (await client.get("/api/session")).json()

        assert snapshot["status"] == RunStatus.TIMED_OUT
        assert snapshot["messages"] == []
        gate.set()

    async def test_stalled_run_reports_a_stall_not_a_configured_limit(self) -> None:
        """**卡死**（无事件、无在途工具）→ ``timed_out``，文案必须说「静默」而不是「超过配置时限」。"""
        gate = asyncio.Event()
        service = HttpRunService(_config(idle_timeout=0.05, request_timeout=0.0), _blocking_executor(gate))
        record = await service.start_run("hi")
        async with _client(service) as client:
            body = (await client.get(f"/api/runs/{record.run_id}/events")).text

        assert record.status is RunStatus.TIMED_OUT
        assert [event for _id, event, _data in _parse_sse(body)][-1] == "timed_out"
        assert "stalled" in body and "configured time limit" not in body
        assert service.active_runs == 0
        gate.set()

    async def test_steady_activity_outlives_many_idle_windows(self) -> None:
        """持续有进展的运行**不会**因为「跑得久」被杀（本次修复的核心回归）。"""
        service = HttpRunService(
            _config(idle_timeout=0.05, request_timeout=0.0),
            _ticking_executor(interval=0.02, total=0.3),
        )
        record = await service.start_run("hi")
        await _drain(service)

        assert record.status is RunStatus.COMPLETED
        assert record.elapsed_ms() >= 300  # 实际跑满 0.3s ≫ 6 个静默窗口（旧墙钟语义下这里会 0.05s 被杀）
        assert [event.kind.value for event in record.events][-1] == "done"

    async def test_in_flight_tool_stretches_the_idle_window(self) -> None:
        """在途工具期间没有事件，但运行没有卡死 ⇒ 不得被判静默（长 shell / 子代理的常见形态）。"""
        service = HttpRunService(
            _config(idle_timeout=0.05, request_timeout=0.0),
            _ticking_executor(interval=0.02, total=0.0, in_call=0.2),
        )
        record = await service.start_run("hi")
        await _drain(service)

        assert record.status is RunStatus.COMPLETED
        assert record.deadline_reason is None
        assert [event.kind.value for event in record.events] == ["tool_call", "tool_result", "done"]

    async def test_hard_ceiling_still_kills_an_active_run_when_configured(self) -> None:
        """总时长上限是运维**显式**设的兜底闸门：设了就按它杀，且文案点名「配置的时限」。"""
        service = HttpRunService(
            _config(request_timeout=0.05, idle_timeout=0.0),
            _ticking_executor(interval=0.01, total=0.4),
        )
        record = await service.start_run("hi")
        async with _client(service) as client:
            body = (await client.get(f"/api/runs/{record.run_id}/events")).text

        assert record.status is RunStatus.TIMED_OUT
        assert record.deadline_reason == "hard"
        assert "configured time limit" in body and "stalled" not in body
        await _drain(service)

    async def test_disabling_both_deadlines_leaves_a_silent_run_running(self) -> None:
        """两个时限都设 0 ⇒ 完全不设时限（看门狗不启动）：静默运行照样 ``running``，由关停收尾。"""
        gate = asyncio.Event()
        service = HttpRunService(_config(request_timeout=0.0, idle_timeout=0.0), _blocking_executor(gate))
        record = await service.start_run("hi")
        await asyncio.sleep(0.2)

        assert record.status is RunStatus.RUNNING
        assert record.deadline_reason is None

        gate.set()
        await service.close()
        assert record.status is RunStatus.CANCELLED


class TestRunFailureObservability:
    """运行是后台任务：失败必须留下服务端诊断，归因不得被改写。"""

    async def test_run_failure_is_logged_with_traceback(self, caplog: pytest.LogCaptureFixture) -> None:
        service = HttpRunService(_config(), _executor(error=RuntimeError("boom")))
        with caplog.at_level(logging.ERROR, logger="heagent.network.http_server"):
            async with _client(service) as client:
                created = await client.post("/api/runs", json={"prompt": "x"})
                await client.get(f"/api/runs/{created.json()['run_id']}/events")

        failed = [record for record in caplog.records if "event=run_failed" in record.getMessage()]
        assert failed, caplog.text
        assert any(record.exc_info for record in failed), "运行失败的 traceback 只该出现在服务端日志里"

    async def test_inner_timeout_error_is_not_attributed_to_the_deadline(self) -> None:
        """provider / 网络自己抛的 ``TimeoutError`` 不是「超过配置时限」。"""
        service = HttpRunService(
            _config(request_timeout=30.0),
            _executor(error=TimeoutError("connect timeout to the provider endpoint")),
        )
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "x"})
            body = (await client.get(f"/api/runs/{created.json()['run_id']}/events")).text

        assert [event for _id, event, _data in _parse_sse(body)] == ["error"]
        assert "configured time limit" not in body

    async def test_ignored_deadline_is_recorded(self, caplog: pytest.LogCaptureFixture) -> None:
        """executor 吞掉取消 ⇒ 时限并未生效：终态按实际结果，但不能静默。"""

        async def stubborn(prompt: str, publisher: Any) -> RunOutcome:
            try:
                await asyncio.sleep(0.5)
            except asyncio.CancelledError:
                await asyncio.sleep(0.05)
            return RunOutcome(answer="finished anyway")

        service = HttpRunService(_config(request_timeout=0.05), stubborn)
        with caplog.at_level(logging.WARNING, logger="heagent.network.http_server"):
            async with _client(service) as client:
                created = await client.post("/api/runs", json={"prompt": "x"})
                body = (await client.get(f"/api/runs/{created.json()['run_id']}/events")).text

        assert "event=timeout_ignored" in caplog.text
        assert [event for _id, event, _data in _parse_sse(body)] == ["done"]
        assert service.active_runs == 0


class TestEventIdCursorParsing:
    """``Last-Event-ID`` 判据必须是「ASCII 十进制 + 位数有界」（畸形游标不得变成 500）。"""

    class _Request:
        def __init__(self, raw: str) -> None:
            self.headers = {"last-event-id": raw}

    @pytest.mark.parametrize("raw", ["²", "9" * 20, "", "  ", "1.5", "-3", "abc", "１２３"])
    def test_malformed_cursors_are_treated_as_absent(self, raw: str) -> None:
        assert _parse_last_event_id(self._Request(raw)) is None

    def test_ascii_decimal_cursor_is_parsed(self) -> None:
        assert _parse_last_event_id(self._Request("42")) == 42

    async def test_superscript_cursor_does_not_break_the_stream(self) -> None:
        """``'²'`` 是 ``isdigit()`` 为真而 ``int()`` 会抛的字符（可经 latin-1 请求头塞进来）。"""
        service = HttpRunService(_config(), _executor())
        async with _client(service) as client:
            created = await client.post("/api/runs", json={"prompt": "x"})
            response = await client.get(
                f"/api/runs/{created.json()['run_id']}/events",
                headers={"last-event-id": b"\xb2"},
            )

        assert response.status_code == 200
        assert [event for _id, event, _data in _parse_sse(response.text)][-1] == "done"


class TestSubscriberBackpressure:
    """订阅者跟不上时必须有界：结束它的流（客户端重连 → ring buffer / resync），而不是无限堆积。"""

    def test_lagging_subscriber_is_dropped_and_its_stream_ends(self) -> None:
        record = _RunRecord("run-1", "prompt", buffer_size=4)
        queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=record.subscriber_queue_size)
        record.subscribers.add(queue)

        for index in range(20):
            record.append(RunEventKind.TEXT, text=f"e{index}")

        assert record.subscribers == set(), "掉队订阅者必须被摘掉，队列不能继续增长"
        drained: list[Any] = []
        while True:
            try:
                drained.append(queue.get_nowait())
            except asyncio.QueueEmpty:
                break
        assert drained == [None], "队列只剩「结束流」哨兵：客户端据此重连并走 resync 路径"

    async def test_healthy_subscriber_receives_every_event(self) -> None:
        """有界队列不得伤到跟得上的订阅者（真实路径里每帧之间都有 await）。"""
        service = HttpRunService(_config(event_buffer_size=4), _executor())
        record = _RunRecord("run-1", "prompt", buffer_size=4)
        queue = asyncio.Queue(maxsize=record.subscriber_queue_size)
        assert record.try_add_subscriber(queue, 8)
        received: list[Any] = []

        async def consume() -> None:
            async for payload in service.stream_events(record, queue=queue, heartbeat_seconds=30):
                received.append(payload)
                if len(received) >= 6:
                    return

        task = asyncio.create_task(consume())
        await asyncio.sleep(0)
        for index in range(6):
            record.append(RunEventKind.TEXT, text=f"e{index}")
            await asyncio.sleep(0)
        await asyncio.wait_for(task, timeout=5)

        assert [payload.text for payload in received] == [f"e{index}" for index in range(6)]

    def test_only_the_end_marker_can_use_the_extra_slot(self) -> None:
        record = _RunRecord("run-1", "prompt", buffer_size=8)
        queue = asyncio.Queue(maxsize=record.subscriber_queue_size)
        assert record.try_add_subscriber(queue, 1)
        for _ in range(8):
            record.append(RunEventKind.TEXT, text="x")
        assert queue.qsize() == 8
        assert queue.maxsize == 9
        assert record.claim_terminal(RunStatus.COMPLETED)
        record.append(RunEventKind.DONE)
        record.close_subscribers()
        assert not record.subscribers
        assert queue.get_nowait() is None
        assert queue.empty()
        assert [event.seq for event in record.events] == list(range(2, 10))

    @pytest.mark.parametrize("capacity", [1, 2])
    @pytest.mark.parametrize("has_history", [True, False])
    async def test_sse_replay_is_fixed_at_registration(self, capacity: int, has_history: bool) -> None:
        service = HttpRunService(_config(event_buffer_size=capacity), _executor())
        record = _RunRecord("run-1", "prompt", buffer_size=capacity)
        queue = asyncio.Queue(maxsize=record.subscriber_queue_size)
        if has_history:
            record.append(RunEventKind.TEXT, text="first")
        assert record.try_add_subscriber(queue, 1)
        stream = service.stream_events(record, queue=queue)
        events = []
        async with asyncio.timeout(5):
            if not has_history:
                record.append(RunEventKind.TEXT, text="first")
                events.append(await anext(stream))
                assert queue.empty()
            if capacity == 2:
                record.append(RunEventKind.TEXT, text="next")
            assert record.claim_terminal(RunStatus.COMPLETED)
            record.append(RunEventKind.DONE)
            record.close_subscribers()
            events.extend([event async for event in stream])
        assert [event.seq for event in events] == list(range(1, capacity + 2))
        assert [event.text for event in events[:-1]] == ["first", "next"][:capacity]
        assert events[-1].kind == RunEventKind.DONE
        assert queue.empty()

    @pytest.mark.parametrize("capacity", [1, 2])
    async def test_sse_full_window_ends_after_error_and_ignores_late_callbacks(self, capacity: int) -> None:
        ready = asyncio.Event()
        release = asyncio.Event()
        callbacks: list[Any] = []

        async def fail(prompt: str, publisher: Any) -> RunOutcome:
            callbacks.append(publisher)
            publisher.text("ready")
            ready.set()
            await release.wait()
            if capacity == 2:
                publisher.text("partial")
            raise ProviderError("private-upstream-data")

        service = HttpRunService(_config(event_buffer_size=capacity), fail)
        record = await service.start_run("hi")
        try:
            async with asyncio.timeout(5):
                await ready.wait()
                queue = asyncio.Queue(maxsize=record.subscriber_queue_size)
                assert record.try_add_subscriber(queue, 1)
                stream = service.stream_events(record, queue=queue)
                assert (await anext(stream)).text == "ready"
                release.set()
                events = [event async for event in stream]
            assert [event.seq for event in events] == list(range(2, capacity + 2))
            assert [event.kind for event in events] == [RunEventKind.TEXT] * (capacity - 1) + [RunEventKind.ERROR]
            if capacity == 2:
                assert events[0].text == "partial"
            assert events[-1].error_code == "ai_server_error"
            assert events[-1].message == "AI 服务调用失败，请稍后重试。"
            detail = service.run_detail(record.run_id)
            assert detail is not None and detail.error_code == "ai_server_error"
            activity = record.last_activity_at
            publisher = callbacks[0]
            publisher.text("late")
            publisher.tool_call("shell", "late")
            assert record.tools_in_flight == 0
            publisher.tool_result("shell", "late", is_error=True)
            assert record.last_activity_at == activity
            assert list(record.events) == events
            assert service.run_detail(record.run_id) == detail
        finally:
            release.set()
            await service.close()


class TestCancellationHonesty:
    """executor 吞掉取消时，``DELETE`` / 关停都只能**有界放弃**并如实反映状态（AD-10 的诚实边界）。"""

    async def test_cancel_run_notifies_the_runtime_before_cancelling(self) -> None:
        """用户取消 ⇒ **取消之前**调 ``record.on_user_cancel``（运行栈据此落 ``cancelled`` 标记，A81）。

        顺序是硬要求：晚一步 run 的取消分支就已经跑过去了（``CancelledError`` 已冒泡到服务层），
        标记再也写不进快照。注入反证：把 ``record.on_user_cancel()`` 挪到 ``task.cancel()`` 之后，
        ``calls`` 会变空。
        """
        calls: list[str] = []
        entered = asyncio.Event()

        async def executor(prompt: str, publisher: Any) -> RunOutcome:
            publisher.set_user_cancel_hook(lambda: calls.append("intent"))
            entered.set()
            await asyncio.Event().wait()  # 永不返回，只等被取消
            raise AssertionError("unreachable")  # pragma: no cover

        service = HttpRunService(_config(), executor)
        record = await service.start_run("hi")
        await asyncio.wait_for(entered.wait(), timeout=5)

        returned = await asyncio.wait_for(service.cancel_run(record.run_id), timeout=5)

        assert calls == ["intent"], "取消前必须先给运行栈一次「用户取消」的机会"
        assert returned is not None
        assert returned.status is RunStatus.CANCELLED

    async def test_cancel_is_bounded_and_reports_the_real_status(self, caplog: pytest.LogCaptureFixture) -> None:
        """忽略取消的运行：``cancel_run`` 不在 ``shutdown_timeout`` 之外等待，也不谎报已取消。"""
        config = _config(shutdown_timeout=0.05)
        service = HttpRunService(config, _stubborn_executor(0.5))
        record = await service.start_run("hi")
        await asyncio.sleep(0.05)  # 让运行任务真正开始跑（否则取消发生在协程体执行之前）
        with caplog.at_level(logging.WARNING, logger="heagent.network.http_server"):
            returned = await asyncio.wait_for(service.cancel_run(record.run_id), timeout=5)

        assert returned is not None
        assert "event=cancel_timeout" in caplog.text
        # 如实返回 running（取消未被响应），名额仍由该运行持有——不假装它已经结束。
        assert returned.status is RunStatus.RUNNING
        assert service.active_runs == 1

        await _drain(service)

    async def test_shutdown_is_bounded_when_a_run_ignores_cancellation(self, caplog: pytest.LogCaptureFixture) -> None:
        """关停同样不得无界等待：超时后返回并记日志，运行最终自行结束后名额归还。"""
        config = _config(shutdown_timeout=0.05)
        service = HttpRunService(config, _stubborn_executor(0.5))
        record = await service.start_run("hi")
        await asyncio.sleep(0.05)  # 同上：先让运行进入「在途」状态
        with caplog.at_level(logging.WARNING, logger="heagent.network.http_server"):
            await asyncio.wait_for(service.close(), timeout=5)

        assert "event=run_shutdown_timeout" in caplog.text
        assert not record.is_terminal, "忽略取消的运行在关停超时后仍在跑（asyncio 无法强杀）"

        await _drain(service)


class TestTotalInflightLimit:
    """可选的服务级在途总额（``max_total_inflight``）：名额**跨项目共享**，默认 0 = 不限。

    它与 ``max_inflight_runs``（每项目）**同时**生效。三条各钉一面：默认不改变 D9 语义、
    设了上限后跨项目也起不来（且回**独立**错误码）、名额随终结归还。
    """

    async def test_project_capacity_takes_priority_and_rejected_runs_require_manual_resubmission(self) -> None:
        gate = asyncio.Event()
        executed: list[str] = []

        async def blocking(prompt: str, publisher: Any) -> RunOutcome:
            executed.append(prompt)
            await gate.wait()
            return RunOutcome(answer="done")

        service = HttpRunService(_config(max_inflight_runs=1, max_total_inflight=2), blocking)

        async def assert_rejected(project: str, request_id: str, code: HttpErrorCode) -> None:
            before = service.run_records, service.active_runs
            with pytest.raises(HttpRunConflictError) as caught:
                submission = service.start_run("retry", project_id=project, request_id=request_id)
                await asyncio.wait_for(submission, timeout=2)
            assert caught.value.code is code
            assert (service.run_records, service.active_runs) == before

        try:
            first = await service.start_run("first", project_id="A", request_id="a-first")
            assert (service.run_records, service.active_runs) == (1, 1)
            await assert_rejected("A", "a-project-full", HttpErrorCode.RUN_CONFLICT)

            second = await service.start_run("second", project_id="B", request_id="b-first")
            assert second.run_id and second.run_id != first.run_id
            assert service.run(second.run_id) is second
            assert second.project_id == "B"
            assert (service.run_records, service.active_runs) == (2, 2)
            await assert_rejected("C", "c-total-full", HttpErrorCode.TOTAL_INFLIGHT_LIMIT)
            await assert_rejected("A", "a-both-full", HttpErrorCode.RUN_CONFLICT)

            gate.set()
            await _drain(service)
            assert (service.run_records, service.active_runs) == (2, 0)
            assert sorted(executed) == ["first", "second"]

            resent = await service.start_run("retry", project_id="A", request_id="a-manual")
            assert resent.run_id and resent.run_id not in {first.run_id, second.run_id}
            assert service.run(resent.run_id) is resent
            assert resent.project_id == "A"
            await _drain(service)
            assert (service.run_records, service.active_runs) == (3, 0)
            assert sorted(executed) == ["first", "retry", "second"]
        finally:
            gate.set()
            await service.close()

    async def test_zero_means_unlimited_across_projects(self) -> None:
        """默认 0：两个项目各占一个名额（D9 语义的回归护栏）。"""
        gate = asyncio.Event()
        config = _config(max_inflight_runs=1)
        service = HttpRunService(config, _blocking_executor(gate))
        try:
            first = await service.start_run("a", executor=_blocking_executor(gate), project_id="p1")
            second = await service.start_run("b", executor=_blocking_executor(gate), project_id="p2")

            assert config.max_total_inflight == 0
            assert service.active_runs == 2
            assert (first.project_id, second.project_id) == ("p1", "p2")
        finally:
            gate.set()
            await _drain(service)

    async def test_cap_rejects_another_project_with_its_own_code(self) -> None:
        """总额满时跨项目也拒，且错误码与「本项目已有运行」**不同**（等的是任何一次运行）。"""
        gate = asyncio.Event()
        service = HttpRunService(_config(max_inflight_runs=2, max_total_inflight=1), _blocking_executor(gate))
        try:
            await service.start_run("a", executor=_blocking_executor(gate), project_id="p1")

            with pytest.raises(HttpRunConflictError) as caught:
                await service.start_run("b", executor=_blocking_executor(gate), project_id="p2")

            assert caught.value.code is HttpErrorCode.TOTAL_INFLIGHT_LIMIT
            assert "total in-flight" in str(caught.value)
            assert service.active_runs == 1, "被拒的提交不得占用名额"
        finally:
            gate.set()
            await _drain(service)

    async def test_anonymous_endpoint_reports_the_total_limit_code(self) -> None:
        """``/api/runs``（无项目归属）吃**同一份**服务级总额，且回的是同一个稳定码。

        这一条钉的是传输层的映射（``HttpRunConflictError.code`` → 错误信封），与项目内运行那条
        （走控制台）成对：两处 catch 各自把码透传，谁退化成写死 ``run_conflict`` 都会变红。
        """
        gate = asyncio.Event()
        config = _config(max_inflight_runs=2, max_total_inflight=1)
        service = HttpRunService(config, _blocking_executor(gate))
        try:
            await service.start_run("project run", executor=_blocking_executor(gate), project_id="p1")
            async with _client(service, config=config) as client:
                response = await client.post("/api/runs", json={"prompt": "anonymous"})

            assert response.status_code == 409
            assert response.json()["error"]["code"] == HttpErrorCode.TOTAL_INFLIGHT_LIMIT
        finally:
            gate.set()
            await _drain(service)

    async def test_slot_is_returned_when_a_run_finishes(self) -> None:
        """总额按**在途**计数：前一次终结后名额归还（不是一次性的启动闸门）。"""
        service = HttpRunService(_config(max_total_inflight=1), _executor())
        first = await service.start_run("a", executor=_executor(), project_id="p1")
        await _drain(service)  # 等第一次终结（名额归还）

        second = await service.start_run("b", executor=_executor(), project_id="p2")

        assert first.is_terminal
        assert second.project_id == "p2"
        await _drain(service)


class TestRunHistoryRetention:
    """``run_history_size`` 的语义是「已终结 run 的保留条数」：在途记录不得被淘汰。"""

    async def test_in_flight_record_is_never_evicted(self) -> None:
        gate = asyncio.Event()
        config = _config(run_history_size=1, max_inflight_runs=2)
        service = HttpRunService(config, _blocking_executor(gate))
        async with _client(service, config=config) as client:
            first = (await client.post("/api/runs", json={"prompt": "first"})).json()["run_id"]
            second = (await client.post("/api/runs", json={"prompt": "second"})).json()["run_id"]

            assert service.run(first) is not None
            assert service.run(second) is not None
            cancelled = await client.delete(f"/api/runs/{first}")

            assert cancelled.status_code == 200
            assert cancelled.json()["status"] == RunStatus.CANCELLED
            assert service.active_runs == 1

        gate.set()
        for _ in range(100):
            if service.active_runs == 0:
                break
            await asyncio.sleep(0.02)
        assert service.active_runs == 0

    async def test_terminal_records_are_still_evicted(self) -> None:
        config = _config(run_history_size=1)
        service = HttpRunService(config, _executor())
        async with _client(service, config=config) as client:
            first = (await client.post("/api/runs", json={"prompt": "1"})).json()["run_id"]
            await client.get(f"/api/runs/{first}/events")
            second = (await client.post("/api/runs", json={"prompt": "2"})).json()["run_id"]

        assert service.run(first) is None
        assert service.run(second) is not None


# ── 运行时归因与兜底族 ──


async def test_a_consumed_deadline_does_not_blame_a_later_delete() -> None:
    """A9①：看门狗的原因**消费一次**——之后的 DELETE 必须归因成 ``cancelled``，不是超时。"""
    swallowed = asyncio.Event()

    async def stubborn(prompt: str, publisher: Any) -> RunOutcome:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            swallowed.set()  # 吞掉**看门狗**的那次取消，继续跑（长工具 / 子代理的常见形态）
        await asyncio.sleep(3600)
        return RunOutcome(answer="never")

    service = HttpRunService(_config(idle_timeout=0.05, request_timeout=0.0), stubborn)
    record = await service.start_run("hi")
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 2.0
    # 等到「看门狗的取消已被吞掉、运行仍在跑」这一**可观测条件**成立（不用固定墙钟猜时序）。
    while not swallowed.is_set() and loop.time() < deadline:
        await asyncio.sleep(0.01)
    assert swallowed.is_set(), "executor 应已吞掉看门狗的那次取消"
    assert record.deadline_reason == "idle"
    assert record.deadline_consumed is False, "取消被吞时 _execute 根本没跑到 ⇒ 令牌尚未消费"

    await service.cancel_run(record.run_id)
    await _drain(service)

    assert record.status is RunStatus.CANCELLED, "第二次取消不是看门狗发的，不得记成 timed_out"


async def test_a_tool_in_flight_longer_than_its_own_limit_is_reaped() -> None:
    """A9②：在途工具有**自己的**上限——永不返回的工具不再无界占住名额。"""
    gate = asyncio.Event()

    async def stuck(prompt: str, publisher: Any) -> RunOutcome:
        publisher.tool_call("shell", "sleep forever")
        await gate.wait()
        return RunOutcome(answer="never")

    service = HttpRunService(_config(idle_timeout=0.0, request_timeout=0.0, tool_inflight_timeout=0.05), stuck)
    record = await service.start_run("hi")
    await _drain(service)

    assert record.status is RunStatus.TIMED_OUT
    assert record.deadline_reason == "tool"
    assert "a tool has been in flight" in record.events[-1].message


def test_subscriber_limit_is_checked_and_registered_in_one_step() -> None:
    """A9③：限额检查与登记同一步——旧实现「先查后加」让并发订阅能一起穿过限额。"""
    record = _RunRecord("run-1", "prompt", buffer_size=4)
    first: asyncio.Queue[Any] = asyncio.Queue()
    second: asyncio.Queue[Any] = asyncio.Queue()

    assert record.try_add_subscriber(first, 1) is True
    assert record.try_add_subscriber(second, 1) is False
    assert record.subscribers == {first}


# ── 断线恢复族：启动工作区径的提交幂等窗口与 runs 列表投影 ──


async def test_request_id_merges_in_flight_workspace_submissions() -> None:
    """同键在途合流：两个等待者拿**同一条**记录，真实提交只发生一次（TTL 内第二个键只等）。"""
    gate = asyncio.Event()
    counter = {"n": 0}

    async def counting(prompt: str, publisher: Any) -> RunOutcome:
        counter["n"] += 1
        await gate.wait()
        return RunOutcome(
            answer="ok", model="stub", usage=HttpUsage(prompt_tokens=1, completion_tokens=1, total_tokens=1)
        )

    service = HttpRunService(_config(max_inflight_runs=4), counting)
    try:
        owner = asyncio.create_task(service.start_run("p1", request_id="req-m"))
        await asyncio.sleep(0)
        merger = asyncio.create_task(service.start_run("p2", request_id="req-m"))
        await asyncio.sleep(0)
        gate.set()
        a, b = await asyncio.gather(owner, merger)
        assert a is b
        assert counter["n"] == 1
        assert service.run_records == 1
        await _drain(service)
        assert a.status is RunStatus.COMPLETED  # 窗口在提交时就 resolve（记录是活对象）：等真跑完再认状态
    finally:
        gate.set()
        await service.close()


async def test_request_id_replays_the_same_run_within_the_window() -> None:
    """成功重放：窗口内同键重发不触达真实提交，拿回**同一条**记录（``is`` 级同一）。"""
    counter = {"n": 0}

    async def counting(prompt: str, publisher: Any) -> RunOutcome:
        counter["n"] += 1
        return RunOutcome(
            answer="ok", model="stub", usage=HttpUsage(prompt_tokens=1, completion_tokens=1, total_tokens=1)
        )

    service = HttpRunService(_config(max_inflight_runs=4), counting)
    try:
        a = await service.start_run("p1", request_id="req-r")
        b = await service.start_run("p2", request_id="req-r")
        assert b is a
        await _drain(service)
        assert a.status is RunStatus.COMPLETED  # 判据要认「跑成功了」，否则执行器构造错也照样绿
        assert counter["n"] == 1
        assert service.run_records == 1
    finally:
        await service.close()


async def test_failed_request_id_submission_is_not_cached() -> None:
    """失败不缓存：名额满的失败把键移出窗口，重试同键是**新的**真实提交（拿到新记录）。"""
    gate = asyncio.Event()

    async def blocking(prompt: str, publisher: Any) -> RunOutcome:
        await gate.wait()
        return RunOutcome(
            answer="late", model="stub", usage=HttpUsage(prompt_tokens=1, completion_tokens=1, total_tokens=1)
        )

    service = HttpRunService(_config(max_inflight_runs=1), blocking)
    try:
        await service.start_run("blocker")
        with pytest.raises(HttpRunConflictError):
            await service.start_run("p", request_id="req-f")
        gate.set()
        deadline = asyncio.get_running_loop().time() + 2.0
        while service.active_runs and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)
        assert service.active_runs == 0
        record = await service.start_run("p", request_id="req-f")
        assert record.run_id != "never-created"
        assert record.status is RunStatus.RUNNING
    finally:
        gate.set()
        await service.close()


async def test_request_id_none_keeps_the_verbatim_old_path() -> None:
    """无键 = 旧路径逐字等价：两次提交就是两个 run（幂等窗口完全不参与）。"""
    counter = {"n": 0}

    async def counting(prompt: str, publisher: Any) -> RunOutcome:
        counter["n"] += 1
        return RunOutcome(
            answer="ok", model="stub", usage=HttpUsage(prompt_tokens=1, completion_tokens=1, total_tokens=1)
        )

    service = HttpRunService(_config(max_inflight_runs=4), counting)
    try:
        a = await service.start_run("p1")
        b = await service.start_run("p2")
        assert a.run_id != b.run_id
        await _drain(service)
        assert counter["n"] == 2
    finally:
        await service.close()


async def test_list_runs_frame_orders_newest_first_with_two_key_entries() -> None:
    """``runs`` 投影：保留窗内全部记录、**新→旧**排序、每条恰 ``run_id`` + ``status`` 两键。"""

    async def instant(prompt: str, publisher: Any) -> RunOutcome:
        return RunOutcome(
            answer="ok", model="stub", usage=HttpUsage(prompt_tokens=1, completion_tokens=1, total_tokens=1)
        )

    service = HttpRunService(_config(max_inflight_runs=4), instant)
    try:
        first = await service.start_run("p1")
        second = await service.start_run("p2")
        frame = service.list_runs()
        assert frame.type == WsFrameType.RUNS
        assert [entry.run_id for entry in frame.runs] == [second.run_id, first.run_id]
        assert all(set(entry.model_dump()) == {"run_id", "status"} for entry in frame.runs)
    finally:
        await service.close()


async def test_list_runs_stays_within_the_wire_cap_when_history_is_configured_larger() -> None:
    """配置把保留窗调到 64 以上：帧面仍守**自己的**上界，不抛模型校验错。

    帧面上界是**线上**契约（客户端按它有界缓冲），不能随 `HTTP_RUN_HISTORY_SIZE` 无界膨胀；
    反过来也不能让「合法配置」把 `runs` 命令变成 `server_error`。截断丢的是**最旧**的那几条。
    """
    wire_cap = 64  # 与 WsRunsFrame.runs 的 max_length 同值（线上上界，不是配置默认值）

    async def instant(prompt: str, publisher: Any) -> RunOutcome:
        return RunOutcome(
            answer="ok", model="stub", usage=HttpUsage(prompt_tokens=1, completion_tokens=1, total_tokens=1)
        )

    service = HttpRunService(_config(run_history_size=wire_cap + 8, max_inflight_runs=1), instant)
    try:
        created: list[str] = []
        for index in range(wire_cap + 8):
            created.append((await service.start_run(f"p{index}")).run_id)
            await _drain(service)
        assert service.run_records == wire_cap + 8  # 记录面按配置保留，没被帧面上界反向裁剪

        frame = service.list_runs()
        assert len(frame.runs) == wire_cap
        assert frame.runs[0].run_id == created[-1]  # 新→旧：首条是最后一次提交
        assert created[0] not in {entry.run_id for entry in frame.runs}  # 截断的是最旧的
    finally:
        await service.close()


async def test_list_runs_on_a_fresh_service_yields_an_empty_frame() -> None:
    """空保留窗 ⇒ 空列表帧（合法响应，不是错误帧）：重连客户端据此知道没有可找回的 run。"""
    calls: list[tuple[str, str | None]] = []

    async def recording(prompt: str, publisher: Any) -> RunOutcome:
        calls.append((prompt, "ran"))
        return RunOutcome(
            answer="ok", model="stub", usage=HttpUsage(prompt_tokens=1, completion_tokens=1, total_tokens=1)
        )

    service = HttpRunService(_config(), recording)
    try:
        assert service.list_runs().runs == []
        assert calls == []
    finally:
        await service.close()
