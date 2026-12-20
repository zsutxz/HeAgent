"""从实际模型输入核对恢复、清窗及同请求内的规则快照。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest

from heagent.agent.system_prompt import rule_request
from heagent.cli.rules_command import RulesCommand
from heagent.config import Settings
from heagent.context import loader
from heagent.engine.store import RunSnapshot
from heagent.pub.exceptions import ProviderTimeoutError
from heagent.pub.types import Message, Role
from tests.test_context_rules import _reset_on_iteration, _rule_project, _runtime_loop, _write

if TYPE_CHECKING:
    from pathlib import Path

    from heagent.agent.loop import AgentLoop
    from heagent.pub.types import ProviderResponse

_HEADER = "---\npaths: ['src/**/*.py']\n---\n"
_PREFIX = "CUSTOM\n示例格式如下：\n<project-context>\n示例内容\n</project-context>\nKEEP_CUSTOM"
_SUFFIX = "<memory>\nKEEP_ME\n</project-context>\n\nTAIL\n</memory>"
_SUMMARY = "[Progress summary]\n已完成第一步"


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.12") as root:
        _write(root / "src/a.py", "sample")
        yield root


async def _resume(loop: AgentLoop, streaming: bool, *, summary: bool = True, old_rule: bool = True) -> None:
    context = loop._ensure_run_context(session_id=None)
    if summary:
        context.metadata["progress_summary"] = "已完成第一步"
    system = (
        f"{_PREFIX}\n\n<project-context>\n## project rules/base.md\n\nOLD\n"
        f"</project-context>\nOLD_TAIL\n</project-context>\n\n{_SUFFIX}"
    )
    if not old_rule:
        system = "CUSTOM"
    snapshot = RunSnapshot(
        context=context,
        prompt="go",
        system=system,
        messages=[Message(role=Role.SYSTEM, content=system), Message(role=Role.USER, content="go")],
    )
    await loop.engine.run_store.save(snapshot)
    if streaming:
        async for _ in loop.resume_stream(context.run_id):
            pass
    else:
        await loop.resume(context.run_id)


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("summary", [False, True])
async def test_resume_rules(project: Path, streaming: bool, summary: bool) -> None:
    _write(project / ".heagent/rules/base.md", "BASE_ONLY")
    _write(project / ".heagent/rules/python.md", _HEADER + "PY_ONLY")
    systems: list[str] = []
    loop = _runtime_loop(project, [["../src/out.py"], ["docs/a.md"], ["src/a.py"], ["src/a.py"]], systems)
    await _resume(loop, streaming, summary=summary)
    assert [s.count("PY_ONLY") for s in systems] == [0, 0, 0, 1, 1]
    for system in systems:
        assert system.count(_SUMMARY) == int(summary)
        assert system.count(_PREFIX) == 1
        assert system.count("TAIL") == system.count("BASE_ONLY") == 1
        assert _SUFFIX in system
        assert system.count("<project-context>") == 2 and "OLD" not in system


@pytest.mark.parametrize("mixed", [False, True])
async def test_reset_report(project: Path, monkeypatch: pytest.MonkeyPatch, mixed: bool) -> None:
    _write(project / ".heagent/rules/base.md", "常驻")
    if mixed:
        _write(project / ".heagent/rules/python.md", _HEADER + "PY_ONLY")
    systems: list[str] = []
    settings = Settings.model_construct(context_files_max_bytes=2048)
    loop = _runtime_loop(project, [["src/a.py"], ["src/a.py"], ["docs/a.md"]], systems, settings=settings)
    _reset_on_iteration(loop, monkeypatch, 1)
    command = RulesCommand()
    with command.request():
        await loop.run("go", system="CUSTOM")
    assert len(systems) == 4 and systems[1] == systems[2] == systems[3]
    assert systems[1].count(_SUMMARY) == systems[1].count("常驻") == systems[1].count("CUSTOM") == 1
    assert systems[1].count("PY_ONLY") == int(mixed)
    report = command.report
    assert report is not None and report.state == "enabled" and report.limit == 2048
    rows = [("project", "base.md", "loaded")]
    if mixed:
        rows.append(("project", "python.md", "loaded"))
    assert report.rows == tuple(rows)
    body = systems[1].split("<project-context>\n")[1].split("\n</project-context>")[0]
    assert report.bytes_used == len(body.encode()) <= report.limit


async def test_without_rules(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    systems: list[str] = []
    loop = _runtime_loop(project, [], systems)
    await _resume(loop, False, old_rule=False)
    assert systems == [_SUMMARY]
    await _resume(loop, True, summary=False, old_rule=False)
    assert systems[-1] == "CUSTOM"
    await _resume(loop, False, summary=False)
    assert systems[-1] == _PREFIX + "\n\n" + _SUFFIX
    systems.clear()
    loop = _runtime_loop(project, [["src/a.py"]], systems)
    _reset_on_iteration(loop, monkeypatch, 1)
    await loop.run("go", system="CUSTOM")
    assert systems == ["CUSTOM", _SUMMARY]


async def test_snapshot_refresh_and_isolation(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rules = project / ".heagent/rules"
    _write(rules / "python.md", _HEADER + "ORIGINAL")
    _write(rules / "delete.md", _HEADER + "DELETED")
    systems: list[str] = []
    batches = [["src/a.py"], ["src/a.py"], ["docs/a.md"]]
    consumed: list[set[Path]] = []
    refresh = loader.refresh_rules

    def record(bundle: loader.ContextBundle, root: Path, settings: Settings, paths: set[Path]) -> None:
        consumed.append(paths.copy())
        refresh(bundle, root, settings, paths)

    monkeypatch.setattr(loader, "refresh_rules", record)
    loop = _runtime_loop(project, batches, systems)
    send = loop.provider.send

    async def edit(messages: list[Message], **kwargs: object) -> ProviderResponse:
        request = rule_request.get()
        assert request is not None and not request.paths
        if not systems:
            _write(rules / "python.md", _HEADER + "MODIFIED")
            (rules / "delete.md").unlink()
            _write(rules / "add.md", _HEADER + "ADDED")
        return await send(messages, **kwargs)

    monkeypatch.setattr(loop.provider, "send", edit)
    await loop.run("go")
    assert consumed == [{project / "src/a.py"}, {project / "docs/a.md"}]
    assert systems[0] == "" and systems[1] == systems[2] == systems[3]
    assert systems[1].count("ORIGINAL") == systems[1].count("DELETED") == 1
    assert "MODIFIED" not in systems[1] and "ADDED" not in systems[1]
    batches.append(["src/a.py"])
    await loop.run("again")
    assert systems[-2] == "" and systems[-1].count("MODIFIED") == systems[-1].count("ADDED") == 1
    assert "DELETED" not in systems[-1] and "ORIGINAL" not in systems[-1]
    other = project.parent / "other"
    (other / ".git").mkdir(parents=True)
    _write(other / ".heagent/rules/python.md", _HEADER + "OTHER_ONLY")
    _write(other / "src/a.py", "other")
    await _runtime_loop(other, [["src/a.py"]], systems).run("other")
    assert systems[-2] == "" and systems[-1].count("OTHER_ONLY") == 1 and "MODIFIED" not in systems[-1]


@pytest.mark.parametrize("fallback", [False, True])
async def test_retry_and_stream_fallback(project: Path, monkeypatch: pytest.MonkeyPatch, fallback: bool) -> None:
    _write(project / ".heagent/rules/python.md", _HEADER + "PY_ONLY")
    systems: list[str] = []
    loop = _runtime_loop(project, [["src/a.py"]], systems)
    send = loop.provider.send

    async def retry(messages: list[Message], **kwargs: object) -> ProviderResponse:
        response = await send(messages, **kwargs)
        if len(systems) == 2:
            raise ProviderTimeoutError("timeout")
        return response

    async def stream(messages: list[Message], **kwargs: object) -> AsyncIterator[ProviderResponse]:
        response = await send(messages, **kwargs)
        yield response if response.tool_calls else response.model_copy(update={"content": ""})

    if fallback:
        monkeypatch.setattr(loop.provider, "stream", stream)
        async for _ in loop.run_stream("go"):
            pass
    else:
        monkeypatch.setattr("heagent.providers.retry._pause_before_retry", AsyncMock())
        monkeypatch.setattr(loop.provider, "send", retry)
        await loop.run("go")
    assert systems[0] == "" and systems[1].count("PY_ONLY") == 1 and systems[1:] == [systems[1]] * 2


async def test_cancel_after_activation(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(project / ".heagent/rules/python.md", _HEADER + "PY_ONLY")
    systems: list[str] = []
    loop = _runtime_loop(project, [["src/a.py"]], systems)
    send = loop.provider.send

    async def cancel(messages: list[Message], **kwargs: object) -> ProviderResponse:
        response = await send(messages, **kwargs)
        if len(systems) == 2:
            raise asyncio.CancelledError
        return response

    monkeypatch.setattr(loop.provider, "send", cancel)
    command = RulesCommand()
    with pytest.raises(asyncio.CancelledError), command.request():
        await loop.run("go")
    assert command.report is None and rule_request.get() is None
    await loop.run("new")
    assert [s.count("PY_ONLY") for s in systems] == [0, 1, 0]


@pytest.mark.parametrize("initial", [False, True])
async def test_resume_generated_snapshot_with_literal_project(project: Path, initial: bool) -> None:
    from heagent.engine.context import RunStatus

    example = "<project-context>\n## project rules/example.md\n\nEXAMPLE\n</project-context>"
    custom = f"前言\n\n{example}\n\nKEEP_CUSTOM"
    path = project / ".heagent/rules/base.md"
    if initial:
        _write(path, "OLD")
    systems: list[str] = []
    loop = _runtime_loop(project, [], systems)
    await loop.run("go", system=custom)
    assert loop.last_run_context is not None
    snapshot = await loop.engine.run_store.load(loop.last_run_context.run_id)
    assert snapshot is not None
    snapshot.context.status = RunStatus.FAILED
    snapshot.final_answer = None
    await loop.engine.run_store.save(snapshot)
    _write(path, "NEW")
    await loop.resume(snapshot.context.run_id)
    assert systems[-1] == custom + "\n\n<project-context>\n## project rules/base.md\n\nNEW\n</project-context>"


@pytest.mark.parametrize("streaming", [False, True])
async def test_resume_deleted_active_rule(project: Path, streaming: bool) -> None:
    from heagent.engine.context import RunStatus

    custom = "前言\n\n<project-context>\n## 示例\n\nEXAMPLE\n</project-context>\nKEEP_CUSTOM"
    path = project / ".heagent/rules/python.md"
    _write(path, _HEADER + "EXPIRED")
    systems: list[str] = []
    loop = _runtime_loop(project, [["src/a.py"]], systems)
    await loop.run("go", system=custom)
    assert systems[0] == custom and "EXPIRED" in systems[1]
    assert loop.last_run_context is not None
    snapshot = await loop.engine.run_store.load(loop.last_run_context.run_id)
    assert snapshot is not None
    snapshot.context.status = RunStatus.FAILED
    snapshot.final_answer = None
    await loop.engine.run_store.save(snapshot)
    path.unlink()
    if streaming:
        async for _ in loop.resume_stream(snapshot.context.run_id):
            pass
    else:
        await loop.resume(snapshot.context.run_id)
    assert systems[2:] == [custom]
