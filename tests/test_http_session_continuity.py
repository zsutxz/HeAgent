"""默认径的会话连续性（T-20261208-1 A1）：不带 ``session_id`` 的提交也续上文。

三条口径（判据只钉这三条，不重测会话落盘本身的合并语义）：

1. **连续性靠会话落盘**：WS / ``POST /api/runs`` 的缺省径连续提交两次，第二次的 provider
   **首调**里必须出现第一轮的 assistant 文本——用记录型替身量「模型看到了什么」，不用
   「第二轮答得对」（那可以靠猜）或「盘上最后有内容」（那可能是别处写的）。
2. **两个断点各自被钉住**（改回原样必须转红）：
   - 断点一 = ``HttpAgentHandler.__call__`` 不解析会话 ⇒ ``test_the_default_path_resolves_a_session_id``
     的 spy 不被调用、会话文件不出现；
   - 断点二 = ``HttpAgentHandler`` 不自建 ``SessionStore`` ⇒ ``test_the_handler_builds_its_own_session_store``
     直接断言落点，而上面那条端到端例也随之转红（``loop.session`` 为 ``None`` 就不读也不写）。
3. **可观测**：``run_started.details`` 的流式路径也带 ``session_id``（恢复路径的键集由
   ``tests/test_auto_resume_contract.py`` 单独钉住，本文件不碰）。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("starlette")

from heagent.cli import http_console
from heagent.cli.http_console import HttpAgentHandler
from heagent.config import Settings
from heagent.context.session import SessionStore
from heagent.network.http_server import HttpRunService, HttpServerConfig
from heagent.pub.types import Message, ProviderResponse, TokenUsage
from heagent.providers.base import ProviderMetadata


def _answer(text: str) -> ProviderResponse:
    return ProviderResponse(
        content=text,
        usage=TokenUsage(prompt_tokens=2, completion_tokens=3, total_tokens=5),
        model="stub-1",
        finish_reason="stop",
    )


class _RecordingProvider:
    """按脚本应答，并记录每次调用看到的完整消息（记录型替身：量「模型看到了什么」）。"""

    def __init__(self, script: list[ProviderResponse]) -> None:
        self._script = script
        self.calls = 0
        self.seen: list[list[Message]] = []

    def _next(self) -> ProviderResponse:
        item = self._script[min(self.calls, len(self._script) - 1)]
        self.calls += 1
        return item

    async def send(self, messages: list[Message], *, tools: list[Any] | None = None) -> ProviderResponse:
        self.seen.append([message.model_copy(deep=True) for message in messages])
        return self._next()

    async def stream(self, messages: list[Message], *, tools: list[Any] | None = None) -> Any:
        # 运行入口走 ``run_stream`` ⇒ 这条路径必须覆盖，否则看到的全是空表。
        self.seen.append([message.model_copy(deep=True) for message in messages])
        yield self._next()

    def get_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(name="stub", model="stub")


def _handler(provider: Any, workspace: Path) -> HttpAgentHandler:
    """缺省装配：不传 ``session_store``（与 ``cli/http.py``、``cli/interactive.py`` 两处同形）。

    ``sandbox_backend="passthrough"`` 只压住仓库 ``.env`` 的 docker 档（本文件不断言沙箱隔离，
    不要每例探一次 daemon），与会话连续性无关。
    """
    return HttpAgentHandler(
        provider, Settings(_env_file=None), workspace_root=workspace, sandbox_backend="passthrough"
    )


def _session_files(handler: HttpAgentHandler) -> list[Path]:
    return sorted(handler.paths.sessions.glob("*.json"))


async def _wait_terminal(service: HttpRunService, run_id: str, *, budget: float = 30.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget
    while loop.time() < deadline:
        record = service.run(run_id)
        if record is not None and record.is_terminal:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"run {run_id} did not finish within {budget}s")


async def _submit_and_wait(service: HttpRunService, prompt: str) -> str:
    record = await service.start_run(prompt)
    await _wait_terminal(service, record.run_id)
    return record.run_id


@pytest.mark.asyncio
async def test_the_default_path_inherits_the_previous_round(tmp_path: Path) -> None:
    """缺省径连发两问：第二问的 provider 首调里带着第一问的回答（断点一 + 断点二都要求成立）。"""
    provider = _RecordingProvider([_answer("记住了：你叫阿甘"), _answer("你叫阿甘")])
    handler = _handler(provider, tmp_path)
    service = HttpRunService(HttpServerConfig(port=0), handler)
    try:
        await _submit_and_wait(service, "我叫阿甘，记住")
        second_round_start = len(provider.seen)
        await _submit_and_wait(service, "我叫什么")
    finally:
        await service.close()

    assert second_round_start >= 1, "第一问一次 provider 都没打 ⇒ 夹具本身不成立"
    second_round = provider.seen[second_round_start]
    assert any("记住了：你叫阿甘" in message.content for message in second_round), (
        "第二问的首调里没有第一问的回答 ⇒ 缺省径没续上文"
    )
    assert any("我叫阿甘，记住" in message.content for message in second_round), "第一问的 prompt 也没被带回来"
    files = _session_files(handler)
    assert len(files) == 1, f"两问应落在同一条会话上，实际 {[path.name for path in files]}"


def test_the_handler_builds_its_own_session_store(tmp_path: Path) -> None:
    """断点二：未注入 ``session_store`` 时 handler 自建一个，落点 = 该工作区的 ``paths.sessions``。

    注入时仍以注入的为准（``for_workspace`` 派生径必须能指定各项目自己的存储）。
    """
    handler = _handler(_RecordingProvider([_answer("ok")]), tmp_path)
    assert handler.session_store is not None, "自建缺失 ⇒ loop.session 为 None ⇒ 既不读历史也不落盘"
    assert Path(str(handler.session_store._base)) == handler.paths.sessions  # noqa: SLF001 - 落点即契约
    assert handler.new_loop().session is handler.session_store, "新 loop 必须绑到这个存储上"

    injected = SessionStore(str(tmp_path / "injected-sessions"))
    overridden = HttpAgentHandler(
        _RecordingProvider([_answer("ok")]), Settings(_env_file=None), workspace_root=tmp_path, session_store=injected
    )
    assert overridden.session_store is injected


@pytest.mark.asyncio
async def test_the_default_path_resolves_a_session_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """断点一：``__call__`` 必须把 ``None`` 解成一个会话 id 并真的传进 ``run_stream``。

    注入反证：把解析结果换成固定 id 后，盘上必须出现同名会话文件——不解析（原样把 ``None``
    传下去）则 spy 一次都不会被调用、文件也不会出现。
    """
    provider = _RecordingProvider([_answer("ok")])
    handler = _handler(provider, tmp_path)
    service = HttpRunService(HttpServerConfig(port=0), handler)
    calls: list[tuple[Any, str | None]] = []

    def spy(sessions: SessionStore, requested: str | None) -> str:
        calls.append((sessions, requested))
        return "a1seam"

    monkeypatch.setattr(http_console, "resolve_session", spy)
    try:
        await _submit_and_wait(service, "一句话就够")
    finally:
        await service.close()

    assert calls == [(handler.session_store, None)], "缺省径必须以 None 请求解析（且只解一次）"
    assert (handler.paths.sessions / "a1seam.json").exists(), "解析出的 id 没进 run_stream ⇒ 会话没落盘"


@pytest.mark.asyncio
async def test_run_started_details_carry_the_session_id_on_the_stream_path(tmp_path: Path) -> None:
    """流式路径的 ``run_started.details`` 带 ``session_id``（此前只有 ``{"stream": True}``）。"""
    provider = _RecordingProvider([_answer("ok")])
    handler = _handler(provider, tmp_path)
    service = HttpRunService(HttpServerConfig(port=0), handler)
    try:
        await _submit_and_wait(service, "记一条")
    finally:
        await service.close()

    started = [event for event in handler.engine.events.recent_events if event.event_type == "run_started"]
    assert len(started) == 1, "默认径一次提交只该发一条 run_started"
    details = started[0].details
    assert details["stream"] is True, "流式标记仍在（既有键不改语义）"
    files = _session_files(handler)
    assert len(files) == 1
    assert details["session_id"] == files[0].stem, "details 里的 session_id 必须就是落盘那条会话"
