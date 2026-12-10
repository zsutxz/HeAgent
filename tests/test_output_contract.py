"""输出契约纯函数（E86-S02 / R2 · R4）。

只测 ``agent/output_contract.py`` 的三个纯函数：不跑 run、不碰 provider、不写盘。判据要钉住四件事：

1. **正常提取**：``<tag>`` 之间的 JSON 能取到，取**最后一段**（一次回答里模型可能先举例再交付）；
2. **缺失 / 坏**：没有标签、JSON 坏、顶层不是对象 ⇒ 一律 ``None``（不抛——格式不合规是常态）；
3. **schema 判定**：缺键 / `tag` 空 / `payload` 为 null / `declared_paths` 形状错都进问题清单；
4. **完成标记只看尾巴**：中段的同名提及不触发，结尾 200 字符内命中才返回 marker，空 marker 零扫描。
"""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from heagent.agent.loop import AgentLoop
from heagent.agent.output_contract import detect_marker, extract_tagged_json, validate_payload
from heagent.config import reset_settings
from heagent.engine import EngineContainer, RunStatus
from heagent.engine.store import RunStore
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage


def test_extract_takes_the_last_tagged_block() -> None:
    """正常：标签块里的 JSON 能取到；同名块取**最后一段**（先举例后交付的模型不吃亏）。"""
    example = '<result>{"tag": "demo", "payload": {}}</result>'
    delivered = '<result>{"tag": "done", "payload": {"x": 1}}</result>'
    text = f"先给个例子：{example}\n交付：{delivered}"

    payload = extract_tagged_json(text, "result")

    assert payload == {"tag": "done", "payload": {"x": 1}}


def test_extract_strips_a_code_fence() -> None:
    """模型最常见的「多此一举」：块里套 ```json 围栏——去掉围栏后照样解析。"""
    text = '<result>\n```json\n{"tag": "done", "payload": {}}\n```\n</result>'

    assert extract_tagged_json(text, "result") == {"tag": "done", "payload": {}}


@pytest.mark.parametrize(
    ("text", "tag"),
    [
        ("这条回答没有标签", "result"),  # 缺标签
        ("<result>不是 JSON</result>", "result"),  # JSON 坏
        ('<result>["列表不是对象"]</result>', "result"),  # 顶层非对象
        ('<result>{"tag": "done"}</result>', ""),  # 关闭档：tag 空 ⇒ 零扫描
    ],
)
def test_extract_returns_none_on_bad_input(text: str, tag: str) -> None:
    """缺失 / 坏 JSON / 顶层非对象 / 空 tag ⇒ ``None``，且**不抛**。"""
    assert extract_tagged_json(text, tag) is None


def test_validate_payload_accepts_a_well_formed_payload() -> None:
    """合规：``tag`` 非空 + ``payload`` 存在 + ``declared_paths`` 是字符串列表。"""
    assert validate_payload({"tag": "done", "payload": {"declared_paths": [".heagent/tmp/a"]}}) == []


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        ({"payload": {}}, "missing keys: tag"),  # 缺 tag
        ({"tag": "done"}, "missing keys: payload"),  # 缺 payload
        ({"tag": "  ", "payload": {}}, "tag must be a non-empty string"),  # tag 空串
        ({"tag": "done", "payload": None}, "payload must not be null"),  # payload 为 null
        ({"tag": "done", "payload": {"declared_paths": "a,b"}}, "declared_paths must be a list of strings"),
    ],
)
def test_validate_payload_reports_each_violation(payload: dict[str, Any], fragment: str) -> None:
    """逐条违规都进问题清单（重问时把清单喂给模型，所以要具体）。"""
    problems = validate_payload(payload)

    assert problems, f"违规没被发现：{payload!r}"
    assert any(fragment in problem for problem in problems), problems


def test_detect_marker_only_looks_at_the_tail() -> None:
    """完成标记只看结尾 200 字符：中段提及不触发，结尾命中才返回 marker。"""
    buried = "等拿到 DONE 之后再继续。" + "…" * 200 + "还有别的事要问。"
    assert detect_marker(buried, "DONE") is None

    assert detect_marker("剩下的你自己决定。\nDONE", "DONE") == "DONE"


@pytest.mark.parametrize(("text", "marker"), [("DONE", ""), ("", "DONE")])
def test_detect_marker_is_a_no_op_when_either_side_is_empty(text: str, marker: str) -> None:
    """空 marker（关闭档）或空文本 ⇒ ``None``（零扫描）。"""
    assert detect_marker(text, marker) is None


# ── 86.3（E86 R2 / R3）：run 内重问接线 + `structured_output` 落快照 ────────────────────────
#
# 三例钉住接线语义：重试一次成功 / 重试耗尽仍 COMPLETED / 关闭档零额外调用与零额外日志。


class _ScriptedProvider:
    """按脚本逐次返回；记录每次调用的消息尾（用来判「纠正消息有没有真的发出去」）。"""

    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        self.calls: list[list[Message]] = []

    async def send(self, messages: Any, *, tools: Any = None) -> ProviderResponse:
        self.calls.append([message.model_copy(deep=True) for message in messages])
        text = self._replies.pop(0) if self._replies else "no more replies"
        return ProviderResponse(
            content=text,
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="stop",
        )

    async def stream(self, messages: Any, *, tools: Any = None) -> Any:
        yield await self.send(messages, tools=tools)

    def get_metadata(self) -> Any:
        from heagent.providers.base import ProviderMetadata

        return ProviderMetadata(name="stub", model="stub")


async def _run(tmp_path: Any, provider: _ScriptedProvider) -> Any:
    """跑一次真 run（无工具、单轮）并读回快照。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    engine = EngineContainer(run_store=store, workspace_root=str(tmp_path))
    loop = AgentLoop(provider, engine=engine, context_dir=str(tmp_path), max_iterations=3)
    await loop.run("汇报一下")
    snapshot = await store.load(loop.last_run_context.run_id)
    assert snapshot is not None
    return snapshot, loop


def _tagged(payload: dict[str, Any] | None = None) -> str:
    body = json.dumps({"tag": "done", "payload": payload or {}})
    return f"<result>{body}</result>"


async def test_output_contract_retries_once_then_persists(tmp_path: Any, monkeypatch: Any) -> None:
    """第一次没给标签 ⇒ 追加纠正消息重问；第二次合规 ⇒ payload 落快照、`final_answer` 是第二次的回答。"""
    monkeypatch.setenv("OUTPUT_TAG", "result")
    monkeypatch.setenv("OUTPUT_MAX_RETRIES", "1")
    reset_settings()
    try:
        provider = _ScriptedProvider(["这次忘了给标签", _tagged({"declared_paths": [".heagent/tmp/a"]})])
        snapshot, loop = await _run(tmp_path, provider)
    finally:
        reset_settings()

    assert len(provider.calls) == 2, "重问没有真的发出去"
    assert snapshot.structured_output == {"tag": "done", "payload": {"declared_paths": [".heagent/tmp/a"]}}
    assert snapshot.context.status is RunStatus.COMPLETED
    correction = [m for m in provider.calls[1] if m.role is Role.USER][-1]
    assert "输出契约" in correction.content and "<result>" in correction.content
    # 重问**不算新迭代**：它是同一轮里的格式纠正，不推进 `iteration`（否则迭代预算会被格式问题吃掉）
    assert loop.last_iteration == 1


async def test_output_contract_exhausted_keeps_the_run_completed(tmp_path: Any, caplog: Any, monkeypatch: Any) -> None:
    """预算用完仍不合规 ⇒ `structured_output is None` + WARNING，run 照常 COMPLETED（不升级成失败）。"""
    monkeypatch.setenv("OUTPUT_TAG", "result")
    monkeypatch.setenv("OUTPUT_MAX_RETRIES", "0")
    reset_settings()
    try:
        with caplog.at_level(logging.WARNING, logger="heagent.agent.run_lifecycle"):
            snapshot, _ = await _run(tmp_path, _ScriptedProvider(["还是没给标签"]))
    finally:
        reset_settings()

    assert snapshot.structured_output is None
    assert snapshot.context.status is RunStatus.COMPLETED
    assert any("output contract unmet" in record.getMessage() for record in caplog.records)


async def test_output_contract_disabled_costs_nothing(tmp_path: Any, caplog: Any, monkeypatch: Any) -> None:
    """关闭档（`output_tag` 空）：一次 provider 调用、零纠正消息、零契约日志行（R3 的成对回归）。"""
    import logging

    monkeypatch.delenv("OUTPUT_TAG", raising=False)
    reset_settings()
    try:
        provider = _ScriptedProvider(["普通回答"])
        with caplog.at_level(logging.WARNING, logger="heagent.agent.run_lifecycle"):
            snapshot, _ = await _run(tmp_path, provider)
    finally:
        reset_settings()

    assert len(provider.calls) == 1
    assert snapshot.structured_output is None
    assert snapshot.messages and all("输出契约" not in (message.content or "") for message in snapshot.messages)
    assert not any("output contract" in record.getMessage() for record in caplog.records)
