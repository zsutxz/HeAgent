"""E89 规则发现、合并、常驻注入及原上下文兼容性。"""

from __future__ import annotations

import asyncio
import errno
import multiprocessing
import sys
from collections.abc import AsyncIterator, Iterator
from contextlib import aclosing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock

import pytest
from click.testing import CliRunner

from heagent.agent.system_prompt import build_system_prompt
from heagent.cli import interactive
from heagent.cli.console import main
from heagent.cli.rules_command import RulesCommand
from heagent.cli.slash import CustomSlashCommand, SlashRegistry
from heagent.config import Settings
from heagent.context.loader import RuleReport, collect_context_files, load_context_files
from heagent.context.rules_discovery import RuleCandidate, discover_rules
from heagent.context.rules_merge import merge_rules
from heagent.pub.exceptions import BudgetExceeded, ProviderError

if TYPE_CHECKING:
    from typing import TextIO

    from heagent.agent.loop import AgentLoop


@contextmanager
def _rule_project(monkeypatch: pytest.MonkeyPatch, ticket: str) -> Iterator[Path]:
    parent = Path(__file__).resolve().parents[1] / ".heagent/tmp/Goal-6" / ticket
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent) as temp:
        project = Path(temp) / "project"
        (project / ".git").mkdir(parents=True)
        monkeypatch.setenv("HEAGENT_HOME", str(Path(temp) / "home"))
        yield project


@pytest.fixture
def discovery_root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.1") as project:
        yield project


@pytest.fixture
def merge_root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.2") as project:
        yield project


@pytest.fixture
def prompt_root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.3") as project:
        yield project


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _link_directory(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        # 真实 NTFS 目录联接不依赖创建符号链接的权限。
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def test_discovery_sources_and_home_override(discovery_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = discovery_root
    _write(project / ".heagent/rules/lang/py/style.md", "中文规则\n")
    _write(project / ".heagent/rules/ignore.txt", "忽略")
    _write(project / "rules/ignore.md", "忽略")
    _write(project.parent / "home/rules/team/git.md", "系统")
    local = RuleCandidate("project", "lang/py/style.md", "中文规则\n")
    defaults = Settings.model_construct(context_files_user_level=True)
    assert defaults.context_rules_system_enabled is False
    assert discover_rules(project, defaults) == [local]

    enabled = Settings.model_construct(context_rules_system_enabled=True)
    assert discover_rules(project, enabled) == [RuleCandidate("system", "team/git.md", "系统"), local]
    monkeypatch.setenv("HEAGENT_HOME", str(project.parent / "other"))
    _write(project.parent / "other/rules/new.md", "新目录")
    assert discover_rules(project, enabled) == [RuleCandidate("system", "new.md", "新目录"), local]


def test_discovery_disabled_skips_both_sources(discovery_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(discovery_root / ".heagent/rules/a.md", "项目")
    _write(discovery_root.parent / "home/rules/b.md", "系统")
    settings = Settings.model_construct(context_files_enabled=False, context_rules_system_enabled=True)

    def unexpected_scan(path: Path) -> Iterator[Path]:
        pytest.fail(f"总开关关闭时不应扫描 {path}")

    monkeypatch.setattr(Path, "iterdir", unexpected_scan)
    assert discover_rules(discovery_root, settings) == []


@pytest.mark.parametrize("empty_dirs", [False, True])
def test_discovery_no_rules_preserves_context(discovery_root: Path, empty_dirs: bool) -> None:
    project = discovery_root
    if empty_dirs:
        (project / ".heagent/rules").mkdir(parents=True)
        (project.parent / "home/rules").mkdir(parents=True)
    settings = Settings.model_construct(context_rules_system_enabled=True)
    assert discover_rules(project, settings) == []
    assert load_context_files(str(project), user_level=False) is None
    _write(project / "AGENTS.md", "原文")
    assert load_context_files(str(project), user_level=False, max_bytes=1024) == "## AGENTS.md\n\n原文"


def test_discovery_frontmatter_and_invalid_utf8(discovery_root: Path) -> None:
    rules = discovery_root / ".heagent/rules"
    text = '\ufeff---\npaths: ["src/**/*.py"]\nextra: !unknown value\n---\n条件正文'
    _write(rules / "conditional.md", text)
    (rules / "bad.md").write_bytes(b"\xff")
    _write(rules / "ok.md", "常驻")
    assert discover_rules(discovery_root, Settings.model_construct()) == [
        RuleCandidate("project", "bad.md", reason="invalid_utf8"),
        RuleCandidate("project", "conditional.md", reason="invalid_paths"),
        RuleCandidate("project", "ok.md", "常驻"),
    ]
    assert (rules / "conditional.md").read_text(encoding="utf-8") == text


@pytest.mark.parametrize("file_link", [False, True], ids=["directories", "with-file-symlink"])
def test_discovery_and_merge_links_stay_inside_rules(
    discovery_root: Path, monkeypatch: pytest.MonkeyPatch, file_link: bool
) -> None:
    rules = discovery_root / ".heagent/rules"
    outside = discovery_root / "outside"
    _write(outside / "secret.md", "根外")
    _write(rules / "ok.md", "正常")
    if file_link:
        try:
            (rules / "escaped.md").symlink_to(outside / "secret.md")
        except OSError as exc:
            if sys.platform == "win32" and exc.winerror == 1314:
                pytest.skip("当前 Windows 用户没有创建文件符号链接的权限")
            raise
    _link_directory(rules / "escaped-dir", outside)
    _link_directory(rules / "loop", rules)
    open_file = Path.open

    def guard(path: Path, *, encoding: str) -> TextIO:
        assert path.resolve().is_relative_to(rules.resolve())
        return open_file(path, encoding=encoding)

    monkeypatch.setattr(Path, "open", guard)
    expected = [
        RuleCandidate("project", "escaped-dir", reason="outside_root"),
        RuleCandidate("project", "loop", reason="cycle"),
        RuleCandidate("project", "ok.md", "正常"),
    ]
    if file_link:
        expected.insert(1, RuleCandidate("project", "escaped.md", reason="outside_root"))
    candidates = discover_rules(discovery_root, Settings.model_construct())
    assert candidates == expected
    merged = merge_rules(candidates)
    assert merged.rules == (RuleCandidate("project", "ok.md", "正常"),)
    assert merged.skipped == tuple(expected[:-1])


@pytest.mark.parametrize("component", [".heagent", ".heagent/rules", "system"])
def test_discovery_rejects_redirected_root(discovery_root: Path, component: str) -> None:
    outside = discovery_root.parent / "outside"
    _write(outside / "rules/secret.md", "根外")
    link = discovery_root.parent / "home/rules" if component == "system" else discovery_root / component
    link.parent.mkdir(parents=True, exist_ok=True)
    _link_directory(link, outside if component == ".heagent" else outside / "rules")
    assert discover_rules(discovery_root, Settings.model_construct(context_rules_system_enabled=True)) == []


def test_merge_uses_full_relative_paths_independent_of_scan_order(merge_root: Path) -> None:
    project = merge_root / ".heagent/rules"
    system = merge_root.parent / "home/rules"
    _write(system / "git.md", "系统")
    _write(system / "sub/git.md", "子目录")
    _write(project / "git.md", "项目")
    _write(project / "a/git.md", "另一目录")
    candidates = discover_rules(merge_root, Settings.model_construct(context_rules_system_enabled=True))
    merged = merge_rules(candidates)
    assert merged == merge_rules(reversed(candidates))
    assert merged.rules == (
        RuleCandidate("project", "a/git.md", "另一目录"),
        RuleCandidate("project", "git.md", "项目"),
        RuleCandidate("system", "sub/git.md", "子目录"),
    )
    assert merged.skipped == (RuleCandidate("system", "git.md", reason="shadowed"),)


def test_merge_invalid_project_still_shadows_system(merge_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = merge_root / ".heagent/rules"
    system = merge_root.parent / "home/rules"
    _write(project / "ok.md", "正常")
    _write(system / "system.md", "保留")
    for name in ("bad.md", "locked.md", "conditional.md"):
        _write(system / name, "禁止回退")
    (project / "bad.md").write_bytes(b"\xff")
    _write(project / "conditional.md", "---\npaths: ['**']\n---\n条件正文")
    _write(project / "locked.md", "不可读")
    open_file = Path.open

    def read(path: Path, *, encoding: str) -> TextIO:
        if path == project / "locked.md":
            raise PermissionError(str(path))
        return open_file(path, encoding=encoding)

    monkeypatch.setattr(Path, "open", read)
    candidates = discover_rules(merge_root, Settings.model_construct(context_rules_system_enabled=True))
    merged = merge_rules(candidates)
    assert merged.rules == (RuleCandidate("project", "ok.md", "正常"), RuleCandidate("system", "system.md", "保留"))
    assert merged.skipped == (
        RuleCandidate("project", "bad.md", reason="invalid_utf8"),
        RuleCandidate("system", "bad.md", reason="shadowed"),
        RuleCandidate("project", "conditional.md", reason="frontmatter"),
        RuleCandidate("system", "conditional.md", reason="shadowed"),
        RuleCandidate("project", "locked.md", reason="unreadable"),
        RuleCandidate("system", "locked.md", reason="shadowed"),
    )


def test_merge_isolates_unreadable_directory_and_link_loop(merge_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rules = merge_root / ".heagent/rules"
    _write(rules / "private/secret.md", "不可见")
    _write(rules / "loop.md", "循环")
    _write(rules / "sub/ok.md", "正常")
    iterdir, resolve = Path.iterdir, Path.resolve

    def list_directory(path: Path) -> Iterator[Path]:
        if path == rules / "private":
            raise PermissionError(str(path))
        return iterdir(path)

    def resolve_path(path: Path, strict: bool = False) -> Path:
        if path == rules / "loop.md":
            raise OSError(errno.ELOOP, str(path))
        return resolve(path, strict=strict)

    monkeypatch.setattr(Path, "iterdir", list_directory)
    monkeypatch.setattr(Path, "resolve", resolve_path)
    merged = merge_rules(discover_rules(merge_root, Settings.model_construct()))
    assert merged.rules == (RuleCandidate("project", "sub/ok.md", "正常"),)
    assert merged.skipped == (
        RuleCandidate("project", "loop.md", reason="cycle"),
        RuleCandidate("project", "private", reason="unreadable"),
    )


def _prompt(project: Path, settings: Settings) -> str | None:
    return build_system_prompt(
        None, "请求", soul=None, context_dir=str(project), skills=None, facts=None, profile=None, settings=settings
    )


def test_prompt_refreshes_rules_and_keeps_workspace_boundary(prompt_root: Path) -> None:
    work = prompt_root / "sub"
    work.mkdir()
    _write(prompt_root / "AGENTS.md", "上层")
    _write(prompt_root / ".heagent/rules/outside.md", "其他工作区")
    _write(work / "CLAUDE.md", "近端")
    settings = Settings.model_construct(context_rules_system_enabled=True)
    original = "## AGENTS.md\n\n上层\n\n---\n\n## sub/CLAUDE.md\n\n近端"
    before = f"<project-context>\n{original}\n</project-context>"
    assert _prompt(work, settings) == before
    (work / ".heagent/rules").mkdir(parents=True)
    assert _prompt(work, settings) == before

    system = prompt_root.parent / "home/rules/z.md"
    project = work / ".heagent/rules/a.md"
    _write(system, "通用")
    _write(project, "第一版")
    _write(project.parent / "conditional.md", "---\npaths: [a]\n---\n条件")
    expected = (
        "<project-context>\n## system rules/z.md\n\n通用\n\n---\n\n"
        f"## project rules/a.md\n\n第一版\n\n---\n\n{original}\n</project-context>"
    )
    assert _prompt(work, settings) == expected
    _write(project, "第二版")
    assert _prompt(work, settings) == expected.replace("第一版", "第二版")
    disabled = Settings.model_construct(context_files_enabled=False, context_rules_system_enabled=True)
    assert _prompt(work, disabled) is None
    project.unlink()
    assert _prompt(work, Settings.model_construct()) == before
    system.unlink()
    assert _prompt(work, settings) == before


def test_prompt_budget_includes_separator_and_gives_project_first_choice(prompt_root: Path) -> None:
    _write(prompt_root / "AGENTS.md", "原文")
    _write(prompt_root / ".heagent/rules/a.md", "中文")
    _write(prompt_root.parent / "home/rules/a.md", "已遮蔽")
    _write(prompt_root.parent / "home/rules/b.md", "同行")
    original = "## AGENTS.md\n\n原文"
    project = "## project rules/a.md\n\n中文"
    expected = f"{project}\n\n---\n\n{original}"
    limit = len(expected.encode())
    settings = Settings.model_construct(context_rules_system_enabled=True, context_files_max_bytes=limit)
    assert _prompt(prompt_root, settings) == f"<project-context>\n{expected}\n</project-context>"
    bundle = collect_context_files(str(prompt_root), settings=settings)
    assert bundle.render() == expected
    assert bundle.bytes_used == limit
    assert bundle.rule_budget.loaded == (RuleCandidate("project", "a.md"),)
    assert bundle.rule_budget.skipped == (
        RuleCandidate("system", "a.md", reason="shadowed"),
        RuleCandidate("system", "b.md", reason="over_budget"),
    )
    # 系统标题恰好少一字节，项目版放不下时余量仍可装入系统版。
    smaller = collect_context_files(str(prompt_root), settings=settings, max_bytes=limit - 1)
    assert smaller.render() == f"## system rules/b.md\n\n同行\n\n---\n\n{original}"
    assert smaller.bytes_used == limit - 1
    assert RuleCandidate("project", "a.md", reason="over_budget") in smaller.rule_budget.skipped
    no_separator = collect_context_files(
        str(prompt_root), settings=settings, max_bytes=len((project + original).encode())
    )
    assert no_separator.render() == original


def test_prompt_rule_only_skips_oversized_rule_whole(prompt_root: Path, caplog: pytest.LogCaptureFixture) -> None:
    _write(prompt_root / ".heagent/rules/a.md", "大" * 2000)
    _write(prompt_root / ".heagent/rules/b.md", "小")
    expected = "## project rules/b.md\n\n小"
    bundle = collect_context_files(str(prompt_root), max_bytes=1500)
    assert not bundle.empty
    assert bundle.render() == expected
    assert bundle.bytes_used == len(expected.encode())
    assert bundle.truncated
    assert bundle.rule_budget.skipped == (RuleCandidate("project", "a.md", reason="over_budget"),)
    assert "omitted=[] truncated=[]" not in caplog.text
    assert load_context_files(str(prompt_root), max_bytes=len(expected.encode()) - 1) is None


def test_prompt_existing_sections_and_omission_note_respect_budget(prompt_root: Path) -> None:
    _write(prompt_root / "AGENTS.md", "甲")
    _write(prompt_root / "CLAUDE.md", "乙")
    _write(prompt_root / ".heagent/rules/a.md", "规则")
    near = "## CLAUDE.md\n\n乙"
    limit = len(("## AGENTS.md\n\n甲" + near).encode())
    bundle = collect_context_files(str(prompt_root), max_bytes=limit)
    assert bundle.render() == near
    assert bundle.omitted == ["AGENTS.md"]
    assert bundle.bytes_used <= limit

    # 省略说明能放下但会挤掉规则，不能在选完规则后再附加说明。
    _write(prompt_root / "AGENTS.md", "甲" * 1000)
    _write(prompt_root / ".heagent/rules/a.md", "R" * 100)
    bundle = collect_context_files(str(prompt_root), max_bytes=200)
    assert bundle.omitted_note
    assert bundle.render() == f"{near}\n\n---\n\n{bundle.omitted_note}"
    assert bundle.rule_budget.skipped == (RuleCandidate("project", "a.md", reason="over_budget"),)
    assert bundle.bytes_used <= 200


def test_prompt_skips_context_when_even_the_header_would_be_truncated(
    prompt_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 模拟多级中文目录，不依赖 Windows 的长路径开关。
    label = "/".join(["目" * 65] * 6 + ["AGENTS.md"])
    monkeypatch.setattr("heagent.context.loader._label", lambda *_args: label)
    _write(prompt_root / "AGENTS.md", "正文" * 1000)
    _write(prompt_root / ".heagent/rules/r.md", "R")
    bundle = collect_context_files(str(prompt_root), max_bytes=1024)
    assert bundle.bytes_used <= 1024
    assert bundle.files == []
    assert bundle.omitted == [label]
    assert bundle.render() == "## project rules/r.md\n\nR"


def test_prompt_isolates_non_utf8_rule_names(prompt_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # POSIX 的非法文件名字节会被 surrogateescape 保留为代理字符。
    candidates = [
        RuleCandidate("project", "sub/\udcff.md", "不能注入"),
        RuleCandidate("project", "sub/\udcfe.md", reason="unreadable"),
        RuleCandidate("project", "正常.md", "保留"),
    ]
    monkeypatch.setattr("heagent.context.loader.discover_rules", lambda *_args, **_kwargs: candidates)
    expected = "## project rules/正常.md\n\n保留"
    assert _prompt(prompt_root, Settings.model_construct()) == f"<project-context>\n{expected}\n</project-context>"
    bundle = collect_context_files(str(prompt_root))
    assert bundle.bytes_used == len(expected.encode())
    assert bundle.rule_budget.loaded == (RuleCandidate("project", "正常.md"),)
    assert bundle.rule_budget.skipped == (
        RuleCandidate("project", r"sub/\udcfe.md", reason="unreadable"),
        RuleCandidate("project", r"sub/\udcff.md", reason="invalid_path"),
    )
    for item in (*bundle.rule_budget.loaded, *bundle.rule_budget.skipped):
        assert item.relative_path.encode("utf-8")
        assert item.content is None


def test_command_rules_reports_actual_input_before_next_request(monkeypatch: pytest.MonkeyPatch) -> None:
    with _rule_project(monkeypatch, "89.4") as project, monkeypatch.context() as patch:
        patch.chdir(project)
        patch.setattr("heagent.cli.console._setup_logging", lambda: None)
        patch.setattr(interactive, "_setup_readline", lambda: None)
        patch.setenv("KIMI_API_KEY", "test-key")
        patch.setenv("CONTEXT_RULES_SYSTEM_ENABLED", "true")
        patch.setenv("CONTEXT_FILES_MAX_BYTES", "300")
        rules = project / ".heagent/rules"
        _write(project / "AGENTS.md", "分层内容")
        _write(rules / "team/git.md", "秘密正文")
        _write(project.parent / "home/rules/team/git.md", "系统秘密")
        _write(rules / "big.md", "超额" * 300)
        _write(rules / "waiting.md", "---\npaths: ['*.py']\n---\n限定内容")
        (rules / "broken.md").write_bytes(b"\xff")
        inputs: list[str] = []

        async def run_prompt(loop: AgentLoop, prompt: str, system: str | None, session_id: str) -> None:
            rendered = await asyncio.to_thread(loop._build_system, system, prompt)
            assert rendered
            inputs.append(rendered.split("<project-context>\n")[1].split("\n</project-context>")[0])
            if len(inputs) == 1:
                (rules / "team/git.md").unlink()

        patch.setattr(interactive, "_run_prompt", run_prompt)
        result = CliRunner().invoke(main, input="/rules\n一次\n/rules\n二次\n/rules\n/clear\n/rules\n")
        assert result.exit_code == 0, result.output
        assert len(inputs) == 2
        assert "秘密正文" in inputs[0] and "系统秘密" not in inputs[0]
        assert "系统秘密" in inputs[1] and "秘密正文" not in inputs[1]
        output = result.output
        assert output.count("尚无请求记录") == 2
        _, first, second = output.split("上次请求的项目上下文：")
        assert first.startswith(f"{len(inputs[0].encode())}/300 字节")
        assert second.startswith(f"{len(inputs[1].encode())}/300 字节")
        assert "project 'team/git.md'  已生效 [loaded]" in first
        assert "system 'team/git.md'  被项目规则覆盖 [shadowed]" in first
        assert "system 'team/git.md'  已生效 [loaded]" in second
        assert "project 'team/git.md'" not in second
        for reason in ("invalid_utf8", "over_budget", "frontmatter"):
            assert f"[{reason}]" in first
        for private in ("系统秘密", "秘密正文", "分层内容", "限定内容", str(project.parent)):
            assert private not in output


async def test_command_rules_isolates_sessions_and_ignores_child_prompts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with _rule_project(monkeypatch, "89.4") as project:
        _write(project / ".heagent/rules/parent.md", "父正文")
        _write(project / "child/.heagent/rules/child.md", "子正文")
        _write(project.parent / "home/rules/hidden.md", "关闭的来源")
        rules = RulesCommand()
        other = RulesCommand()
        registry = SlashRegistry()
        rules.register(registry)

        async def build(command: RulesCommand, enabled: bool) -> None:
            with command.request():
                settings = Settings.model_construct(context_files_enabled=enabled)
                await asyncio.to_thread(_prompt, project, settings)
                await asyncio.to_thread(_prompt, project / "child", Settings.model_construct())

        await asyncio.gather(build(rules, True), build(other, False))
        assert await interactive._handle_slash("/rules", registry)
        output = capsys.readouterr().err
        assert "系统规则已禁用" in output and "parent.md" in output
        assert "child.md" not in output and "hidden.md" not in output
        assert rules.report is not None
        assert "父正文" not in rules.report.model_dump_json()
        assert str(project) not in repr(rules.report)
        other.register(registry)
        assert await interactive._handle_slash("/rules", registry)
        disabled = capsys.readouterr().err
        assert "上下文已禁用" in disabled and ".md" not in disabled
        assert await interactive._handle_slash("/rules unexpected", registry)
        assert "用法：/rules" in capsys.readouterr().err


async def test_command_custom_prompt_replaces_empty_report_and_discards_cancelled_request(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with _rule_project(monkeypatch, "89.4") as project:
        command = CustomSlashCommand(name="ask", description="询问", prompt="$ARGUMENTS")
        monkeypatch.setattr(interactive, "load_custom_commands", lambda: [command])

        async def run_prompt(loop: AgentLoop, prompt: str, system: str | None, session_id: str) -> None:
            await asyncio.to_thread(_prompt, project, Settings.model_construct())
            if prompt == "取消":
                raise asyncio.CancelledError

        monkeypatch.setattr(interactive, "_run_prompt", run_prompt)
        registry = interactive._build_slash_registry(None, None, None, "test", None, None)  # type: ignore[arg-type]
        assert await interactive._handle_slash("/ask 空目录", registry)
        assert await interactive._handle_slash("/rules", registry)
        assert "未发现规则" in capsys.readouterr().err
        _write(project / ".heagent/rules/git.md", "正文")
        assert await interactive._handle_slash("/ask 刷新", registry)
        assert await interactive._handle_slash("/rules", registry)
        assert "git.md" in capsys.readouterr().err
        with pytest.raises(asyncio.CancelledError):
            await interactive._dispatch_slash_interactive("/ask 取消", registry)
        assert await interactive._handle_slash("/rules", registry)
        assert "尚无请求记录" in capsys.readouterr().err


@pytest.mark.parametrize("outcome", ["double-esc", "ctrl-c", "budget", "provider"])
async def test_command_discards_report_when_prompt_handles_interrupt_or_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], outcome: str
) -> None:
    monitor = Mock(
        active=outcome == "double-esc",
        interrupted=asyncio.Event(),
        pause_toggle=asyncio.Event(),
        resume=asyncio.Event(),
    )
    monkeypatch.setattr(interactive, "KeyInterruptMonitor", lambda: monitor)
    with _rule_project(monkeypatch, "89.4") as project:
        _write(project / ".heagent/rules/unfinished.md", "未完成请求")
        command = RulesCommand()
        registry = SlashRegistry()
        command.register(registry)
        ready = asyncio.Event()

        async def stream(*args: object, **kwargs: object) -> AsyncIterator[object]:
            await asyncio.to_thread(_prompt, project, Settings.model_construct())
            if outcome == "budget":
                raise BudgetExceeded("budget")
            if outcome == "provider":
                raise ProviderError("provider")
            ready.set()
            yield await asyncio.Future()  # 等待真实 _run_prompt 取消流任务。

        loop = Mock(run_stream=stream)
        with command.request():
            task = asyncio.create_task(interactive._run_prompt(loop, "运行", None, "session"))
            if outcome in ("double-esc", "ctrl-c"):
                await asyncio.wait_for(ready.wait(), timeout=5)
                if outcome == "double-esc":
                    monitor.interrupted.set()
                else:
                    task.cancel()
            await asyncio.wait_for(task, timeout=5)
        if outcome in ("double-esc", "ctrl-c"):
            loop.mark_user_cancelled.assert_called_once_with()
        assert await interactive._handle_slash("/rules", registry)
        output = capsys.readouterr().err
        assert "尚无请求记录" in output
        assert "unfinished.md" not in output


@pytest.fixture
def paths_root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.5") as project:
        yield project


@pytest.mark.parametrize(
    "header",
    [
        """paths: ['docs/a,b.md', "src/**/*.py", lib/?.js]""",
        "paths:\n  - docs/a,b.md\n  - src/**/*.py\n  - lib/?.js",
        "paths:\n  - 'docs/a,b.md'\n  - src/**/*.py\n  - \"lib/?.js\"",
    ],
)
def test_paths_activation_and_isolation(paths_root: Path, header: str) -> None:
    rules = paths_root / ".heagent/rules"
    _write(rules / "a.md", "常驻")
    _write(rules / "b.md", f"\ufeff---\n{header}\n---\n条件正文")
    settings = Settings.model_construct()
    report = RuleReport()
    for paths in [(), ("docs/a.md",), ("other/src/a.py",), ("lib/a/b.js",), ("src/a.py.txt",)]:
        assert load_context_files(str(paths_root), settings=settings, rule_paths=paths, report=report) == (
            "## project rules/a.md\n\n常驻"
        )
        assert ("project", "b.md", "frontmatter") in report.rows
    for path in ("src/a.py", r"src\pkg\a.py", paths_root / "src/a/b/c.py", "docs/a,b.md", "lib/a.js"):
        result = load_context_files(str(paths_root), settings=settings, rule_paths=("miss", path, path), report=report)
        assert result and result.count("条件正文") == 1 and "paths:" not in result
        assert ("project", "b.md", "loaded") in report.rows
        assert report.bytes_used == len(result.encode())
    assert "条件正文" not in (load_context_files(str(paths_root), settings=settings) or "")


@pytest.mark.parametrize(
    "header",
    [
        "paths: []",
        "paths: src/*.py",
        "paths:",
        "paths: ['  ']",
        "paths: [src/*.py, false]",
        "paths: [null]",
        "paths: [42]",
        "paths: [0x10]",
        "paths: [.inf]",
        "paths: ['src/[!]']",
        "paths: ['src/[z-a]']",
        "paths: [!tag secret]",
        "paths: &list [src/*.py]",
        "paths: [*alias]",
        "paths: [[a]]",
        "paths: [a,,b]",
        "paths: ['open]",
        "paths: [a]\npaths: [b]",
        "paths:\n  - src/*.py\n  - key: value",
        "paths:\n  - src/*.py\n  - ? foo",
        "paths: ['../*']",
        "paths: ['/private/*']",
        "paths: ['C:\\private\\*']",
        "paths: ['src/[abc']",
        "other: [src/*.py]",
    ],
)
def test_paths_invalid_warns_and_shadows(paths_root: Path, header: str, caplog: pytest.LogCaptureFixture) -> None:
    _write(paths_root.parent / "home/rules/a.md", "系统正文")
    _write(paths_root / ".heagent/rules/a.md", f"---\n{header}\n---\n私密正文")
    _write(paths_root / ".heagent/rules/b.md", "---\npaths: [a]\n未闭合")
    report = RuleReport()
    settings = Settings.model_construct(context_rules_system_enabled=True)
    assert load_context_files(str(paths_root), settings=settings, report=report, rule_paths=("src/a.py",)) is None
    assert report.rows == (
        ("project", "a.md", "invalid_paths"),
        ("system", "a.md", "shadowed"),
        ("project", "b.md", "invalid_paths"),
    )
    assert "invalid_paths" in caplog.text and "a.md" in caplog.text
    for secret in (str(paths_root), "私密正文", "secret", header):
        assert secret not in caplog.text + repr(report)


def test_paths_budget_and_boundary(paths_root: Path) -> None:
    _write(paths_root / "AGENTS.md", "优先")
    _write(paths_root.parent / "home/rules/a.md", "---\npaths: ['**']\n---\n条件")
    settings = Settings.model_construct(context_rules_system_enabled=True)
    outside = paths_root.parent / "outside"
    outside.mkdir()
    _link_directory(paths_root / "link", outside)
    context = "## AGENTS.md\n\n优先"
    assert load_context_files(str(paths_root), settings=settings, rule_paths="../outside/a") == context
    for path in (outside / "a", "../outside/a", "link/a", r"D:\outside\a"):
        assert load_context_files(str(paths_root), settings=settings, rule_paths=(path,)) == context
    rendered = "## system rules/a.md\n\n条件\n\n---\n\n" + context
    limit = len(rendered.encode())
    for budget in (limit, limit - 1):
        bundle = collect_context_files(str(paths_root), settings=settings, rule_paths=("a",), max_bytes=budget)
        assert bundle.render() == (rendered if budget == limit else context)
        assert bundle.bytes_used <= budget
        if budget < limit:
            assert bundle.rule_budget.skipped == (RuleCandidate("system", "a.md", reason="over_budget"),)


def test_paths_quoted_globs_and_segment_boundaries(paths_root: Path) -> None:
    header = r"""paths: [ 'it''s/**/pkg/**/[a-c]?.py' , "lib\\*.js", 'false', '*.md' ]"""
    _write(paths_root / ".heagent/rules/a.md", f"---\n{header}\n---\n正文")
    settings = Settings.model_construct()
    for path in ("it's/pkg/a1.py", "it's/dir/pkg/sub/c2.py", "lib/a.js", "false", "root.md"):
        assert load_context_files(str(paths_root), settings=settings, rule_paths=(path,))
    for path in ("it's/dir/pkg/d2.py", "lib/sub/a.js", "docs/root.md"):
        assert load_context_files(str(paths_root), settings=settings, rule_paths=(path,)) is None


@pytest.fixture
def runtime_root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.6") as root:
        _write(root / ".heagent/rules/python.md", "---\npaths: ['src/**/*.py']\n---\nPY_ONLY")
        _write(root / "src/a.py", "sample")
        yield root


def _runtime_loop(
    root: Path,
    batches: list[list[str]],
    systems: list[str],
    *,
    settings: Settings | None = None,
    reads: list[str] | None = None,
) -> AgentLoop:
    from heagent.agent.loop import AgentLoop
    from heagent.config import resolve_runtime_config
    from heagent.providers.base import BaseProvider, ProviderMetadata
    from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage, ToolCall, ToolSchema
    from heagent.tools.builtins.file import file_read
    from heagent.tools.registry import ToolRegistry

    async def send(messages: list[Message], **kwargs: object) -> ProviderResponse:
        if reads is not None and messages[-1].role == Role.TOOL:
            reads.append(messages[-1].content or "")
        blocks = [m.content for m in messages if m.role == Role.SYSTEM]
        assert len(blocks) <= 1
        assert not blocks or messages[0].role == Role.SYSTEM
        systems.append((blocks[0] or "") if blocks else "")
        await asyncio.sleep(0)
        paths = batches.pop(0) if batches else []
        calls = [
            ToolCall(id=f"call-{len(systems)}-{i}", name="file_read", arguments={"path": path})
            for i, path in enumerate(paths)
        ]
        return ProviderResponse(
            content="" if calls else "done",
            tool_calls=calls,
            usage=TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            model="stub",
            finish_reason="tool_calls" if calls else "stop",
        )

    async def stream(messages: list[Message], **kwargs: object) -> AsyncIterator[ProviderResponse]:
        yield await send(messages)

    provider = Mock(spec=BaseProvider)
    provider.send = send
    provider.stream = stream
    provider.get_metadata.return_value = ProviderMetadata(name="stub", model="stub")
    registry = ToolRegistry()
    registry.register(
        ToolSchema(
            name="file_read",
            description="read",
            parameters={"type": "object", "properties": {"path": {"type": "string"}}},
        ),
        file_read,
    )
    config = resolve_runtime_config(settings or Settings.model_construct())
    return AgentLoop(provider, registry=registry, context_dir=str(root), runtime_config=config)


@pytest.mark.parametrize("streaming", [False, True])
async def test_runtime_next_call_union_and_report(runtime_root: Path, streaming: bool) -> None:
    _write(runtime_root / ".heagent/rules/docs.md", "---\npaths: ['docs/**']\n---\nDOC_ONLY")
    _write(runtime_root / ".heagent/rules/base.md", "ALWAYS")
    _write(runtime_root / "AGENTS.md", "ORIGINAL")
    systems: list[str] = []
    loop = _runtime_loop(runtime_root, [["src/a.py"], ["src/a.py", "docs/missing.md"], ["docs/missing.md"]], systems)
    command = RulesCommand()
    with command.request():
        if streaming:
            async for _ in loop.run_stream("go", system="CUSTOM"):
                pass
        else:
            await loop.run("go", system="CUSTOM")
    assert [s.count("PY_ONLY") for s in systems] == [0, 1, 1, 1]
    assert [s.count("DOC_ONLY") for s in systems] == [0, 0, 1, 1]
    assert all(
        s.startswith("CUSTOM\n\n<project-context>") and s.count("ALWAYS") == s.count("ORIGINAL") == 1 for s in systems
    )
    assert command.report is not None
    assert ("project", "python.md", "loaded") in command.report.rows
    assert command.report.bytes_used == len(
        systems[-1].split("<project-context>\n")[1].split("\n</project-context>")[0].encode()
    )
    await loop.run("new")
    assert "PY_ONLY" not in systems[-1] and "DOC_ONLY" not in systems[-1]


async def test_runtime_empty_system_concurrent_sessions_and_projects(runtime_root: Path) -> None:
    other = runtime_root.parent / "second"
    (other / ".git").mkdir(parents=True)
    _write(other / ".heagent/rules/python.md", "---\npaths: ['src/**/*.py']\n---\nSECOND_ONLY")
    _write(other / "src/a.py", "other")

    async def run(root: Path, path: str) -> list[str]:
        systems: list[str] = []
        await _runtime_loop(root, [[path]], systems).run("go")
        return systems

    first, miss, second = await asyncio.gather(
        run(runtime_root, "src/a.py"), run(runtime_root, "docs/a.md"), run(other, "src/a.py")
    )
    assert first[0] == second[0] == ""
    assert "PY_ONLY" in first[1] and "SECOND_ONLY" not in first[1]
    assert "SECOND_ONLY" in second[1] and "PY_ONLY" not in second[1]
    assert miss == ["", ""]


async def test_runtime_budget_and_boundary(runtime_root: Path) -> None:
    _write(runtime_root / ".heagent/rules/any.md", "---\npaths: ['**']\n---\n" + "大" * 20000)
    _write(runtime_root / "AGENTS.md", "KEEP")
    systems: list[str] = []
    command = RulesCommand()
    loop = _runtime_loop(runtime_root, [["../src/outside.py"], ["src/a.py"]], systems)
    with command.request():
        await loop.run("go")
    assert systems[0] == systems[1] == "<project-context>\n## AGENTS.md\n\nKEEP\n</project-context>"
    assert "PY_ONLY" in systems[2] and "大" not in systems[2] and "KEEP" in systems[2]
    assert command.report is not None
    assert ("project", "any.md", "over_budget") in command.report.rows
    assert command.report.bytes_used <= command.report.limit


async def test_runtime_cancel_then_new_request(runtime_root: Path) -> None:
    from heagent.agent.system_prompt import rule_request

    systems: list[str] = []
    loop = _runtime_loop(runtime_root, [["src/a.py"]], systems)
    command = RulesCommand()
    with pytest.raises(asyncio.CancelledError), command.request():
        async with aclosing(loop.run_stream("cancel")) as events:
            async for event in events:
                if event.type == "text":
                    raise asyncio.CancelledError
    assert command.report is None and rule_request.get() is None
    assert "PY_ONLY" in systems[-1]
    await loop.run("another")
    assert systems[-1] == ""


async def test_runtime_writable_and_denied_paths(runtime_root: Path) -> None:
    from heagent.tools.builtins.file import collect_file_paths, file_edit, file_read, file_write
    from heagent.tools.path_safety import bind_workspace_root

    paths: set[Path] = set()
    with bind_workspace_root(runtime_root), collect_file_paths(paths):
        await file_read("../outside.py")
        await file_read(".env")
        await file_write("../outside.py", "bad")
        assert not paths
        await file_write("src/new.py", "content")
        await file_edit("src/a.py", "sample", "changed")
        assert paths == {runtime_root / "src/new.py", runtime_root / "src/a.py"}
    assert (runtime_root / "src/a.py").read_text(encoding="utf-8") == "changed"


def _reset_on_iteration(loop: AgentLoop, monkeypatch: pytest.MonkeyPatch, iteration: int) -> None:
    from heagent.context.window_reset import WindowReset

    reset = WindowReset(loop.provider)
    triggers = iter([False] * (iteration - 1) + [True])
    monkeypatch.setattr(reset, "should_trigger", lambda **kwargs: next(triggers, False))
    monkeypatch.setattr(reset, "summarize", AsyncMock(return_value="已完成第一步"))
    loop.window_reset = reset


@pytest.mark.parametrize("new_path", [False, True])
@pytest.mark.parametrize("streaming", [False, True])
async def test_runtime_window_reset_preserves_summary_and_rules(
    runtime_root: Path, monkeypatch: pytest.MonkeyPatch, new_path: bool, streaming: bool
) -> None:
    _write(runtime_root / ".heagent/rules/docs.md", "---\npaths: ['docs/**']\n---\nDOC_ONLY")
    _write(runtime_root / "AGENTS.md", "ORIGINAL")
    systems: list[str] = []
    second = "docs/first.md" if new_path else "src/a.py"
    loop = _runtime_loop(runtime_root, [["src/a.py"], [second], ["docs/later.md"], ["src/a.py"]], systems)
    _reset_on_iteration(loop, monkeypatch, 2)
    if streaming:
        async for _ in loop.run_stream("go", system="CUSTOM"):
            pass
    else:
        await loop.run("go", system="CUSTOM")

    assert [s.count("[Progress summary]\n已完成第一步") for s in systems] == [0, 0, 1, 1, 1]
    assert all(s.count("CUSTOM") == s.count("ORIGINAL") == 1 for s in systems)
    assert [s.count("PY_ONLY") for s in systems] == [0, 1, 1, 1, 1]
    assert [s.count("DOC_ONLY") for s in systems] == [0, 0, int(new_path), 1, 1]


async def test_runtime_window_reset_without_dynamic_rules(runtime_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (runtime_root / ".heagent/rules/python.md").unlink()
    systems: list[str] = []
    loop = _runtime_loop(runtime_root, [["src/a.py"]], systems)
    _reset_on_iteration(loop, monkeypatch, 1)
    await loop.run("go", system="CUSTOM")
    assert systems == ["CUSTOM", "[Progress summary]\n已完成第一步"]


@pytest.fixture
def controls_root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """隔离工作区及用户规则目录。"""
    with _rule_project(monkeypatch, "89.7") as root:
        _write(root / ".heagent/rules/team/git.md", "项目秘密")
        _write(root.parent / "home/rules/team/git.md", "系统秘密")
        yield root


def _controls_request(root: Path, command: RulesCommand) -> str:
    with command.request():
        return _prompt(root, Settings.model_construct(context_rules_system_enabled=True)) or ""


async def _controls_command(command: RulesCommand, args: str = "") -> None:
    registry = SlashRegistry()
    command.register(registry)
    assert await interactive._handle_slash(f"/rules {args}".strip(), registry)


def _controls_restart(root: Path) -> None:
    command = RulesCommand()
    assert "秘密" not in _controls_request(root, command)
    assert command.report is not None
    assert ("project", "team/git.md", "disabled") in command.report.rows


async def test_controls_restart_restore_report(controls_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """重建会话后共享规范化工作区设置，禁用不触发系统回退。"""
    root = controls_root
    command = RulesCommand()
    assert "项目秘密" in _controls_request(root, command)
    await _controls_command(command, "disable project team/git.md")
    await _controls_command(command)
    first = capsys.readouterr().err
    assert "下次请求生效" in first and "[loaded]" in first
    assert "同名遮蔽：project 'team/git.md' 覆盖 system 'team/git.md'" in first
    assert "不推断自然语言语义矛盾" in first
    process = multiprocessing.get_context("spawn").Process(target=_controls_restart, args=(root,))
    process.start()
    process.join(timeout=30)
    assert process.exitcode == 0
    restarted = RulesCommand()
    assert "秘密" not in _controls_request(root / ".git/..", restarted)
    await _controls_command(restarted)
    second = capsys.readouterr().err
    assert "[disabled]" in second and "[shadowed]" in second
    assert restarted.report is not None
    diagnostics = first + second + repr(restarted.report) + restarted.report.model_dump_json()
    assert str(root.parent) not in diagnostics and "秘密" not in diagnostics
    await _controls_command(restarted, "enable project team/git.md")
    assert "项目秘密" in _controls_request(root, command)
    assert (root / ".heagent/rules/team/git.md").read_text(encoding="utf-8") == "项目秘密"


async def test_controls_unique_double_space_path(controls_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """斜杠命令折叠空白后，仍按唯一的真实路径启停和回显。"""
    _write(controls_root / ".heagent/rules/a  b.md", "双空格正文")
    command = RulesCommand()
    assert "双空格正文" in _controls_request(controls_root, command)
    await _controls_command(command, "disable project a  b.md")
    assert "已禁用 project 'a  b.md'" in capsys.readouterr().err
    assert "双空格正文" not in _controls_request(controls_root, command)
    assert command.report is not None
    assert ("project", "a  b.md", "disabled") in command.report.rows
    await _controls_command(command, "enable project a b.md")
    assert "已启用 project 'a  b.md'" in capsys.readouterr().err
    assert "双空格正文" in _controls_request(controls_root, command)


async def test_controls_ambiguous_whitespace_snapshot(controls_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """当前目录只剩一个文件时，仍拒绝快照中折叠后有歧义的标识。"""
    rules = controls_root / ".heagent/rules"
    _write(rules / "a b.md", "one")
    _write(rules / "a  b.md", "two")
    command = RulesCommand()
    _controls_request(controls_root, command)
    (rules / "a  b.md").unlink()
    await _controls_command(command, "disable project a b.md")
    assert "歧义" in capsys.readouterr().err
    assert not (controls_root.parent / "home/rules-state").exists()


async def test_controls_reject_nonprintable_whitespace(controls_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """真实路径含不换行空格，折叠后虽唯一也不能写入设置。"""
    _write(controls_root / ".heagent/rules/a\u00a0b.md", "正文")
    command = RulesCommand()
    _controls_request(controls_root, command)
    await _controls_command(command, "disable project a b.md")
    assert "未找到可操作的规则" in capsys.readouterr().err
    assert not (controls_root.parent / "home/rules-state").exists()


async def test_controls_concurrent_projects_and_sources(controls_root: Path) -> None:
    """同一用户目录下并发扫描的项目各自应用来源设置。"""
    other = controls_root.parent / "other"
    (other / ".git").mkdir(parents=True)
    a, b = RulesCommand(), RulesCommand()

    async def scan() -> tuple[str, str]:
        return await asyncio.gather(
            asyncio.to_thread(_controls_request, controls_root, a), asyncio.to_thread(_controls_request, other, b)
        )

    await scan()
    await _controls_command(a, "disable system team/git.md")
    (controls_root / ".heagent/rules/team/git.md").unlink()
    left, right = await scan()
    assert "系统秘密" not in left and "系统秘密" in right
    await _controls_command(b, "disable system team/git.md")
    await _controls_command(a, "enable system team/git.md")
    left, right = await scan()
    assert "系统秘密" in left and "系统秘密" not in right


async def test_controls_reject_invalid_missing_ambiguous(
    controls_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """无效参数、消失文件和非唯一快照均不得创建状态。"""
    command = RulesCommand()
    _controls_request(controls_root, command)
    for arg in (
        "disable team/git.md",
        "disable project ../git.md",
        "enable system /secret.md",
        "disable local x.md",
        "disable project git.md",
        "enable project team//git.md",
        "disable project C:/secret.md",
    ):
        await _controls_command(command, arg)
    assert command.report is not None
    command.report.rows += (("project", "team/git.md", "loaded"),)
    await _controls_command(command)
    await _controls_command(command, "disable project team/git.md")
    (controls_root.parent / "home/rules/team/git.md").unlink()
    await _controls_command(command, "enable system team/git.md")
    output = capsys.readouterr().err
    assert output.count("重复标识") == 2 and "歧义" in output and "未找到" in output
    assert "secret" not in output and not (controls_root.parent / "home/rules-state").exists()


async def test_controls_runtime_refresh(controls_root: Path) -> None:
    """文件操作触发动态刷新时沿用请求开关。"""
    _write(controls_root / ".heagent/rules/条件.md", "---\npaths: ['src/**/*.py']\n---\nDYNAMIC_ONLY")
    _write(controls_root / "src/a.py", "sample")
    command = RulesCommand()
    _controls_request(controls_root, command)
    for action, expected in (("disable", False), ("enable", True)):
        await _controls_command(command, f"{action} project 条件.md")
        systems: list[str] = []
        with command.request():
            await _runtime_loop(controls_root, [["src/a.py"]], systems).run("go", system="CUSTOM")
        assert ["DYNAMIC_ONLY" in msg for msg in systems] == [False, expected]
        assert command.report is not None
        assert ("project", "条件.md", "loaded" if expected else "disabled") in command.report.rows


async def test_controls_unsafe_state(controls_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """拒绝被重定向的存储目录，保留分层上下文并隐藏错误细节。"""
    external = controls_root.parent / "private"
    external.mkdir()
    _link_directory(controls_root.parent / "home/rules-state", external)
    _write(controls_root / "AGENTS.md", "分层上下文")
    command = RulesCommand()
    prompt = _controls_request(controls_root, command)
    assert "分层上下文" in prompt and "秘密" not in prompt
    await _controls_command(command, "disable project team/git.md")
    await _controls_command(command)
    output = capsys.readouterr().err
    assert "未能保存" in output and "[state_error]" in output
    assert str(controls_root.parent) not in output and not list(external.iterdir())


async def test_controls_preserve_settings_on_error(controls_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """验证路径空白歧义、未找到以及损坏设置均不覆盖原文件。"""
    command = RulesCommand()
    _controls_request(controls_root, command)
    await _controls_command(command, "disable project team/git.md")
    (state,) = (controls_root.parent / "home/rules-state").glob("*.json")
    original = state.read_text(encoding="utf-8")
    assert str(controls_root) not in original and "秘密" not in original
    _write(controls_root / ".heagent/rules/a b.md", "one")
    _write(controls_root / ".heagent/rules/a  b.md", "two")
    await _controls_command(command, "disable project a  b.md")
    await _controls_command(command, "disable project missing.md")
    assert "歧义" in capsys.readouterr().err
    assert state.read_text(encoding="utf-8") == original
    _write(state, "损坏的设置")
    await _controls_command(command, "enable project team/git.md")
    assert "未能保存" in capsys.readouterr().err
    assert state.read_text(encoding="utf-8") == "损坏的设置"


async def _e2e_report(command: RulesCommand, system: str, capsys: pytest.CaptureFixture[str]) -> str:
    await _controls_command(command)
    output = capsys.readouterr().err
    context = system.split("<project-context>\n")[1].split("\n</project-context>", maxsplit=1)[0]
    assert f"上次请求的项目上下文：{len(context.encode('utf-8'))}/512 字节" in output
    return output


async def test_e2e_git_overrides_refresh_and_controls(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """同一用户的两个项目分别覆盖系统规则，启停只影响当前工作区。"""
    with _rule_project(monkeypatch, "89.8") as first:
        second = first.parent / "second"
        (second / ".git").mkdir(parents=True)
        _write(first.parent / "home/rules/git.md", "系统版本")
        git = first / ".heagent/rules/git.md"
        _write(git, "甲初版")
        _write(second / ".heagent/rules/git.md", "乙版本")
        settings = Settings.model_construct(context_rules_system_enabled=True, context_files_max_bytes=512)
        commands = {first: RulesCommand(), second: RulesCommand()}
        for root in commands:
            _write(root / "AGENTS.md", "分层说明")
            _write(root / "docs/a.md", root.name)

        async def check(root: Path, expected: str | None) -> None:
            systems: list[str] = []
            reads: list[str] = []
            command = commands[root]
            loop = _runtime_loop(root, [["docs/a.md"]], systems, settings=settings, reads=reads)
            with command.request():
                await loop.run("读取文档")
            assert reads == [root.name]
            assert len(systems) == 2
            output = await _e2e_report(command, systems[-1], capsys)
            for text in ("甲初版", "甲新版", "乙版本", "系统版本"):
                assert all(system.count(text) == int(text == expected) for system in systems)
                assert text not in output
            assert all("分层说明" in system for system in systems)
            assert str(first.parent) not in output
            if expected == "系统版本":
                assert "system 'git.md'  已生效 [loaded]" in output
                assert "project 'git.md'" not in output
            else:
                assert "system 'git.md'  被项目规则覆盖 [shadowed]" in output
                status = "已禁用 [disabled]" if expected is None else "已生效 [loaded]"
                assert f"project 'git.md'  {status}" in output

        await check(first, "甲初版")
        await check(second, "乙版本")
        _write(git, "甲新版")
        await check(first, "甲新版")
        await _controls_command(commands[first], "disable project git.md")
        assert "下次请求生效" in capsys.readouterr().err
        await check(first, None)
        await check(second, "乙版本")
        await _controls_command(commands[first], "enable project git.md")
        assert "下次请求生效" in capsys.readouterr().err
        await check(first, "甲新版")
        git.unlink()
        await check(first, "系统版本")
        await check(second, "乙版本")


async def test_e2e_conditional_rules_and_request_isolation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """同一循环连续处理两个请求，按模型实收的上下文核对诊断。"""
    with _rule_project(monkeypatch, "89.8") as root:
        rules = root / ".heagent/rules"
        _write(root / "AGENTS.md", "分层说明")
        _write(root / "src/a.py", "# 源码")
        _write(root / "docs/a.md", "文档内容")
        _write(rules / "base.md", "常驻说明")
        _write(rules / "python.md", '---\npaths: ["src/**/*.py"]\n---\n条件说明')
        _write(rules / "big.md", "超额正文" * 100)
        _write(rules / "broken.md", "---\npaths: []\n---\n错误正文")
        _write(root / "outside/hidden.md", "根外正文")
        _link_directory(rules / "escape", root / "outside")
        command = RulesCommand()
        systems: list[str] = []
        reads: list[str] = []
        batches = [["src/a.py"], ["src/a.py"], [], ["docs/a.md"]]
        settings = Settings.model_construct(context_files_max_bytes=512)
        loop = _runtime_loop(root, batches, systems, settings=settings, reads=reads)
        with command.request():
            await loop.run("重复读取源码")
        assert reads == ["# 源码", "# 源码"]
        assert [s.count("条件说明") for s in systems] == [0, 1, 1]
        first = await _e2e_report(command, systems[-1], capsys)
        assert "project 'python.md'  已生效 [loaded]" in first
        with command.request():
            await loop.run("只读取文档")
        assert reads[-1] == "文档内容"
        assert [s.count("条件说明") for s in systems[3:]] == [0, 0]
        second = await _e2e_report(command, systems[-1], capsys)
        assert "project 'python.md'  待匹配，条件文件未注入 [frontmatter]" in second
        for output in (first, second):
            assert "project 'base.md'  已生效 [loaded]" in output
            assert "project 'big.md'  超出预算 [over_budget]" in output
            assert "project 'broken.md'  条件无效 [invalid_paths]" in output
            assert "project 'escape'  链接越界 [outside_root]" in output
            assert all(text not in output for text in ("分层说明", "常驻说明", "条件说明", str(root)))
        for system in systems:
            assert system.count("分层说明") == system.count("常驻说明") == 1
        for text in ("超额正文", "错误正文", "根外正文"):
            assert all(text not in message for message in [*systems, first, second])
