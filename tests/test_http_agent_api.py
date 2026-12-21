"""HTTP 运行 API 端到端（Epic 49 Story 49-3）：真实 uvicorn + 真实 AgentLoop + StubProvider。

与 ``tests/network/test_http_run_service.py``（假 executor、ASGI transport）的分工：这里验证
**入口层的适配**——``HttpAgentHandler`` 把 ``AgentLoop.run_stream`` 映射成协议事件、每运行独立 loop、
不装审批处理器、不连 MCP，且真的绑定端口接受请求。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("starlette")

import httpx

from heagent.cli.http_console import HttpAgentHandler, HttpProjectConsole
from heagent.config import get_settings, reset_settings
from heagent.context.session import SessionStore
from heagent.pub.exceptions import HeAgentError, ProviderError, ProviderTimeoutError
from heagent.pub.workspace import WorkspacePaths
from heagent.network.http_server import HttpRunService, HttpServer, HttpServerConfig
from heagent.providers.base import ProviderMetadata
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage, ToolCall


def _answer(text: str, *, model: str = "stub-1", total: int = 5) -> ProviderResponse:
    return ProviderResponse(
        content=text,
        usage=TokenUsage(prompt_tokens=2, completion_tokens=3, total_tokens=total),
        model=model,
        finish_reason="stop",
    )


def _tool_request(name: str, arguments: dict[str, Any]) -> ProviderResponse:
    return ProviderResponse(
        content="",
        tool_calls=[ToolCall(id="call-1", name=name, arguments=arguments)],
        usage=TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        model="stub-1",
        finish_reason="tool_calls",
    )


class _ScriptedProvider:
    """按脚本应答：第 N 次调用返回第 N 项（``BaseException`` 则抛出），末项重复。"""

    def __init__(self, script: list[Any]) -> None:
        self._script = script
        self.calls = 0

    def _next(self) -> Any:
        item = self._script[min(self.calls, len(self._script) - 1)]
        self.calls += 1
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return item(self.calls)
        return item

    async def send(self, messages: list[Message], *, tools: list[object] | None = None) -> ProviderResponse:
        return self._next()

    async def stream(self, messages: list[Message], *, tools: list[object] | None = None) -> Any:
        yield self._next()

    def get_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(name="stub", model="stub")


class _RecordingProvider(_ScriptedProvider):
    """记录每次 provider 调用看到的完整消息（用于断言「模型仍拿到全文」）。"""

    def __init__(self, script: list[Any]) -> None:
        super().__init__(script)
        self.seen: list[list[Message]] = []

    async def send(self, messages: list[Message], *, tools: list[object] | None = None) -> ProviderResponse:
        self.seen.append([message.model_copy(deep=True) for message in messages])
        return await super().send(messages, tools=tools)

    async def stream(self, messages: list[Message], *, tools: list[object] | None = None) -> Any:
        self.seen.append([message.model_copy(deep=True) for message in messages])
        async for item in super().stream(messages, tools=tools):
            yield item


class _BlockingProvider(_ScriptedProvider):
    """一直等门的 provider：模拟「跑到一半的真实运行」，用于取消与断线语义。"""

    def __init__(self, gate: asyncio.Event) -> None:
        super().__init__([_answer("late")])
        self._gate = gate

    async def send(self, messages: list[Message], *, tools: list[object] | None = None) -> ProviderResponse:
        await self._gate.wait()
        return await super().send(messages, tools=tools)

    async def stream(self, messages: list[Message], *, tools: list[object] | None = None) -> Any:
        # 必须同时覆盖 stream：运行入口走 ``run_stream``，只用父类的 ``stream`` 会绕过这里的门。
        yield await self.send(messages, tools=tools)


@contextlib.asynccontextmanager
async def _served(provider: Any, **config_overrides: Any) -> AsyncIterator[tuple[str, HttpRunService]]:
    """起一个真实 listener（随机端口）+ 真实 ``HttpAgentHandler``，退出时关闭。"""
    config = HttpServerConfig(**{"port": 0, **config_overrides})
    handler = HttpAgentHandler(provider, get_settings())
    service = HttpRunService(config, handler)
    server = HttpServer(config, version="9.9.9", run_service=service)
    await server.start()
    task = asyncio.create_task(server.serve_forever())
    try:
        yield f"http://127.0.0.1:{server.port}", service
    finally:
        await server.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=5)


def _parse_sse(body: str) -> list[tuple[int, str, dict[str, Any]]]:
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


async def _run_prompt(client: httpx.AsyncClient, base_url: str, prompt: str) -> list[tuple[int, str, dict[str, Any]]]:
    created = await client.post(f"{base_url}/api/runs", json={"prompt": prompt})
    assert created.status_code == 201, created.text
    run_id = created.json()["run_id"]
    events = await client.get(f"{base_url}/api/runs/{run_id}/events")
    assert events.status_code == 200, events.text
    return _parse_sse(events.text)


@pytest.fixture(autouse=True)
def _isolate_workspace(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """在 tmp 目录里跑：引擎的 ledger / 会话 / 日志都相对 cwd（不污染仓库）。"""
    monkeypatch.chdir(tmp_path)
    reset_settings()


async def test_end_to_end_run_streams_answer_and_updates_session() -> None:
    provider = _ScriptedProvider([_answer("hello from stub")])
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "hi there")
        snapshot = (await client.get(f"{base_url}/api/session")).json()

    assert [event for _id, event, _data in frames] == ["text", "done"]
    assert frames[-1][2]["text"] == "hello from stub"
    assert frames[-1][2]["model"] == "stub-1"
    assert snapshot["status"] == "completed"
    assert snapshot["messages"] == [
        {"role": "user", "text": "hi there"},
        {"role": "assistant", "text": "hello from stub"},
    ]
    assert provider.calls == 1


async def test_real_loop_streams_tool_events(tmp_path: Path) -> None:
    """真实循环的工具事件：``tool_call`` → ``tool_result`` → 最终答案。"""
    (tmp_path / "pyproject.toml").write_text("[tool.pytest]\n", encoding="utf-8")
    provider = _ScriptedProvider(
        [
            _tool_request("file_read", {"path": "pyproject.toml"}),
            _answer("read it"),
        ]
    )
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "read the project file")

    kinds = [event for _id, event, _data in frames]
    assert kinds == ["tool_call", "tool_result", "text", "done"]
    tool_call = frames[0][2]
    assert tool_call["tool_name"] == "file_read"
    assert "pyproject.toml" in tool_call["tool_target"]
    assert frames[1][2]["tool_error"] is False
    assert frames[-1][2]["text"] == "read it"
    # **成功**的读取类工具内容不进网页事件流（只留作用对象）。
    assert frames[1][2]["tool_output"] == ""
    assert "[tool.pytest]" not in json.dumps(frames)


async def test_read_content_is_hidden_in_web_events_but_still_reaches_the_model(tmp_path: Path) -> None:
    """R5 的两半：网页事件流里**一个字都不出现**文件内容；模型侧照旧拿到全文。

    「模型也看不到」会是真实功能回归（读文件就没意义了）——所以这里用一个记录 provider 断言
    模型收到的消息里**确实有**哨兵内容，证明收敛发生在我们自己新加的**网页桥**，而不是事件源。
    """
    sentinel = "SENTINEL-CONTENT-50-8"
    (tmp_path / "note.txt").write_text(sentinel, encoding="utf-8")
    provider = _RecordingProvider([_tool_request("file_read", {"path": "note.txt"}), _answer("read it")])
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "read the note")

    tool_call = next(data for _id, event, data in frames if event == "tool_call")
    result = next(data for _id, event, data in frames if event == "tool_result")
    assert "note.txt" in tool_call["tool_target"], "作用对象（文件名）照旧进网页"
    assert result["tool_error"] is False
    assert result["tool_output"] == ""
    assert sentinel not in json.dumps(frames), "读取到的内容不得出现在任何事件帧里"
    seen = [message.content or "" for call in provider.seen for message in call]
    assert any(sentinel in text for text in seen), "模型必须仍能读到文件内容（收敛只发生在网页侧）"


async def test_read_tool_error_message_is_still_shown_in_web() -> None:
    """读取失败的消息**不收敛**——注意内置工具用「返回值 ``Error: ...``」表达可预期失败（``is_error``
    仍为 ``False``），所以收敛判据必须同时看内容；否则「文件不存在」这类诊断会从网页上消失。"""
    provider = _ScriptedProvider([_tool_request("file_read", {"path": "definitely-missing-50-8.txt"}), _answer("done")])
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "read a missing file")

    result = next(data for _id, event, data in frames if event == "tool_result")
    assert result["tool_error"] is False, "内置工具「返回 Error 字符串」不算异常（仓库既有约定）"
    assert result["tool_output"].startswith("Error:"), "诊断消息必须照旧可见"


async def test_file_edit_diff_is_hidden_in_web_events_but_still_reaches_the_model(tmp_path: Path) -> None:
    """``file_edit`` 与 ``file_read`` 同类（整份置空）：网页只留文件名，**整份 diff** 不进事件帧。

    结果形态见 ``tools/builtins/file.py``：``_receipt(header, render_diff(...), snapshot)``——diff 的
    ``+`` 行会把新内容原样搬进对话区，这正是要收敛的东西。
    """
    sentinel = "SENTINEL-DIFF-50-8"
    (tmp_path / "note.txt").write_text("before\n", encoding="utf-8")
    provider = _RecordingProvider(
        [
            _tool_request("file_edit", {"path": "note.txt", "old_string": "before", "new_string": sentinel}),
            _answer("edited"),
        ]
    )
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "edit the note")

    tool_call = next(data for _id, event, data in frames if event == "tool_call")
    result = next(data for _id, event, data in frames if event == "tool_result")
    assert "note.txt" in tool_call["tool_target"], "作用对象（文件名）照旧进网页"
    assert result["tool_error"] is False
    assert result["tool_output"] == "", "diff 不得进网页（对话区只留「工具名 → 作用对象」）"
    assert sentinel not in json.dumps(frames), "diff 的新行不得出现在任何事件帧里"
    seen = [message.content or "" for call in provider.seen for message in call]
    assert any(sentinel in text for text in seen), "模型必须仍拿到 diff（收敛只发生在网页侧）"


async def test_skill_load_body_is_hidden_in_web_events_but_still_reaches_the_model(tmp_path: Path) -> None:
    """``skill_load`` 与 ``file_read`` 同类（整份置空）：整篇 ``SKILL.md`` 正文不进网页事件帧。

    正文是**注入给模型的指令**（可达数千 token，实测 code_review 技能 7.7 KB），灌进对话区既挤版
    也无人读；网页只需要知道「读了哪个技能」——技能名由 ``tool_target`` 提供（``summarize_tool_call``
    的兜底分支取第一个字符串参数）。失败结果（``Error: skill … not found``）照旧可见。
    """
    sentinel = "SENTINEL-SKILL-50-8"
    skill_dir = tmp_path / ".heagent" / "skills" / "web-echo-probe"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: web-echo-probe\ndescription: probe\n---\n\n## Steps\n\n1. {sentinel}\n",
        encoding="utf-8",
    )
    provider = _RecordingProvider([_tool_request("skill_load", {"name": "web-echo-probe"}), _answer("loaded")])
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "load the probe skill")

    tool_call = next(data for _id, event, data in frames if event == "tool_call")
    result = next(data for _id, event, data in frames if event == "tool_result")
    assert "web-echo-probe" in tool_call["tool_target"], "作用对象（技能名）照旧进网页"
    assert result["tool_error"] is False
    assert result["tool_output"] == "", "SKILL.md 正文不得进网页"
    assert sentinel not in json.dumps(frames), "技能正文一个字都不得出现在事件帧里"
    seen = [message.content or "" for call in provider.seen for message in call]
    assert any(sentinel in text for text in seen), "模型必须仍拿到技能正文（收敛只发生在网页侧）"


async def test_other_tools_keep_their_output_in_web_events() -> None:
    """收敛范围**只有**白名单（``file_read`` / ``file_edit`` 整份置空 / ``content_search`` 只留命中文件）：
    别的工具的**成功**结果原样进网页（R5 是展示策略，不是通用裁剪）。

    必须落在一次**成功**调用上：原先的写法是 ``output != "" or tool_error is True``，而当时那条
    调用其实**失败**了（``file_edit`` 的 kwargs 拼错）⇒ 断言靠第二个析取项成立，把任何工具加进
    ``_WEB_QUIET_TOOLS`` 都不会让它变红（评审实测：加 ``file_edit`` 后仍绿，判据无牙）。
    """
    provider = _ScriptedProvider(
        [_tool_request("file_write", {"path": "out.txt", "content": "written\n"}), _answer("done")]
    )
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "write the file")

    result = next(data for _id, event, data in frames if event == "tool_result")
    assert result["tool_error"] is False, "这条用例必须落在**成功**调用上，否则证明不了「非收敛工具照旧」"
    assert result["tool_output"] != "", "非收敛工具的内容必须照旧进网页"


async def test_content_search_hides_line_content_but_keeps_the_file_list(tmp_path: Path) -> None:
    """``content_search`` 的网页收敛（第二类）：**只留命中的文件**，匹配行的正文一个字不出现。

    与 ``file_read`` 同款两半判据：网页侧收敛、模型侧照旧拿全文（记录 provider 断言哨兵确实到了模型，
    证明收敛发生在我们自己新加的网页桥，而不是事件源）。
    """
    sentinel = "SENTINEL-LINE-50-8"
    # 检索式与哨兵必须不同：``tool_target`` 是「目录 — 检索式」，检索式本来就该出现在帧里。
    (tmp_path / "alpha.txt").write_text(f"first line\nneedle {sentinel} here\n", encoding="utf-8")
    (tmp_path / "beta.txt").write_text(f"needle {sentinel} too\n", encoding="utf-8")
    (tmp_path / "gamma.txt").write_text("nothing to see here\n", encoding="utf-8")
    provider = _RecordingProvider(
        [
            _tool_request("content_search", {"query": "needle", "directory": ".", "file_pattern": "*.txt"}),
            _answer("searched"),
        ]
    )
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "search the notes")

    result = next(data for _id, event, data in frames if event == "tool_result")
    assert result["tool_error"] is False
    listed = [Path(line).name for line in result["tool_output"].splitlines()]
    assert listed == ["alpha.txt", "beta.txt"], "只列命中的文件（保序；未命中的 gamma.txt 不得出现）"
    assert sentinel not in json.dumps(frames), "匹配行的正文不得出现在任何事件帧里"
    seen = [message.content or "" for call in provider.seen for message in call]
    assert any(sentinel in text for text in seen), "模型必须仍能读到命中行（收敛只发生在网页侧）"


async def test_content_search_file_list_is_deduplicated(tmp_path: Path) -> None:
    """同一文件多行命中 ⇒ 文件只出现一次（否则 20 条上限下清单会被同一个文件刷屏）。"""
    (tmp_path / "twice.txt").write_text("hit one\nhit two\n", encoding="utf-8")
    provider = _ScriptedProvider(
        [
            _tool_request("content_search", {"query": "hit", "directory": ".", "file_pattern": "*.txt"}),
            _answer("done"),
        ]
    )
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "search twice")

    result = next(data for _id, event, data in frames if event == "tool_result")
    assert len(result["tool_output"].splitlines()) == 1, "两行命中同一文件 ⇒ 清单只有一行"
    assert "twice.txt" in result["tool_output"]
    assert "hit one" not in json.dumps(frames), "被去重掉的是**正文**，不是文件本身"


async def test_content_search_no_match_message_is_still_shown_in_web(tmp_path: Path) -> None:
    """无命中消息是**诊断**，不收敛——页面必须能区分「搜了但没命中」与「什么都没发生」。"""
    provider = _ScriptedProvider(
        [
            _tool_request(
                "content_search",
                {"query": "definitely-absent-50-8", "directory": ".", "file_pattern": "*.txt"},
            ),
            _answer("done"),
        ]
    )
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "search for nothing")

    result = next(data for _id, event, data in frames if event == "tool_result")
    assert result["tool_error"] is False
    assert result["tool_output"].startswith("No matches"), "诊断消息必须照旧可见"


async def test_unknown_tool_comes_back_as_a_failed_tool_result() -> None:
    """工具执行仍走治理链：不存在的工具由执行器给出 ``is_error`` 结果，而不是让 run 崩掉。"""
    provider = _ScriptedProvider([_tool_request("definitely_not_a_tool", {}), _answer("done")])
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        frames = await _run_prompt(client, base_url, "call a bogus tool")

    tool_results = [data for _id, event, data in frames if event == "tool_result"]
    assert tool_results and tool_results[0]["tool_error"] is True


async def test_provider_error_is_sanitized_and_server_keeps_serving() -> None:
    provider = _ScriptedProvider([HeAgentError("upstream provider failed"), _answer("recovered")])
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        failed = await _run_prompt(client, base_url, "boom")
        recovered = await _run_prompt(client, base_url, "again")
        snapshot = (await client.get(f"{base_url}/api/session")).json()

    assert [event for _id, event, _data in failed][-1] == "error"
    assert failed[-1][2]["message"] == "upstream provider failed"
    assert "error_code" not in failed[-1][2]
    assert "Traceback" not in json.dumps(failed)
    assert [event for _id, event, _data in recovered][-1] == "done"
    assert recovered[-1][2]["text"] == "recovered"
    # 失败的那次不投影进历史：会话里只有成功那次。
    assert snapshot["messages"][0]["text"] == "again"


async def test_each_run_reports_its_own_model_and_usage() -> None:
    """顺序两次运行各自报告自己的模型与用量（共享 provider 不得串味）。"""
    provider = _ScriptedProvider([_answer("one", model="model-a", total=11), _answer("two", model="model-b", total=22)])
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        first = await _run_prompt(client, base_url, "first")
        second = await _run_prompt(client, base_url, "second")

    assert (first[-1][2]["model"], first[-1][2]["usage"]["total_tokens"]) == ("model-a", 11)
    assert (second[-1][2]["model"], second[-1][2]["usage"]["total_tokens"]) == ("model-b", 22)


async def test_handler_keeps_the_network_entry_decisions(monkeypatch: pytest.MonkeyPatch) -> None:
    """网络入口的两条安全决策：**不装 stdin 审批处理器**、**不自动连接 MCP server**。"""
    monkeypatch.setattr(
        "heagent.cli.console._mcp_lifecycle",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("HTTP 入口不得构造 MCP 生命周期")),
    )
    provider = _ScriptedProvider([_answer("ok")])
    async with _served(provider) as (base_url, service):
        handler = service._executor  # noqa: SLF001 - 直接核对注入的入口对象
        assert handler.engine.approval_handler is None
        async with httpx.AsyncClient(timeout=10.0) as client:
            frames = await _run_prompt(client, base_url, "hi")

    assert frames[-1][2]["text"] == "ok"


async def test_each_run_uses_a_fresh_agent_loop() -> None:
    """每次运行新建 ``AgentLoop``：loop 持有跨 run 可变态，共享实例会互相覆盖。"""
    provider = _ScriptedProvider([_answer("ok")])
    async with _served(provider) as (_base_url, service):
        handler = service._executor  # noqa: SLF001 - 直接核对入口对象
        first = handler.new_loop()
        second = handler.new_loop()

    assert first is not second
    assert first.provider is second.provider  # provider 是服务级共享


async def test_delete_cancels_a_real_run() -> None:
    """``DELETE`` 取消真实运行：真 loop 收到取消信号、终态是 ``cancelled``、历史不投影。"""
    gate = asyncio.Event()
    provider = _BlockingProvider(gate)
    async with _served(provider) as (base_url, service), httpx.AsyncClient(timeout=15.0) as client:
        created = await client.post(f"{base_url}/api/runs", json={"prompt": "hi"})
        run_id = created.json()["run_id"]
        await asyncio.sleep(0.1)  # 让运行真的进入 provider 调用
        cancelled = await client.delete(f"{base_url}/api/runs/{run_id}")
        events = await client.get(f"{base_url}/api/runs/{run_id}/events")
        snapshot = (await client.get(f"{base_url}/api/session")).json()

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert [event for _id, event, _data in _parse_sse(events.text)][-1] == "cancelled"
    assert snapshot["messages"] == []
    assert service.active_runs == 0
    gate.set()


async def test_disconnect_does_not_cancel_the_run() -> None:
    """SSE 断开只是释放订阅者，**绝不**取消运行（取消只能通过 DELETE，AD-4）。"""
    gate = asyncio.Event()
    provider = _BlockingProvider(gate)
    async with _served(provider) as (base_url, service), httpx.AsyncClient(timeout=15.0) as client:
        created = await client.post(f"{base_url}/api/runs", json={"prompt": "hi"})
        run_id = created.json()["run_id"]
        async with client.stream("GET", f"{base_url}/api/runs/{run_id}/events") as response:
            assert response.status_code == 200
        await asyncio.sleep(0.05)  # 给服务端释放订阅者的时间
        record = service.run(run_id)
        assert record is not None
        assert service.subscriber_count(record) == 0
        snapshot = (await client.get(f"{base_url}/api/session")).json()

    assert snapshot["status"] == "running"
    gate.set()


async def test_project_run_persists_the_conversation_into_the_project_sessions_dir() -> None:
    """Story 50-3 的 AC1/AC2/AC3：项目内运行把对话写进**该项目**的会话文件，且与 CLI 同库同格式。

    与前两个用例（只核对 ``/api/session`` 的进程内投影）刻意对照：这里真的起了一个带 console 的
    listener，运行走 ``HttpProjectHandler.for_workspace`` 派生的 per-project 运行时，会话文件落在
    **该项目**数据区的 ``data_root/sessions/``（``~/.heagent/projects/<slug>/``；conftest 已把
    HEAGENT_HOME 密封进 tmp）—— 用 ``SessionStore`` 直接读（就是 CLI 的读取路径）。缺省径自 2026-12-08
    起也会写「启动工作区最近会话」（``T-20261208-1`` A1，判据 ``tests/test_http_session_continuity.py``），
    本条仍走项目径，要的是**per-project** 那个落点。
    """
    session_dir = WorkspacePaths.from_root(Path.cwd()).sessions
    provider = _ScriptedProvider([_answer("project answer")])
    config = HttpServerConfig(port=0)
    handler = HttpAgentHandler(provider, get_settings())
    service = HttpRunService(config, handler)
    console = HttpProjectConsole(Path.cwd(), runs=service, handler_factory=handler.for_workspace)
    server = HttpServer(config, version="9.9.9", run_service=service, console=console)
    await server.start()
    task = asyncio.create_task(server.serve_forever())
    base_url = f"http://127.0.0.1:{server.port}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            created = await client.post(f"{base_url}/api/projects/default/runs", json={"prompt": "remember me"})
            assert created.status_code == 201, created.text
            run_id, session_id = created.json()["run_id"], created.json()["session_id"]
            events = await client.get(f"{base_url}/api/runs/{run_id}/events")
            detail = await client.get(f"{base_url}/api/projects/default/sessions/{session_id}")
    finally:
        await server.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=5)

    assert [event for _id, event, _data in _parse_sse(events.text)][-1] == "done"
    assert (session_dir / f"{session_id}.json").exists()
    loaded = SessionStore(str(session_dir)).load(session_id)
    assert [message.content for message in loaded if message.role == Role.USER] == ["remember me"]
    body = detail.json()
    assert [message["text"] for message in body["messages"]] == ["remember me", "project answer"]
    assert (body["run_id"], body["status"]) == (run_id, "completed")


async def test_read_content_is_hidden_from_the_web_but_still_persisted_on_disk() -> None:
    """Story 50-8 R5 / AC9 的「不落盘」那一半：网页收敛**只发生在网页事件桥**。

    AC9 要求「run 结束后检查会话文件…工具结果逐字保留」，而这条在实现报告里只有「模型仍拿到全文」
    的等价证据（``test_read_content_is_hidden_in_web_events_but_still_reaches_the_model``）——
    两者不是一回事（模型侧走 ``state.messages``，会话文件走 ``SessionStore.save``）。这里走**项目内
    运行**（落点是该项目 ``data_root/sessions/``；缺省径自 2026-12-08 起也会写「工作区最近会话」，
    见 ``T-20261208-1`` A1），实测「网页帧空 / 会话文件有全文」。
    """
    sentinel = "SENTINEL-ON-DISK-50-8"
    (Path.cwd() / "note.txt").write_text(sentinel, encoding="utf-8")
    session_dir = WorkspacePaths.from_root(Path.cwd()).sessions
    provider = _ScriptedProvider([_tool_request("file_read", {"path": "note.txt"}), _answer("read it")])
    config = HttpServerConfig(port=0)
    handler = HttpAgentHandler(provider, get_settings())
    service = HttpRunService(config, handler)
    console = HttpProjectConsole(Path.cwd(), runs=service, handler_factory=handler.for_workspace)
    server = HttpServer(config, version="9.9.9", run_service=service, console=console)
    await server.start()
    task = asyncio.create_task(server.serve_forever())
    base_url = f"http://127.0.0.1:{server.port}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            created = await client.post(f"{base_url}/api/projects/default/runs", json={"prompt": "read the note"})
            assert created.status_code == 201, created.text
            run_id, session_id = created.json()["run_id"], created.json()["session_id"]
            frames = _parse_sse((await client.get(f"{base_url}/api/runs/{run_id}/events")).text)
    finally:
        await server.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=5)

    result = next(data for _id, event, data in frames if event == "tool_result")
    assert result["tool_output"] == "", "网页事件流里不得出现读取内容（R5 的收敛点）"
    stored = SessionStore(str(session_dir)).load(session_id)
    assert any(sentinel in (message.content or "") for message in stored if message.role == Role.TOOL), (
        "会话文件必须逐字保留工具结果：网页侧收敛**不落盘**（CLI / 回放仍能读到）"
    )


@pytest.mark.parametrize("failure", [ProviderError, ProviderTimeoutError])
async def test_ai_server_error_is_identifiable_in_stream_and_detail(failure: type[ProviderError]) -> None:
    provider = _ScriptedProvider([failure("server_busy private-upstream-data"), _answer("ok")])
    async with _served(provider) as (base_url, _service), httpx.AsyncClient(timeout=10.0) as client:
        created = await client.post(f"{base_url}/api/runs", json={"prompt": "first"})
        url = f"{base_url}/api/runs/{created.json()['run_id']}"
        events = _parse_sse((await client.get(f"{url}/events")).text)
        detail = (await client.get(url)).json()
        recovered = await _run_prompt(client, base_url, "again")

    assert [kind for _, kind, _ in events].count("error") == 1
    _, kind, payload = events[-1]
    assert kind == "error" and detail["status"] == "failed"
    assert payload["error_code"] == detail["error_code"] == "ai_server_error"
    assert payload["message"] == detail["error"] == "AI 服务调用失败，请稍后重试。"
    assert "private-upstream-data" not in json.dumps([events, detail])
    assert recovered[-1][1] == "done" and "error_code" not in recovered[-1][2]
