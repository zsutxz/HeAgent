"""E89-S09 对照每轮模型实收上下文与同一请求的规则诊断。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest

from heagent.agent.system_prompt import capture_rule_report
from heagent.config import Settings
from tests.test_context_rules import _rule_project, _runtime_loop, _write
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from heagent.pub.types import Message, ProviderResponse, ToolSchema
    from heagent.context.loader import RuleReport

_SEP = "\n\n---\n\n"
_PATHS = "---\npaths: ['src/**/*.py']\n---\n"
_NEAR = "## CLAUDE.md\n\n乙"


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.9") as root:
        _write(root / "src/a.py", "sample")
        yield root


async def _rounds(root: Path, limit: int, *, activate: bool = True) -> list[tuple[str, RuleReport]]:
    systems: list[str] = []
    reports: list[RuleReport] = []
    settings = Settings.model_construct(context_files_max_bytes=limit, context_rules_system_enabled=True)
    loop = _runtime_loop(root, [["src/a.py"]] if activate else [], systems, settings=settings)
    send = loop.provider.send

    async def record(messages: list[Message], *, tools: list[ToolSchema] | None = None) -> ProviderResponse:
        reports.append(report.model_copy())
        return await send(messages, tools=tools)

    with capture_rule_report() as report, patch.object(loop.provider, "send", record):
        await loop.run("go")
    assert len(systems) == (2 if activate else 1)
    rounds = []
    for system, snapshot in zip(systems, reports, strict=True):
        context = system.removeprefix("<project-context>\n").removesuffix("\n</project-context>")
        assert system == f"<project-context>\n{context}\n</project-context>"
        assert snapshot.bytes_used == len(context.encode("utf-8"))
        assert snapshot.limit == limit
        if snapshot.rows:
            assert snapshot.bytes_used <= limit
        rounds.append((context, snapshot))
    return rounds


async def test_pending_counts_separator_but_no_rules_keeps_legacy_output(project: Path) -> None:
    _write(project / "AGENTS.md", "甲")
    _write(project / "CLAUDE.md", "乙")
    far = "## AGENTS.md\n\n甲"
    limit = len((far + _NEAR).encode())
    [(original, report)] = await _rounds(project, limit, activate=False)
    assert original == far + _SEP + _NEAR
    assert report.rows == ()

    _write(project / ".heagent/rules/a.md", _PATHS + "规则")
    (before, pending), (after, active) = await _rounds(project, limit)
    assert before == after == _NEAR
    assert pending.rows == (("project", "a.md", "frontmatter"),)
    assert active.rows == (("project", "a.md", "over_budget"),)


async def test_pending_rejects_partial_context_header(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    long_label = "目" * 400 + "/AGENTS.md"
    monkeypatch.setattr(
        "heagent.context.loader._label", lambda _directory, rel, _root: long_label if rel == "AGENTS.md" else rel
    )
    _write(project / "AGENTS.md", "远端")
    _write(project / "CLAUDE.md", "乙")
    _write(project / ".heagent/rules/a.md", _PATHS + "规则")
    (before, pending), (after, active) = await _rounds(project, 1100)
    assert before == _NEAR
    assert after == "## project rules/a.md\n\n规则" + _SEP + _NEAR
    assert pending.rows == (("project", "a.md", "frontmatter"),)
    assert active.rows == (("project", "a.md", "loaded"),)


@pytest.mark.parametrize("short", [0, 1])
async def test_pending_omission_note_boundary(project: Path, short: int) -> None:
    _write(project / "AGENTS.md", "甲" * 1000)
    _write(project / "CLAUDE.md", "乙")
    _write(project / ".heagent/rules/a.md", _PATHS + "规则")
    note = "(context files omitted: 1 — CONTEXT_FILES_MAX_BYTES={} exhausted; raise the budget to include: AGENTS.md)"
    limit = len((_NEAR + _SEP + note.format(100)).encode()) - short
    (before, pending), (after, active) = await _rounds(project, limit)
    assert pending.rows == (("project", "a.md", "frontmatter"),)
    if short:
        assert before == _NEAR
        assert after == "## project rules/a.md\n\n规则" + _SEP + _NEAR
        assert active.rows == (("project", "a.md", "loaded"),)
    else:
        assert before == after == _NEAR + _SEP + note.format(limit)
        assert active.bytes_used == limit
        assert active.rows == (("project", "a.md", "over_budget"),)


@pytest.mark.parametrize("short", [0, 1])
async def test_activation_reselects_by_source_then_relative_path(project: Path, short: int) -> None:
    _write(project / "CLAUDE.md", "乙")
    rules = project / ".heagent/rules"
    _write(rules / "z.md", "常驻")
    _write(rules / "a.md", _PATHS + "条件")
    _write(project.parent / "home/rules/0.md", "系统")
    first = "## project rules/a.md\n\n条件"
    last = "## project rules/z.md\n\n常驻"
    system = "## system rules/0.md\n\n系统"
    limit = len((first + _SEP + _NEAR).encode()) - short
    (before, pending), (after, active) = await _rounds(project, limit)
    assert before == (system if short else last) + _SEP + _NEAR
    assert after == (system if short else first) + _SEP + _NEAR
    assert pending.bytes_used == active.bytes_used == limit
    system_status = "loaded" if short else "over_budget"
    project_status = "over_budget" if short else "loaded"
    assert set(pending.rows) == {
        ("project", "a.md", "frontmatter"),
        ("project", "z.md", project_status),
        ("system", "0.md", system_status),
    }
    assert set(active.rows) == {
        ("project", "a.md", project_status),
        ("project", "z.md", "over_budget"),
        ("system", "0.md", system_status),
    }


@pytest.mark.parametrize("body", ["", " \n\t", _PATHS + " \n"])
async def test_empty_project_body_shadows_without_spending_header(project: Path, body: str) -> None:
    _write(project.parent / "home/rules/a.md", "隐藏")
    _write(project / ".heagent/rules/a.md", body)
    _write(project / ".heagent/rules/z.md", "保留")
    expected = "## project rules/z.md\n\n保留"
    rounds = await _rounds(project, len(expected.encode()))
    for index, (context, report) in enumerate(rounds):
        assert context == expected
        reason = "frontmatter" if index == 0 and body.startswith(_PATHS) else "empty"
        assert set(report.rows) == {
            ("project", "a.md", reason),
            ("system", "a.md", "shadowed"),
            ("project", "z.md", "loaded"),
        }
