"""E90-S05 按上次请求的实际预算结果查询项目文件。"""

from __future__ import annotations

from pathlib import Path

import pytest

from heagent.agent.system_prompt import build_system_prompt, discard_rule_report
from heagent.cli import interactive, rules_command
from heagent.cli.rules_command import RulesCommand
from heagent.cli.slash import SlashRegistry
from heagent.config import Settings
from heagent.context import loader


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
    root = tmp_path / "project"
    (root / ".git").mkdir(parents=True)
    return root


def _prompt(work: Path, settings: Settings) -> str:
    prompt = build_system_prompt(
        None, "请求", soul=None, context_dir=str(work), skills=None, facts=None, profile=None, settings=settings
    )
    return prompt or ""


async def _query(command: RulesCommand, capsys: pytest.CaptureFixture[str]) -> str:
    registry = SlashRegistry()
    command.register(registry)
    assert await interactive._handle_slash("/rules", registry)
    return capsys.readouterr().err


@pytest.mark.parametrize(
    ("limit", "agents_status"),
    [(8192, "完整 [complete]"), (1536, "截断 [truncated]"), (512, "已省略，字节预算不足 [over_budget]")],
)
async def test_snapshot_matches_prompt_and_survives_edits(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], limit: int, agents_status: str
) -> None:
    work = project / "sub"
    work.mkdir()
    agents = work / "AGENTS.md"
    claude = work / "CLAUDE.md"
    agents.write_text("开头秘密" + "长" * 1500 + "结尾秘密", encoding="utf-8")
    claude.write_text("短文秘密", encoding="utf-8")
    settings = Settings.model_construct(context_files_max_bytes=limit)
    command = RulesCommand()
    original = _prompt(work, settings)
    with command.request():
        prompt = _prompt(work, settings)
    assert prompt == original
    assert "## sub/CLAUDE.md\n\n短文秘密" in prompt
    assert ("## sub/AGENTS.md\n\n开头秘密" in prompt) == (limit != 512)
    assert ("结尾秘密" in prompt) == (limit == 8192)
    assert ("(truncated" in prompt) == (limit == 1536)
    assert command.report is not None
    context = prompt.removeprefix("<project-context>\n").removesuffix("\n</project-context>")
    assert command.report.bytes_used == len(context.encode())
    assert command.report.limit == limit
    assert not command.report.rows
    first = await _query(command, capsys)
    expected = [f"项目文件 'sub/AGENTS.md'  {agents_status}", "项目文件 'sub/CLAUDE.md'  完整 [complete]"]
    if limit == 512:
        expected.reverse()  # 已纳入文件在前，随后列出省略项。
    assert [line for line in first.splitlines() if line.startswith("项目文件 ")] == expected
    diagnostics = first + command.report.model_dump_json() + repr(command.report)
    assert "秘密" not in diagnostics and str(project) not in diagnostics

    agents.write_text("变更秘密", encoding="utf-8")
    claude.unlink()
    (project / "AGENTS.md").write_text("新文件秘密", encoding="utf-8")

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("查询快照时不应重新扫描或读取文件")

    with monkeypatch.context() as guard:
        guard.setattr(loader, "collect_context_files", forbidden)
        guard.setattr(loader, "discover_rules", forbidden)
        guard.setattr(rules_command, "discover_rules", forbidden)
        guard.setattr(loader, "_read_text", forbidden)
        guard.setattr(Path, "read_text", forbidden)
        assert await _query(command, capsys) == first


@pytest.mark.parametrize("limit", [1, 4096])
def test_user_file_excluded_even_when_omitted(project: Path, limit: int) -> None:
    home = project.parent / "user"
    (home / ".heagent").mkdir(parents=True)
    (home / ".heagent/AGENTS.md").write_text("用户秘密", encoding="utf-8")
    (project / "AGENTS.md").write_text("项目秘密", encoding="utf-8")
    report = loader.RuleReport()
    text = loader.load_context_files(str(project), home=home, user_level=True, max_bytes=limit, report=report)
    assert ("用户秘密" in (text or "")) == (limit == 4096)
    assert report.project_files == (("AGENTS.md", "complete" if limit == 4096 else "over_budget"),)


@pytest.mark.parametrize(("limit", "status"), [(4096, "complete"), (512, "over_budget")])
def test_literal_tilde_project_shares_user_label(project: Path, limit: int, status: str) -> None:
    home = project.parent / "user"
    work = project / "~" / ".heagent"
    (home / ".heagent").mkdir(parents=True)
    work.mkdir(parents=True)
    (home / ".heagent/AGENTS.md").write_text("用户正文", encoding="utf-8")
    (work / "AGENTS.md").write_text("项目正文" * 100, encoding="utf-8")
    settings = Settings.model_construct(context_files_max_bytes=limit)
    bundle = loader.collect_context_files(str(work), home=home, user_level=True, settings=settings)
    report = loader.RuleReport()
    text = loader.render_context(bundle, report) or ""
    assert "用户正文" in text
    assert ("项目正文" in text) == (status == "complete")
    expected = (("~/.heagent/AGENTS.md", status),)
    assert report.project_files == expected

    loader.refresh_rules(bundle, work, settings, {work / "main.py"})
    refreshed = loader.RuleReport()
    loader.render_context(bundle, refreshed)
    assert refreshed.project_files == expected


async def test_snapshot_escapes_control_characters(capsys: pytest.CaptureFixture[str]) -> None:
    command = RulesCommand()
    label = "sub\n\x1b[31m/AGENTS.md"
    command.report = loader.RuleReport(state="enabled", project_files=((label, "complete"),))
    output = await _query(command, capsys)
    assert repr(label) in output and label not in output


async def test_discard_clears_previous_and_current_files(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    command = RulesCommand()
    settings = Settings.model_construct()
    initial = await _query(command, capsys)
    assert "尚无请求记录" in initial
    (project / "AGENTS.md").write_text("旧正文", encoding="utf-8")
    with command.request():
        assert "旧正文" in _prompt(project, settings)
    assert "AGENTS.md" in await _query(command, capsys)
    (project / "AGENTS.md").rename(project / "CLAUDE.md")
    with command.request():
        assert "CLAUDE.md" in _prompt(project, settings)
        discard_rule_report()
    assert command.report is None
    assert await _query(command, capsys) == initial
    with command.request():
        _prompt(project, Settings.model_construct(context_files_enabled=False))
    disabled = await _query(command, capsys)
    assert "上下文已禁用" in disabled and ".md" not in disabled
